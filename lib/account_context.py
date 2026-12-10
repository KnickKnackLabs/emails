"""Resolve an email account with the same policy as the Bash callers."""

import os
import subprocess
from dataclasses import dataclass
from pathlib import Path


class AccountResolutionError(ValueError):
    pass


@dataclass(frozen=True)
class AccountContext:
    binary: str
    config: Path
    name: str


def resolve_account(requested: str = "") -> AccountContext:
    # Until the other account consumers migrate, keep one source of truth.
    resolver = r"""
EMAILS_NO_ACCOUNT_RESOLUTION=1 source "$1"
email_load_account "$2"
printf '%s\0' "$HIMALAYA_BIN" "$CONFIG_FILE" "$ACCOUNT"
"""
    script = Path(__file__).with_name("email.sh")
    result = subprocess.run(
        ["bash", "-euo", "pipefail", "-c", resolver, "emails", script, requested],
        capture_output=True,
        check=False,
    )
    if result.returncode:
        message = (
            os.fsdecode(result.stderr).strip() or "Could not resolve the email account"
        )
        raise AccountResolutionError(message)
    binary, config, name, _ = os.fsdecode(result.stdout).split("\0")
    return AccountContext(binary=binary, config=Path(config), name=name)
