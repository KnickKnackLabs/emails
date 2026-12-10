"""Move or permanently delete only the messages selected in one mailbox."""

import argparse
import json
import re
import shlex
import subprocess
import sys
import tomllib
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path

from himalaya_config import ConfigError, himalaya_command, project_account, run_himalaya


class DeleteError(ValueError):
    pass


class MailboxDeletion:
    def __init__(self, binary, name, account):
        self.binary = binary
        self.name = name
        self.account = account
        backends = set(account) & {"imap", "maildir", "mbox", "pimdir", "jmap", "gmail", "msgraph"}
        if backends not in ({"imap"}, {"maildir"}):
            raise DeleteError("Deletion requires one unambiguous IMAP or Maildir backend")
        self.backend, = backends
        self.mailboxes = self.request("mailbox", "list")["mailboxes"]

    def request(self, *command, account=None):
        result = run_himalaya(self.binary, self.name, self.account if account is None else account,
                              ["--json", "-b", self.backend, *command], stdout=subprocess.PIPE)
        try:
            answers = [json.loads(line) for line in result.stdout.splitlines()]
            payload = answers[-1]
        except (IndexError, ValueError):
            raise DeleteError("Himalaya did not return a usable result; check the mailbox state") from None
        if result.returncode or payload.get("errors"):
            codes = [error.get("code") for error in payload.get("errors", [])]
            codes = ", ".join(code for code in codes if code) or payload.get("code")
            raise DeleteError(f"Himalaya reported {codes or 'a failure'}; check the mailbox state before retrying")
        return payload

    def mailbox_id(self, requested):
        aliases = self.account.get("mailbox", {}).get("alias", {})
        name = next((value for alias, value in aliases.items() if alias.lower() == requested.lower()), requested)
        if name == requested:
            role = [box["id"] for box in self.mailboxes if box.get("role") == name.lower()]
            if len(role) == 1:
                return role[0]
        exact = [box["id"] for box in self.mailboxes if name in (box["id"], box["name"])]
        if len(exact) != 1:
            raise DeleteError(f"Mailbox is missing or ambiguous: {requested!r}")
        return exact[0]

    def snapshot(self, mailbox):
        config = deepcopy(self.account)
        config.setdefault("mailbox", {})["alias"] = {"emails-selected": mailbox}
        result = self.request("envelope", "list", "-m", "emails-selected", "--page-size", "0", account=config)
        ids = [item["id"] for item in result["envelopes"]]
        if result["nextPage"] is not None or result["total"] != len(ids) or len(set(ids)) != len(ids):
            raise DeleteError("Mailbox listing is incomplete; nothing deleted")
        return ids

    def target(self, source, permanent):
        if permanent:
            return source
        target = self.mailbox_id("trash")
        if source == target:
            raise DeleteError("Cannot move Trash messages to Trash")
        return target

    def execute_maildir(self, source, ids, permanent):
        if not ids or len(set(ids)) != len(ids):
            raise DeleteError("Select one or more distinct message IDs")
        if any(not value or any(ord(char) < 32 or ord(char) == 127 for char in value) for value in ids):
            raise DeleteError("Invalid message ID")
        target = self.target(source, permanent)
        config = deepcopy(self.account)
        config.setdefault("mailbox", {})["alias"] = {"trash": target} if permanent else {}
        if permanent:
            # Himalaya deletes permanently only when source equals the trash.
            # Project exactly that source as the trash for this invocation.
            result = self.request("message", "delete", "-m", "trash", "--", *ids, account=config)
            if result.get("action") != "deleted":
                raise DeleteError("The backend did not confirm permanent deletion; inspect flags before retrying")
        else:
            result = self.request("message", "move", "--from", source, "--to", target, "--", *ids, account=config)
        if result.get("count") != len(ids) or result.get("queued") is not False:
            raise DeleteError("The backend did not confirm every requested change; inspect the mailbox before retrying")


def validate_uids(ids):
    if any(not re.fullmatch(r"[1-9][0-9]{0,9}", uid) or int(uid) > 4294967295 for uid in ids):
        raise DeleteError("IMAP message IDs must be numeric UIDs")
    if len(set(ids)) != len(ids):
        raise DeleteError("Select distinct IMAP message IDs")


class SelectedImapMailbox:
    """Keep UID selection, confirmation and writes on one authenticated connection."""

    def __init__(self, process, source):
        self.process = process
        self.tag = 0
        selected, _ = self.command("imap", "select", "--", source)
        self.uidvalidity = selected.get("uidValidity")
        if type(self.uidvalidity) is not int or self.uidvalidity <= 0:
            raise DeleteError("IMAP did not provide a valid mailbox UIDVALIDITY")

    def command(self, *argv):
        if any(any(ord(char) < 32 or ord(char) == 127 for char in value) for value in argv):
            raise DeleteError("Invalid character in IMAP command argument")
        try:
            self.process.stdin.write(shlex.join(argv) + "\n")
            self.process.stdin.flush()
            events = []
            for line in self.process.stdout:
                answer = json.loads(line)
                if "event" in answer:
                    events.append(answer)
                    continue
                if answer.get("status", "OK") != "OK" or answer.get("error") or answer.get("errors"):
                    break
                return answer, events
        except (OSError, ValueError):
            pass
        raise DeleteError("IMAP command failed or the session ended; inspect the mailbox before retrying")

    def raw(self, command):
        self.tag += 1
        tag = f"ED{self.tag}"
        result, events = self.command("imap", "raw", "--", f"{tag} {command}")
        completions = result.get("completions", [])
        if len(completions) != 1 or (completions[0].get("tag"), completions[0].get("status")) != (tag, "OK"):
            raise DeleteError("IMAP did not confirm the command; inspect the mailbox before retrying")
        selected_responses = [entry.get("text", "") for entry in events
                              if entry.get("kind", "").upper() in {"OK", "NO", "BAD", "BYE"}]
        selected_responses.append(f"[{completions[0].get('code') or ''}]")
        for response in selected_responses:
            uidvalidity = re.match(r"\[UIDVALIDITY ([0-9]+)\]", response, re.IGNORECASE)
            if response.upper().startswith("[CLOSED]") or (uidvalidity and int(uidvalidity[1]) != self.uidvalidity):
                raise DeleteError("IMAP mailbox selection changed; inspect the mailbox before retrying")
        if any(entry.get("kind", "").upper() == "BYE" for entry in events):
            raise DeleteError("IMAP server closed the selected session; inspect the mailbox before retrying")
        return events

    def snapshot(self):
        searches = [entry.get("text", "") for entry in self.raw("UID SEARCH ALL")
                    if entry.get("kind", "").upper() == "SEARCH"]
        if len(searches) != 1:
            raise DeleteError("IMAP did not return an unambiguous UID search result")
        ids = searches[0].split()
        validate_uids(ids)
        return ids

    def execute(self, target, ids, permanent):
        validate_uids(ids)
        sequence = ",".join(ids)
        if not sequence or len(sequence) > 4096:
            raise DeleteError("Select a smaller explicit set of IMAP message IDs")
        capability = {value.upper() for entry in self.raw("CAPABILITY")
                      if entry.get("kind", "").upper() == "CAPABILITY"
                      for value in entry.get("text", "").split()}
        required = "UIDPLUS" if permanent else "MOVE"
        if required not in capability:
            raise DeleteError(f"This operation requires IMAP {required}; no messages changed")
        if not set(ids).issubset(self.snapshot()):
            raise DeleteError("Selected IMAP messages changed or are missing; no messages changed")
        if permanent:
            self.raw(f"UID STORE {sequence} +FLAGS (\\Deleted)")
            self.raw(f"UID EXPUNGE {sequence}")
        else:
            self.command("imap", "move", "--no-select", "--", sequence, target)
        if set(ids).intersection(self.snapshot()):
            raise DeleteError("IMAP did not remove every requested UID; inspect the mailbox before retrying")


@contextmanager
def selected_imap(operation, source):
    with himalaya_command(operation.binary, operation.name, operation.account, "--json", "repl") as argv:
        with subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True, encoding="utf-8") as process:
            try:
                yield SelectedImapMailbox(process, source)
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()


def confirm_purge(args, ids):
    if args.purge and not args.force:
        print(f"This will permanently delete {len(ids)} message(s) from {args.folder}.")
        if input("Continue? [y/N] ") not in ("y", "Y"):
            raise DeleteError("Aborted")


def run_deletion(operation, args, source):
    permanent = args.permanent or args.purge
    if operation.backend == "imap":
        validate_uids(args.ids)
        target = operation.target(source, permanent)
        with selected_imap(operation, source) as session:
            ids = session.snapshot() if args.all or args.purge else args.ids
            if ids:
                confirm_purge(args, ids)
                session.execute(target, ids, permanent)
        return ids
    ids = operation.snapshot(source) if args.all or args.purge else args.ids
    if ids:
        confirm_purge(args, ids)
        operation.execute_maildir(source, ids, permanent)
    return ids


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True)
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--account", required=True)
    parser.add_argument("--folder", required=True)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--permanent", action="store_true")
    parser.add_argument("--purge", action="store_true")
    parser.add_argument("--force", action="store_true")
    parser.add_argument("ids", nargs="*")
    args = parser.parse_args(argv)
    if (args.all or args.purge) and args.ids:
        parser.error("choose explicit IDs or all, not both")
    if not (args.ids or args.all or args.purge):
        parser.error("Usage: emails delete <id> [id...] or emails delete --all")
    try:
        with args.config.open("rb") as file:
            account = project_account(tomllib.load(file), args.account)
        operation = MailboxDeletion(args.binary, args.account, account)
        source = operation.mailbox_id(args.folder)
        ids = run_deletion(operation, args, source)
        if not ids:
            print(f"{args.folder} is empty")
            return 0
    except (DeleteError, ConfigError, OSError, KeyError, EOFError, tomllib.TOMLDecodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    if args.purge:
        print(f"Purged {len(ids)} message(s) from {args.folder}")
    elif args.permanent:
        print(f"Permanently deleted {len(ids)} message(s) from {args.folder}")
    else:
        print(f"Moved {len(ids)} message(s) to Trash")
    return 0


if __name__ == "__main__":
    sys.exit(main())
