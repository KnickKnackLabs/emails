"""Run Himalaya with a private v3 view of one configured emails account."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import tomllib
from contextlib import contextmanager
from pathlib import Path


class ConfigError(ValueError):
    """Configuration cannot be translated without changing its meaning."""


def require_keys(config, allowed, section):
    if not isinstance(config, dict) or config.keys() - set(allowed):
        raise ConfigError(f"Unsupported settings in {section}")


def legacy_network(config, protocol):
    require_keys(config, {"type", "host", "port", "login", "auth", "encryption"}, protocol)
    host, port, username = (config.get(key) for key in ("host", "port", "login"))
    if not isinstance(host, str) or not re.fullmatch(r"[A-Za-z0-9.-]+|\[[0-9A-Fa-f:]+\]", host):
        raise ConfigError(f"Invalid {protocol} host")
    if type(port) is not int or not 1 <= port <= 65535:
        raise ConfigError(f"Invalid {protocol} port")
    if not isinstance(username, str) or not username:
        raise ConfigError(f"Missing {protocol} login")

    encryption = config.get("encryption", {})
    require_keys(encryption, {"type"}, f"{protocol} encryption")
    mode = encryption.get("type", "tls")
    if mode not in ("tls", "start-tls", "starttls"):
        raise ConfigError(f"Refusing to translate {protocol} without TLS")
    scheme = protocol + ("s" if mode == "tls" else "")

    auth = config.get("auth", {})
    require_keys(auth, {"type", "raw", "cmd"}, f"{protocol} authentication")
    sources = [key for key in ("raw", "cmd") if key in auth]
    if auth.get("type", "password") != "password" or len(sources) != 1:
        raise ConfigError(f"Expected one {protocol} password source")
    source = sources[0]
    if not isinstance(auth[source], str) or not auth[source]:
        raise ConfigError(f"Invalid {protocol} password source")
    password = {"raw" if source == "raw" else "command": auth[source]}
    method = "login" if protocol == "imap" else "plain"
    return {
        "server": f"{scheme}://{host}:{port}",
        "starttls": mode != "tls",
        "sasl": {method: {"username": username, "password": password}},
    }


def project_account(config, name):
    require_keys(config, {"accounts"}, "configuration root")
    accounts = config.get("accounts", {})
    account = accounts.get(name) if isinstance(accounts, dict) else None
    if not isinstance(account, dict) or not isinstance(account.get("email"), str) or not account["email"]:
        raise ConfigError("Selected account has no email address")

    if "backend" not in account and "backend" not in account.get("message", {}).get("send", {}):
        # Native v3 account: PGP remains an emails-owned setting.
        return {key: value for key, value in account.items() if key != "pgp"}

    require_keys(account, {
        "backend", "message", "pgp", "folder", "email", "display-name", "default", "downloads-dir",
    }, "legacy account")
    transport = {
        key: account[key] for key in ("email", "display-name", "default", "downloads-dir") if key in account
    }
    folder = account.get("folder", {})
    require_keys(folder, {"alias"}, "legacy folders")
    if folder:
        transport["mailbox"] = folder

    backend = account.get("backend", {})
    if backend.get("type") == "imap":
        transport["imap"] = legacy_network(backend, "imap")
    elif backend.get("type") == "maildir":
        require_keys(backend, {"type", "root-dir"}, "legacy Maildir")
        if not isinstance(backend.get("root-dir"), str) or not backend["root-dir"]:
            raise ConfigError("Missing legacy Maildir root")
        transport["maildir"] = {"root": backend["root-dir"]}
    else:
        raise ConfigError("Unsupported legacy receive backend")

    message = account.get("message", {})
    require_keys(message, {"send"}, "legacy message settings")
    send = message.get("send", {})
    require_keys(send, {"backend", "save-copy"}, "legacy send settings")
    if "backend" in send:
        if send["backend"].get("type") != "smtp":
            raise ConfigError("Unsupported legacy send backend")
        transport["smtp"] = legacy_network(send["backend"], "smtp")
    if "smtp" in transport or "save-copy" in send:
        # Himalaya v1 saved a Sent copy by default; stock v3 does not.
        save_copy = send.get("save-copy", True)
        if not isinstance(save_copy, bool):
            raise ConfigError("Expected a boolean legacy save-copy setting")
        transport["message"] = {"send": {"save-copy": save_copy}}
    return transport


def toml_value(value):
    # Keys and strings are always quoted; no setting can inject a TOML line.
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False).replace("\x7f", "\\u007f")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(map(toml_value, value)) + "]"
    if isinstance(value, dict):
        entries = (f"{toml_value(key)} = {toml_value(item)}" for key, item in value.items())
        return "{ " + ", ".join(entries) + " }"
    raise ConfigError("Unsupported value type in account settings")


@contextmanager
def himalaya_command(binary, name, account, *command):
    projected = f"[accounts]\n{toml_value(name)} = {toml_value(account)}\n"
    with tempfile.TemporaryDirectory(prefix="emails-v3-") as directory:
        config = Path(directory) / "account.toml"
        with open(config, "x", encoding="utf-8", opener=private_file) as out:
            out.write(projected)
        argv = [binary, "-c", str(config), "-a", name, *command]
        yield argv, {**os.environ, "RUST_LOG": "error"}


def run_himalaya(binary, name, account, command, **options):
    with himalaya_command(binary, name, account, *command) as (argv, environment):
        return subprocess.run(argv, check=False, env=environment, **options)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary")
    parser.add_argument("config", type=Path)
    parser.add_argument("account")
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        with args.config.open("rb") as source:
            account = project_account(tomllib.load(source), args.account)
        command = args.command[1:] if args.command[:1] == ["--"] else args.command
        return run_himalaya(args.binary, args.account, account, command).returncode
    except tomllib.TOMLDecodeError:
        parser.exit(2, "Error: invalid TOML in emails account configuration\n")
    except (OSError, ConfigError) as error:
        parser.exit(2, f"Error: {error}\n")
    except AttributeError:
        parser.exit(2, "Error: expected tables in emails account configuration\n")


def private_file(path, flags):
    return os.open(path, flags, 0o600)


if __name__ == "__main__":
    sys.exit(main())
