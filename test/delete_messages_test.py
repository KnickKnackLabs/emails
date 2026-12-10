import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from delete_messages import DeleteError, MailboxDeletion, validate_uids


class DeletionValidationTests(unittest.TestCase):
    def test_wildcard_is_not_a_uid(self):
        with self.assertRaisesRegex(DeleteError, "numeric UIDs"):
            validate_uids(["1:*"])

    def test_partial_maildir_snapshot_rejected(self):
        operation = MailboxDeletion.__new__(MailboxDeletion)
        operation.account = {"maildir": {}}
        operation.request = Mock(return_value={"envelopes": [{"id": "1"}], "nextPage": 2, "total": 2})
        with self.assertRaisesRegex(DeleteError, "incomplete"):
            operation.snapshot("INBOX")


@unittest.skipUnless(os.environ.get("HIMALAYA_V3_TEST_BINARY"), "requires a stock Himalaya 3 binary")
class MaildirDeletionTests(unittest.TestCase):
    def test_permanent_delete_and_purge_leave_other_mail_alone(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            maildir = root / "mail"
            config = root / "account.toml"
            for uid, folder in [("only-this", ""), ("leave-this", ""), ("also-delete", "Deleted Items")]:
                base = maildir / folder
                for directory in ("cur", "new", "tmp"):
                    (base / directory).mkdir(parents=True, exist_ok=True)
                (base / "new" / uid).write_bytes(
                    f"From: test@example.invalid\r\nSubject: {uid}\r\n\r\nFixture\r\n".encode())
            config.write_text(f'''[accounts.fixture]
email = "test@example.invalid"
maildir.root = "{maildir}"
mailbox.alias.trash = "Deleted Items"
''')
            deletion = MailboxDeletion.from_config(os.environ["HIMALAYA_V3_TEST_BINARY"], "fixture", config)
            with deletion.select("INBOX", permanent=True, requested_ids=["only-this"]) as mailbox:
                mailbox.execute(["only-this"])
            self.assertFalse((maildir / "new/only-this").exists())
            remaining = maildir / "new/leave-this"
            self.assertTrue(remaining.exists())

            target = maildir / "Deleted Items/new/also-delete"
            with deletion.select("trash", permanent=True) as mailbox:
                self.assertEqual(mailbox.snapshot(), ["also-delete"])
                self.assertTrue(target.exists())
                mailbox.execute(["also-delete"])
            self.assertFalse(target.exists())
            self.assertTrue(remaining.exists())
