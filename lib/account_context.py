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


# Keep the same account policy as the Bash callers until they migrate.
_ACCOUNT_PROBE = r"""
EMAILS_NO_ACCOUNT_RESOLUTION=1 source "$1"
email_load_account "$2"
printf '%s\0' "$HIMALAYA_BIN" "$CONFIG_FILE" "$ACCOUNT"
"""


def _decode_context(output: bytes) -> AccountContext:
    fields = os.fsdecode(output).split("\0")
    if len(fields) != 4 or fields[-1] or not all(fields[:3]):
        raise AccountResolutionError("Invalid response from the email account resolver")

    binary, config, name, _ = fields
    return AccountContext(binary=binary, config=Path(config), name=name)


def resolve_account(requested: str = "") -> AccountContext:
    script = Path(__file__).with_name("email.sh")
    command = [
        "bash",
        "-euo",
        "pipefail",
        "-c",
        _ACCOUNT_PROBE,
        "emails",
        script,
        requested,
    ]
    result = subprocess.run(command, capture_output=True, check=False)

    if result.returncode:
        message = os.fsdecode(result.stderr).strip()
        raise AccountResolutionError(message or "Could not resolve the email account")

    return _decode_context(result.stdout)
