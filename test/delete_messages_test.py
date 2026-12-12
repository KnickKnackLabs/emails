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
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.maildir = root / "mail"
        config = root / "account.toml"
        config.write_text(f'''[accounts.fixture]
email = "test@example.invalid"
maildir.root = "{self.maildir}"
mailbox.alias.trash = "Deleted Items"
''')
        self.inbox_target = self.deposit_message("only-this")
        self.inbox_bystander = self.deposit_message("leave-this")
        self.trash_target = self.deposit_message("also-delete", folder="Deleted Items")
        self.deletion = MailboxDeletion.from_config(os.environ["HIMALAYA_V3_TEST_BINARY"], "fixture", config)

    def deposit_message(self, uid, *, folder=""):
        base = self.maildir / folder
        for directory in ("cur", "new", "tmp"):
            (base / directory).mkdir(parents=True, exist_ok=True)

        message = base / "new" / uid
        message.write_bytes(f"From: test@example.invalid\r\nSubject: {uid}\r\n\r\nFixture\r\n".encode())
        return message

    def test_permanent_delete_removes_only_the_requested_message(self):
        with self.deletion.select("INBOX", permanent=True, requested_ids=["only-this"]) as mailbox:
            mailbox.execute(["only-this"])

        self.assertFalse(self.inbox_target.exists())
        self.assertTrue(self.inbox_bystander.exists())
        self.assertTrue(self.trash_target.exists())

    def test_trash_snapshot_is_read_only(self):
        with self.deletion.select("trash", permanent=True) as mailbox:
            self.assertEqual(mailbox.snapshot(), ["also-delete"])
            self.assertTrue(self.trash_target.exists())

    def test_purge_empties_aliased_trash_without_touching_inbox(self):
        with self.deletion.select("trash", permanent=True) as mailbox:
            mailbox.execute(mailbox.snapshot())

        self.assertFalse(self.trash_target.exists())
        self.assertTrue(self.inbox_target.exists())
        self.assertTrue(self.inbox_bystander.exists())
