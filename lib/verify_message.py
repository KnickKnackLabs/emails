"""Describe the detached OpenPGP signature on one raw message."""

from email.parser import BytesParser
from email.policy import default
from email.utils import parseaddr
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unicodedata import category


def status_records(output):
    for line in output.splitlines():
        prefix = '[GNUPG:] '
        if line.startswith(prefix):
            name, _, fields = line[len(prefix):].partition(' ')
            yield name, fields


def signature_status(raw):
    raw = re.sub(rb'\r?\n', b'\r\n', raw)
    message = BytesParser(policy=default).parsebytes(raw)
    if (message.get_content_type() != 'multipart/signed'
            or message.get_param('protocol') != 'application/pgp-signature'):
        return '(⚠ Unsigned)'

    boundary = message.get_boundary()
    parts = list(message.iter_parts())
    if not boundary or len(parts) != 2 or parts[1].get_content_type() != 'application/pgp-signature':
        return '(⚠ Could not verify signature)'

    _, _, body = raw.partition(b'\r\n\r\n')
    marker = re.escape(b'--' + boundary.encode('ascii'))
    delimiters = list(re.finditer(rb'(?:\A|\r\n)' + marker + rb'(?:--)?[ \t]*\r\n', body))
    if len(delimiters) != 3:
        return '(⚠ Could not verify signature)'
    entity = body[delimiters[0].end():delimiters[1].start()]

    with tempfile.TemporaryDirectory(prefix='emails-verify-') as scratch:
        signature = Path(scratch) / 'signature.asc'
        signature.write_bytes(parts[1].get_payload(decode=True))
        verification = subprocess.run([
            'gpg', '--no-options', '--batch', '--no-auto-key-retrieve', '--status-fd', '1',
            '--verify', str(signature), '-',
        ], input=entity, capture_output=True, check=False)

    records = dict(status_records(verification.stdout.decode('utf-8', errors='replace')))
    if verification.returncode == 0 and 'VALIDSIG' in records and 'GOODSIG' in records:
        _, _, signer = records['GOODSIG'].partition(' ')
        signer = ''.join(char for char in signer if not category(char).startswith('C'))
        signer_email = parseaddr(signer)[1].casefold()
        sender_email = parseaddr(str(message.get('From', '')))[1].casefold()
        if not signer_email or signer_email != sender_email:
            return f'(⚠ Signed by {signer} — sender mismatch)'
        return f'(✓ Signed by {signer})'
    if 'BADSIG' in records:
        return '(✗ Bad signature)'
    if 'NO_PUBKEY' in records:
        key = records['NO_PUBKEY'].split(maxsplit=1)[0]
        return f'(⚠ Signed, unknown key {key})'
    return '(⚠ Could not verify signature)'


if __name__ == '__main__':
    try:
        print(signature_status(Path(sys.argv[1]).read_bytes()))
    except (OSError, ValueError, TypeError):
        print('(⚠ Could not verify signature)')
