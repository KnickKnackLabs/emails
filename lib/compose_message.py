"""Compose a raw RFC 5322 message, optionally with a detached OpenPGP signature."""

import argparse
from email.message import EmailMessage
from email.parser import BytesParser
from email.policy import SMTP, default
from email.utils import formatdate, make_msgid
import mimetypes
from pathlib import Path
import re
import secrets
import shlex
import subprocess
import sys
import tomllib


SIGNER = re.compile(r"(?:<[A-Za-z0-9_.@:+-]+>|[A-Fa-f0-9]{40,64}!)")


def signing_key(config, account):
    with config.open("rb") as source:
        pgp = tomllib.load(source)["accounts"][account].get("pgp", {})
    command = pgp.get("sign-cmd", "")
    if not command:
        return None
    args = shlex.split(command)
    if (len(args) != 6 or args[:2] != ["gpg", "--local-user"]
            or args[3:] != ["--sign", "--quiet", "--armor"] or not SIGNER.fullmatch(args[2])):
        raise ValueError("Unsupported GPG signing command; configure the account with emails account gpg enable")
    return args[2]


def add_body(body, subtype, attachments):
    entity = EmailMessage(policy=SMTP)
    entity.set_content(body, subtype=subtype, cte="quoted-printable")
    for path in attachments:
        content_type, encoding = mimetypes.guess_type(path.name)
        if not content_type or encoding:
            content_type = "application/octet-stream"
        maintype, subtype = content_type.split("/", 1)
        entity.add_attachment(path.read_bytes(), filename=path.name, maintype=maintype, subtype=subtype)
    # The enclosing message supplies MIME-Version for the entity as a whole.
    del entity["MIME-Version"]
    return entity


def signed_entity(entity, key):
    signature = subprocess.run([
        "gpg", "--batch", "--armor", "--detach-sign", "--digest-algo", "SHA256", "--local-user", key,
    ], input=entity, stdout=subprocess.PIPE, check=True).stdout
    if not signature.startswith(b"-----BEGIN PGP SIGNATURE-----"):
        raise ValueError("GPG did not produce an armored detached signature")

    boundary = secrets.token_hex(24).encode("ascii")
    signature = signature.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return (
        b'Content-Type: multipart/signed; protocol="application/pgp-signature";\r\n'
        b' micalg=pgp-sha256; boundary="' + boundary + b'"\r\n\r\n'
        b'--' + boundary + b'\r\n' + entity + b'\r\n'
        b'--' + boundary + b'\r\n'
        b'Content-Type: application/pgp-signature; name="signature.asc"\r\n'
        b'Content-Disposition: attachment; filename="signature.asc"\r\n'
        b'Content-Description: OpenPGP digital signature\r\n'
        b'Content-Transfer-Encoding: 7bit\r\n\r\n'
        + signature + b'\r\n--' + boundary + b'--\r\n'
    )


def compose(headers, body, subtype, attachments, key=None):
    envelope = EmailMessage(policy=SMTP)
    for name, value in headers.items():
        if value:
            envelope[name] = value
    envelope["Date"] = formatdate(localtime=True)
    envelope["Message-ID"] = make_msgid(domain=envelope["From"].addresses[0].domain)
    envelope["MIME-Version"] = "1.0"

    entity = add_body(body, subtype, attachments).as_bytes()
    if key:
        entity = signed_entity(entity, key)
    return envelope.as_bytes().removesuffix(b"\r\n") + entity


def reply_headers(source, own_address):
    with source.open('rb') as original:
        message = BytesParser(policy=default).parse(original, headersonly=True)
    recipient = message['Reply-To'] if 'Reply-To' in message else message['From']
    if (not recipient or recipient.defects or not recipient.addresses
            or any(not address.domain or address.addr_spec.casefold() == own_address.casefold()
                   for address in recipient.addresses)):
        raise ValueError('Cannot determine recipient for reply (missing, invalid, or own address)')

    subject = str(message.get('Subject', ''))
    message_id = str(message.get('Message-ID', ''))
    references = str(message.get('References', message.get('In-Reply-To', '')))
    if message_id:
        references = ' '.join(value for value in (references, message_id) if value)
    return {
        'To': str(recipient),
        'Subject': subject if subject.casefold().startswith('re:') else f'Re: {subject}',
        'In-Reply-To': message_id,
        'References': references,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--account", required=True)
    parser.add_argument("--from", dest="sender", required=True)
    parser.add_argument("--to")
    parser.add_argument("--cc")
    parser.add_argument("--subject")
    parser.add_argument("--reply-to-message", type=Path)
    parser.add_argument("--own-address")
    parser.add_argument("--subtype", choices=("plain", "html"), default="plain")
    parser.add_argument("--attach", type=Path, action="append", default=[])
    parser.add_argument("--signing", choices=("auto", "disabled", "required"), default="auto")
    args = parser.parse_args()

    try:
        key = None if args.signing == "disabled" else signing_key(args.config, args.account)
        if not key and args.signing == "required":
            raise ValueError("Selected account has no GPG signing configured")
        if args.reply_to_message and args.own_address and args.to is None and args.subject is None:
            recipients = reply_headers(args.reply_to_message, args.own_address)
        elif not args.reply_to_message and args.to and args.subject is not None:
            recipients = {'To': args.to, 'Subject': args.subject}
        else:
            raise ValueError('Provide a recipient and subject or an original message and own address')
        headers = {'From': args.sender, **recipients, 'Cc': args.cc}
        message = compose(headers, sys.stdin.read(), args.subtype, args.attach, key)
    except (tomllib.TOMLDecodeError, KeyError):
        parser.exit(2, "Error: cannot read the selected emails account configuration\n")
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(2, f"Error: {error}\n")
    sys.stdout.buffer.write(message)


if __name__ == "__main__":
    main()
