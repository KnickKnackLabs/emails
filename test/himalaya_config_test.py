"""Unit tests for the per-command Himalaya v3 configuration boundary."""

import json
import os
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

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
    def setUp(self):
        self.source = tomllib.loads(LEGACY)

    def test_legacy_imap_uses_implicit_tls_and_raw_password(self):
        account = project_account(self.source, "work")

        self.assertEqual(account["imap"], {
            "server": "imaps://imap.example.invalid:993", "starttls": False,
            "sasl": {"login": {"username": "imap-user", "password": {"raw": 'secret "with" \\ backslash'}}},
        })

    def test_legacy_smtp_uses_starttls_and_password_command(self):
        account = project_account(self.source, "work")

        self.assertEqual(account["smtp"], {
            "server": "smtp://smtp.example.invalid:587", "starttls": True,
            "sasl": {"plain": {"username": "smtp-user", "password": {"command": "test-password-command"}}},
        })

    def test_legacy_trash_alias_is_preserved(self):
        account = project_account(self.source, "work")

        self.assertEqual(account["mailbox"], {"alias": {"trash": "Deleted"}})

    def test_legacy_explicit_sent_copy_is_enabled(self):
        account = project_account(self.source, "work")

        self.assertIs(account["message"]["send"]["save-copy"], True)

    def test_legacy_default_keeps_sent_copy(self):
        del self.source["accounts"]["work"]["message"]["send"]["save-copy"]

        account = project_account(self.source, "work")

        self.assertIs(account["message"]["send"]["save-copy"], True)

    def test_legacy_explicit_false_disables_sent_copy(self):
        self.source["accounts"]["work"]["message"]["send"]["save-copy"] = False

        account = project_account(self.source, "work")

        self.assertIs(account["message"]["send"]["save-copy"], False)

    def test_legacy_signing_policy_stays_in_the_source(self):
        account = project_account(self.source, "work")

        self.assertNotIn("pgp", account)
        self.assertEqual(self.source["accounts"]["work"]["pgp"], {"sign-cmd": "must-not-reach-himalaya"})

    def test_projected_account_round_trips_through_toml(self):
        account = project_account(self.source, "work")

        self.assertEqual(tomllib.loads("account = " + toml_value(account))["account"], account)

    def test_authentication_does_not_downgrade_to_cleartext(self):
        self.source["accounts"]["work"]["backend"]["encryption"]["type"] = "none"

        with self.assertRaisesRegex(ConfigError, "without TLS"):
            project_account(self.source, "work")

    def test_unknown_legacy_options_fail_closed(self):
        self.source["accounts"]["work"]["backend"]["tls-custom"] = True

        with self.assertRaisesRegex(ConfigError, "Unsupported settings"):
            project_account(self.source, "work")

    def test_native_account_passes_through_without_email_signing_policy(self):
        source = {"accounts": {"work": {
            "email": "fixture@example.invalid", "pgp": {"sign-cmd": "test"},
            "maildir": {"root": "/tmp/test"},
        }}}
        self.assertEqual(project_account(source, "work"), {
            "email": "fixture@example.invalid", "maildir": {"root": "/tmp/test"},
        })


class HimalayaInvocationTest(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.config = root / "legacy.toml"
        self.config.write_text(LEGACY)
        self.capture = root / "capture.json"
        binary = root / "fake-himalaya"
        binary.write_text(f"#!{sys.executable}\n" + '''
import json
import os
import stat
import sys
import tomllib
from pathlib import Path

config = Path(sys.argv[2])
observation = {
    "argv": sys.argv[1:],
    "rust_log": os.environ.get("RUST_LOG"),
    "config_mode": stat.S_IMODE(config.stat().st_mode),
    "directory_mode": stat.S_IMODE(config.parent.stat().st_mode),
    "accounts": list(tomllib.loads(config.read_text())["accounts"]),
}
Path(os.environ["CAPTURE"]).write_text(json.dumps(observation))
sys.exit(3)
''')
        binary.chmod(0o700)
        self.result = subprocess.run([
            sys.executable, str(lib / "himalaya_config.py"), str(binary), str(self.config), "work",
            "--", "account", "list",
        ], env={**os.environ, "CAPTURE": str(self.capture), "RUST_LOG": "trace"}, check=False)

    def observation(self):
        return json.loads(self.capture.read_text())

    def test_child_is_given_config_account_and_command_arguments(self):
        flag, _, *args = self.observation()["argv"]

        self.assertEqual(flag, "-c")
        self.assertEqual(args, ["-a", "work", "account", "list"])

    def test_child_logging_is_limited_to_errors(self):
        self.assertEqual(self.observation()["rust_log"], "error")

    def test_child_sees_only_the_selected_account(self):
        self.assertEqual(self.observation()["accounts"], ["work"])

    def test_projected_config_and_directory_have_private_permissions(self):
        observation = self.observation()

        self.assertEqual(observation["config_mode"], 0o600)
        self.assertEqual(observation["directory_mode"], 0o700)

    def test_child_exit_status_is_propagated(self):
        self.assertEqual(self.result.returncode, 3)

    def test_projected_config_is_removed_after_child_failure(self):
        config_path = Path(self.observation()["argv"][1])

        self.assertFalse(config_path.exists())

    def test_original_config_is_not_modified(self):
        self.assertEqual(self.config.read_text(), LEGACY)


if __name__ == "__main__":
    unittest.main()
