"""Tests for the raw MIME boundary independent of the mail transport."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from email import policy
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
from compose_message import compose, reply_headers, signing_key
from verify_message import signature_status

HEADERS = {
    "From": "Fixture <sender@example.invalid>",
    "To": "recipient@example.invalid",
    "Subject": "MIME migration fixture",
}
ATTACHMENT_BYTES = b"\0\xff\r\n"


def parse_message(raw):
    return BytesParser(policy=policy.default).parsebytes(raw)


class ComposeTests(unittest.TestCase):
    def test_mml_markup_stays_literal_in_the_body(self):
        body = '<p>Hi</p>\n<#part filename="/not-an-attachment">'

        message = parse_message(compose(HEADERS, body, "html", []))

        rendered_body = message.get_body().get_content()
        self.assertEqual(rendered_body.splitlines(), body.splitlines())
        self.assertEqual(list(message.iter_attachments()), [])

    def test_embedded_header_is_rejected(self):
        headers = {**HEADERS, "Subject": "hello\r\nBcc: elsewhere@example.invalid"}

        with self.assertRaises(ValueError):
            compose(headers, "body", "plain", [])


class AttachmentTests(unittest.TestCase):
    def compose_attachment(self, filename):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        attachment = Path(directory) / filename
        attachment.write_bytes(ATTACHMENT_BYTES)

        message = parse_message(compose(HEADERS, "body", "plain", [attachment]))
        (part,) = message.iter_attachments()
        return part

    def test_attachment_filename_keeps_spaces(self):
        part = self.compose_attachment("A file with spaces.bin")

        self.assertEqual(part.get_filename(), "A file with spaces.bin")

    def test_attachment_preserves_binary_bytes(self):
        part = self.compose_attachment("binary.bin")

        self.assertEqual(part.get_payload(decode=True), ATTACHMENT_BYTES)


class SigningKeyTests(unittest.TestCase):
    def signing_config(self, command):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        config = Path(directory) / "account.toml"
        config.write_text(f'[accounts.fixture]\npgp.sign-cmd = "{command}"\n')
        return config

    def test_legacy_signing_command_selects_the_configured_key(self):
        config = self.signing_config(
            "gpg --local-user '<sender@example.invalid>' --sign --quiet --armor"
        )

        self.assertEqual(signing_key(config, "fixture"), "<sender@example.invalid>")

    def test_resolving_a_signing_key_does_not_run_gpg(self):
        config = self.signing_config(
            "gpg --local-user '<sender@example.invalid>' --sign --quiet --armor"
        )

        with patch("compose_message.subprocess.run") as run:
            signing_key(config, "fixture")

        run.assert_not_called()

    def test_unsupported_signing_command_is_rejected(self):
        config = self.signing_config("gpg --sign; printf unexpected")

        with self.assertRaisesRegex(ValueError, "Unsupported GPG signing command"):
            signing_key(config, "fixture")


class ReplyHeaderTests(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        self.original = Path(directory) / "original.eml"
        self.original.write_bytes(
            b"From: author@example.invalid\r\n"
            b"Reply-To: Reply <list@example.invalid>\r\n"
            b"Subject: Topic\r\n"
            b"Message-ID: <parent@example.invalid>\r\n"
            b"References: <root@example.invalid>\r\n"
            b"\r\nBody\r\n"
        )

    def test_reply_to_takes_precedence_over_from(self):
        headers = reply_headers(self.original, "sender@example.invalid")

        self.assertEqual(headers["To"], "Reply <list@example.invalid>")

    def test_reply_subject_gets_a_prefix(self):
        headers = reply_headers(self.original, "sender@example.invalid")

        self.assertEqual(headers["Subject"], "Re: Topic")

    def test_in_reply_to_points_to_the_parent(self):
        headers = reply_headers(self.original, "sender@example.invalid")

        self.assertEqual(headers["In-Reply-To"], "<parent@example.invalid>")

    def test_references_appends_the_parent_to_the_existing_thread(self):
        headers = reply_headers(self.original, "sender@example.invalid")

        self.assertEqual(
            headers["References"], "<root@example.invalid> <parent@example.invalid>"
        )

    def test_reply_rejects_its_own_address_case_insensitively(self):
        with self.assertRaisesRegex(ValueError, "own address"):
            reply_headers(self.original, "LIST@example.invalid")


@unittest.skipUnless(shutil.which("gpg"), "GPG not installed")
class SignedMessageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.key_home = root / "gnupg"
        cls.key_home.mkdir(mode=0o700)

        subprocess.run(
            [
                "gpg",
                "--homedir",
                str(cls.key_home),
                "--batch",
                "--pinentry-mode",
                "loopback",
                "--passphrase",
                "",
                "--quick-generate-key",
                "Fixture <sender@example.invalid>",
                "ed25519",
                "sign",
                "1d",
            ],
            check=True,
            capture_output=True,
        )

        attachment = root / "sample.txt"
        attachment.write_text("fixture attachment")
        with patch.dict(os.environ, {"GNUPGHOME": str(cls.key_home)}):
            cls.raw = compose(
                HEADERS,
                "Signed fixture ☺",
                "plain",
                [attachment],
                "<sender@example.invalid>",
            )

    def signature_part(self):
        _, signature = parse_message(self.raw).iter_parts()
        return signature

    def test_signed_message_is_multipart_signed(self):
        message = parse_message(self.raw)

        self.assertEqual(message.get_content_type(), "multipart/signed")

    def test_signed_entity_contains_a_multipart_body(self):
        entity, _ = parse_message(self.raw).iter_parts()

        self.assertEqual(entity.get_content_type(), "multipart/mixed")

    def test_signature_part_is_named_signature_asc(self):
        self.assertEqual(self.signature_part().get_filename(), "signature.asc")

    def test_signature_part_describes_itself_as_openpgp(self):
        self.assertEqual(
            self.signature_part()["Content-Description"], "OpenPGP digital signature"
        )

    def test_gpg_verifies_the_exact_wire_entity(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        boundary = parse_message(self.raw).get_boundary().encode("ascii")
        delimiter = b"\r\n--" + boundary
        entity_bytes = self.raw.split(delimiter + b"\r\n", 1)[1].split(delimiter, 1)[0]

        entity = root / "entity.mime"
        entity.write_bytes(entity_bytes)
        signature = root / "signature.asc"
        signature.write_bytes(self.signature_part().get_payload(decode=True))

        result = subprocess.run(
            [
                "gpg",
                "--homedir",
                str(self.key_home),
                "--verify",
                str(signature),
                str(entity),
            ],
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_valid_signature_reports_the_signer(self):
        with patch.dict(os.environ, {"GNUPGHOME": str(self.key_home)}):
            status = signature_status(self.raw)

        self.assertEqual(status, "(✓ Signed by Fixture <sender@example.invalid>)")

    def test_tampered_body_reports_a_bad_signature(self):
        tampered = self.raw.replace(b"Signed fixture", b"Tampered data", 1)
        with patch.dict(os.environ, {"GNUPGHOME": str(self.key_home)}):
            status = signature_status(tampered)

        self.assertEqual(status, "(✗ Bad signature)")


if __name__ == "__main__":
    unittest.main()
