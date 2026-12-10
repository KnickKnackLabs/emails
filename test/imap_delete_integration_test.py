import os
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from delete_messages import DeleteError, MailboxDeletion, selected_imap


class ImapFixture(socketserver.StreamRequestHandler):
    """One synthetic mailbox; two messages are already flagged, one unselected."""

    def handle(self):
        self.request.settimeout(4)
        capabilities = self.server.capabilities
        selected = False
        present = True
        searches = 0
        self.send(f"* PREAUTH [CAPABILITY {capabilities}] local fixture")
        for line in self.rfile:
            tag, _, command = line.decode("ascii").strip().partition(" ")
            self.server.commands.append(command)
            verb = command.upper()
            if verb == "CAPABILITY":
                self.send(f"* CAPABILITY {capabilities}")
            elif verb.startswith("LIST "):
                self.send('* LIST (\\HasNoChildren) "/" "INBOX"')
            elif verb in ('SELECT INBOX', 'SELECT "INBOX"'):
                selected = True
                self.send("* FLAGS (\\Deleted \\Seen)", "* 2 EXISTS", "* 0 RECENT",
                          "* OK [UIDVALIDITY 42] valid", "* OK [UIDNEXT 100] next")
            elif selected and verb == "UID SEARCH ALL":
                searches += 1
                if searches == 2 and self.server.reset_during_confirmation:
                    self.send("* OK [UIDVALIDITY 43] mailbox replaced")
                self.send("* SEARCH 42 93" if present else "* SEARCH 93")
            elif selected and verb == "UID STORE 42 +FLAGS (\\DELETED)":
                self.send("* 1 FETCH (UID 42 FLAGS (\\Deleted))")
            elif selected and verb in ('UID EXPUNGE 42', 'UID MOVE 42 TRASH', 'UID MOVE 42 "TRASH"'):
                present = False
                self.send("* 1 EXPUNGE")
            elif verb == "LOGOUT":
                self.send("* BYE fixture logout", f"{tag} OK logout")
                return
            else:
                self.send(f"{tag} BAD unexpected fixture command")
                continue
            self.send(f"{tag} OK completed")

    def send(self, *lines):
        self.wfile.write(("\r\n".join(lines) + "\r\n").encode("ascii"))


@unittest.skipUnless(os.environ.get("HIMALAYA_V3_TEST_BINARY"), "requires a stock Himalaya 3 binary")
class ImapWireTests(unittest.TestCase):
    def attempt(self, uidplus, reset_during_confirmation=False, move=False):
        with socketserver.ThreadingTCPServer(("127.0.0.1", 0), ImapFixture) as server:
            server.capabilities = "IMAP4rev1" + (" UIDPLUS" if uidplus else "") + (" MOVE" if move else "")
            server.commands = []
            server.reset_during_confirmation = reset_during_confirmation
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                account = {"email": "fixture@example.invalid", "imap": {
                    "server": f"imap://127.0.0.1:{server.server_address[1]}", "starttls": False,
                }}
                operation = MailboxDeletion(os.environ["HIMALAYA_V3_TEST_BINARY"], "fixture", account)
                source = operation.mailbox_id("INBOX")
                with selected_imap(operation, source) as session:
                    if reset_during_confirmation:
                        self.assertEqual(session.snapshot(), ["42", "93"])
                        with self.assertRaisesRegex(DeleteError, "selection changed"):
                            session.execute(source, ["42"], permanent=True)
                    elif move:
                        session.execute("Trash", ["42"], permanent=False)
                    elif uidplus:
                        session.execute(source, ["42"], permanent=True)
                    else:
                        with self.assertRaisesRegex(DeleteError, "requires IMAP UIDPLUS"):
                            session.execute(source, ["42"], permanent=True)
            finally:
                server.shutdown()
                worker.join()
            return [command.upper() for command in server.commands]

    def test_uidplus_expunge_is_scoped_to_selected_uid(self):
        commands = self.attempt(uidplus=True)
        self.assertEqual([command for command in commands if "EXPUNGE" in command], ["UID EXPUNGE 42"])

    def test_no_uidplus_issues_no_store_or_expunge(self):
        commands = self.attempt(uidplus=False)
        self.assertFalse(any("STORE" in command or "EXPUNGE" in command for command in commands))

    def test_move_uses_only_selected_uid_and_leaves_other_flags_alone(self):
        commands = self.attempt(uidplus=False, move=True)
        self.assertEqual([command.replace('"', '') for command in commands if ' MOVE ' in command],
                         ["UID MOVE 42 TRASH"])
        self.assertFalse(any("STORE" in command or "EXPUNGE" in command for command in commands))

    def test_uidvalidity_change_after_snapshot_aborts_before_store(self):
        commands = self.attempt(uidplus=True, reset_during_confirmation=True)
        self.assertEqual(sum(command.startswith("SELECT ") for command in commands), 1)
        self.assertFalse(any("STORE" in command or "EXPUNGE" in command for command in commands))
