"""Adapt the mise delete and purge tasks to the existing deletion command."""

import os
import shlex
import subprocess
import sys

from delete_messages import main as delete_messages


def run_delete_task(*, purge=False):
    # Keep email.sh authoritative until the other account consumers migrate.
    # Only export the context needed here, not credentials or shell variables.
    resolver = r"""
source "$MISE_CONFIG_ROOT/lib/email.sh"
printf '%s\0' "$HIMALAYA_BIN" "$CONFIG_FILE" "$ACCOUNT"
"""
    context = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", resolver],
        stdout=subprocess.PIPE,
        check=False,
    )
    if context.returncode:
        return context.returncode

    binary, config, account, _ = os.fsdecode(context.stdout).split("\0")
    folder = os.environ.get("usage_folder") or ("Trash" if purge else "INBOX")
    args = [
        "--binary",
        binary,
        "--config",
        config,
        "--account",
        account,
        "--folder",
        folder,
    ]
    if purge:
        args.append("--purge")
        if os.environ.get("usage_force") == "true":
            args.append("--force")
    else:
        if os.environ.get("usage_all") == "true":
            args.append("--all")
        if os.environ.get("usage_permanent") == "true":
            args.append("--permanent")
        args.append("--")
        args.extend(filter(None, shlex.split(os.environ.get("usage_ids", ""))))
    return delete_messages(args)


def main(*, purge=False):
    try:
        return run_delete_task(purge=purge)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
