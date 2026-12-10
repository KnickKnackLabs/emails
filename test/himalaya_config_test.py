"""Unit tests for the per-command Himalaya v3 configuration boundary."""

import os
from pathlib import Path
import subprocess
import sys
import tempfile
import tomllib
import unittest

lib = Path(__file__).resolve().parents[1] / "lib"
sys.path.insert(0, str(lib))
from himalaya_config import ConfigError, project_account, toml_value


LEGACY = r'''
[accounts.work]
email = "sender@example.invalid"
backend.type = "imap"
backend.host = "imap.example.invalid"
backend.port = 993
backend.encryption.type = "tls"
backend.login = "imap-user"
backend.auth.type = "password"
backend.auth.raw = 'secret "with" \ backslash'
message.send.backend.type = "smtp"
message.send.backend.host = "smtp.example.invalid"
message.send.backend.port = 587
message.send.backend.encryption.type = "start-tls"
message.send.backend.login = "smtp-user"
message.send.backend.auth.type = "password"
message.send.backend.auth.cmd = "test-password-command"
message.send.save-copy = true
folder.alias.trash = "Deleted"
pgp.sign-cmd = "must-not-reach-himalaya"

[accounts.personal]
email = "other@example.invalid"
'''


class ProjectAccountTest(unittest.TestCase):
    def test_legacy_translation_preserves_auth_tls_and_mailbox_roles(self):
        source = tomllib.loads(LEGACY)
        account = project_account(source, "work")
        self.assertEqual(account["imap"], {
            "server": "imaps://imap.example.invalid:993", "starttls": False,
            "sasl": {"login": {"username": "imap-user", "password": {"raw": 'secret "with" \\ backslash'}}},
        })
        self.assertEqual(account["smtp"], {
            "server": "smtp://smtp.example.invalid:587", "starttls": True,
            "sasl": {"plain": {"username": "smtp-user", "password": {"command": "test-password-command"}}},
        })
        self.assertEqual(account["mailbox"], {"alias": {"trash": "Deleted"}})
        self.assertEqual(account["message"], {"send": {"save-copy": True}})
        self.assertNotIn("pgp", account)
        self.assertIn("pgp", source["accounts"]["work"])
        self.assertEqual(tomllib.loads("account = " + toml_value(account))["account"], account)

    def test_legacy_default_keeps_sent_copy_but_explicit_false_is_preserved(self):
        source = tomllib.loads(LEGACY)
        send = source["accounts"]["work"]["message"]["send"]
        del send["save-copy"]
        self.assertIs(project_account(source, "work")["message"]["send"]["save-copy"], True)
        send["save-copy"] = False
        self.assertIs(project_account(source, "work")["message"]["send"]["save-copy"], False)

    def test_authentication_does_not_downgrade_to_cleartext(self):
        source = tomllib.loads(LEGACY)
        source["accounts"]["work"]["backend"]["encryption"]["type"] = "none"
        with self.assertRaisesRegex(ConfigError, "without TLS"):
            project_account(source, "work")

    def test_unknown_legacy_options_fail_closed(self):
        source = tomllib.loads(LEGACY)
        source["accounts"]["work"]["backend"]["tls-custom"] = True
        with self.assertRaisesRegex(ConfigError, "Unsupported settings"):
            project_account(source, "work")

    def test_native_account_passes_through_without_email_signing_policy(self):
        source = {"accounts": {"work": {
            "email": "fixture@example.invalid", "pgp": {"sign-cmd": "test"},
            "maildir": {"root": "/tmp/test"},
        }}}
        self.assertEqual(project_account(source, "work"), {
            "email": "fixture@example.invalid", "maildir": {"root": "/tmp/test"},
        })

    def test_child_sees_only_selected_account_and_temp_file_is_removed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / "legacy.toml"
            config.write_text(LEGACY)
            capture = root / "capture"
            binary = root / "fake-himalaya"
            binary.write_text(f"#!{sys.executable}\n" + '''
import os, stat, sys, tomllib
from pathlib import Path
assert sys.argv[1] == '-c'
assert sys.argv[3:] == ['-a', 'work', 'account', 'list']
assert os.environ['RUST_LOG'] == 'error'
config = Path(sys.argv[2])
assert stat.S_IMODE(config.stat().st_mode) == 0o600
assert stat.S_IMODE(config.parent.stat().st_mode) == 0o700
assert list(tomllib.loads(config.read_text())['accounts']) == ['work']
Path(os.environ['CAPTURE']).write_text(str(config))
sys.exit(3)
''')
            binary.chmod(0o700)
            result = subprocess.run([
                sys.executable, str(lib / "himalaya_config.py"), str(binary), str(config), "work",
                "--", "account", "list",
            ], env={**os.environ, "CAPTURE": str(capture), "RUST_LOG": "trace"}, check=False)
            self.assertEqual(result.returncode, 3)
            self.assertFalse(Path(capture.read_text()).exists())
            self.assertEqual(config.read_text(), LEGACY)


if __name__ == "__main__":
    unittest.main()
