"""Tests for the raw MIME boundary independent of the mail transport."""

from email import policy
from email.parser import BytesParser
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from compose_message import compose, reply_headers, signing_key
from verify_message import signature_status


HEADERS = {
    "From": "Fixture <sender@example.invalid>",
    "To": "recipient@example.invalid",
    "Subject": "MIME migration fixture",
}


class ComposeTest(unittest.TestCase):
    def test_literal_mml_in_body_and_attachment_are_not_interpreted(self):
        with tempfile.TemporaryDirectory() as directory:
            attachment = Path(directory) / "A file with spaces.bin"
            attachment.write_bytes(b"\0\xff\r\n")
            body = '<p>Hi</p>\n<#part filename="/not-an-attachment">'
            raw = compose(HEADERS, body, "html", [attachment])
        message = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(message.get_body().get_content().splitlines(), body.splitlines())
        part, = message.iter_attachments()
        self.assertEqual(part.get_filename(), attachment.name)
        self.assertEqual(part.get_payload(decode=True), b"\0\xff\r\n")

    def test_embedded_header_is_rejected(self):
        with self.assertRaises(ValueError):
            compose({**HEADERS, "Subject": "hello\r\nBcc: elsewhere@example.invalid"}, "body", "plain", [])

    def test_legacy_signing_command_selects_a_key_but_is_not_executed(self):
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory) / "fixture.toml"
            config.write_text("""[accounts.fixture]
pgp.sign-cmd = "gpg --local-user '<sender@example.invalid>' --sign --quiet --armor"
""")
            self.assertEqual(signing_key(config, "fixture"), "<sender@example.invalid>")
            config.write_text("""[accounts.fixture]
pgp.sign-cmd = "gpg --sign; printf unexpected"
""")
            with self.assertRaisesRegex(ValueError, "Unsupported GPG signing command"):
                signing_key(config, "fixture")

    def test_reply_uses_reply_to_and_preserves_thread(self):
        with tempfile.TemporaryDirectory() as directory:
            original = Path(directory) / 'original.eml'
            original.write_bytes(
                b'From: author@example.invalid\r\nReply-To: Reply <list@example.invalid>\r\n'
                b'Subject: Topic\r\nMessage-ID: <parent@example.invalid>\r\n'
                b'References: <root@example.invalid>\r\n\r\nBody\r\n'
            )
            self.assertEqual(reply_headers(original, 'sender@example.invalid'), {
                'To': 'Reply <list@example.invalid>', 'Subject': 'Re: Topic',
                'In-Reply-To': '<parent@example.invalid>',
                'References': '<root@example.invalid> <parent@example.invalid>',
            })
            with self.assertRaisesRegex(ValueError, 'own address'):
                reply_headers(original, 'LIST@example.invalid')

    @unittest.skipUnless(shutil.which("gpg"), "GPG not installed")
    def test_detached_signature_verifies_over_wire_bytes(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key_home = root / "gnupg"
            key_home.mkdir(mode=0o700)
            key = "<sender@example.invalid>"
            with patch.dict(os.environ, {"GNUPGHOME": str(key_home)}):
                subprocess.run([
                    "gpg", "--batch", "--pinentry-mode", "loopback", "--passphrase", "",
                    "--quick-generate-key", "Fixture <sender@example.invalid>", "ed25519", "sign", "1d",
                ], check=True, capture_output=True)
                attachment = root / "sample.txt"
                attachment.write_text("fixture attachment")
                raw = compose(HEADERS, "Signed fixture ☺", "plain", [attachment], key)
                message = BytesParser(policy=policy.default).parsebytes(raw)
                self.assertEqual(message.get_content_type(), "multipart/signed")
                entity, signature = list(message.iter_parts())
                self.assertEqual(entity.get_content_type(), "multipart/mixed")
                self.assertEqual(signature.get_filename(), "signature.asc")
                self.assertEqual(signature["Content-Description"], "OpenPGP digital signature")
                marker = b"\r\n--" + message.get_boundary().encode("ascii")
                body = root / "entity.mime"
                sig = root / "signature.asc"
                body.write_bytes(raw.split(marker + b"\r\n", 1)[1].split(marker, 1)[0])
                sig.write_bytes(signature.get_payload(decode=True))
                subprocess.run(["gpg", "--verify", str(sig), str(body)], check=True, capture_output=True)
                self.assertEqual(signature_status(raw), '(✓ Signed by Fixture <sender@example.invalid>)')
                self.assertEqual(signature_status(raw.replace(b'Signed fixture', b'Tampered data')),
                                 '(✗ Bad signature)')


if __name__ == "__main__":
    unittest.main()
