"""Read storage and MIME reports through the selected Himalaya account."""

import argparse
from base64 import b64decode
from collections import defaultdict
from email import policy
from email.parser import BytesParser
import json
from pathlib import Path
import re
import subprocess
import sys
import tomllib

from himalaya_config import ConfigError, project_account, run_himalaya


class ReportError(ValueError):
    pass


class MailboxReport:
    def __init__(self, binary, config, name):
        self.binary = binary
        self.name = name
        with config.open('rb') as file:
            self.account = project_account(tomllib.load(file), name)

    def request(self, *args):
        result = run_himalaya(self.binary, self.name, self.account, ['--json', *args],
                              stdout=subprocess.PIPE)
        if result.returncode:
            raise ReportError(f'Himalaya could not complete {" ".join(args[:2])}')
        return [json.loads(line) for line in result.stdout.splitlines()]

    def quota(self):
        if 'imap' not in self.account:
            raise ReportError('Storage quota requires an IMAP account')
        response = self.request('imap', 'raw', '--', 'EQ1 GETQUOTAROOT INBOX')
        storage = set()
        for event in response:
            if event.get('event') == 'untagged' and event.get('kind', '').upper() == 'QUOTA':
                storage.update(re.findall(r'\bSTORAGE\s+(\d+)\s+(\d+)\b', event.get('text', ''), re.I))
        if len(storage) != 1:
            raise ReportError('Expected one unambiguous IMAP storage quota')
        used, limit = map(int, storage.pop())
        if limit == 0:
            raise ReportError('IMAP did not report a nonzero storage limit')
        return used, limit

    def envelopes(self, folder):
        result, = self.request('envelope', 'list', '-m', folder, '--page-size', '0')
        rows = result['envelopes']
        if (result['errors'] or result['nextPage'] is not None or
                result['total'] != len(rows) or any(type(row['size']) is not int for row in rows)):
            raise ReportError(f'Incomplete size information in {folder!r}')
        return rows

    def inspect(self, folder, message_id):
        result, = self.request('message', 'read', '-m', folder, '--raw', '--', message_id)
        raw = b64decode(result['data'], validate=True)
        if len(raw) != result['size']:
            raise ReportError('Himalaya returned an invalid message size')
        return raw


def display_size(size):
    kb = size // 1024
    return f'{kb // 1024}MB' if kb >= 1024 else f'{kb}KB'


def label(text):
    return ' '.join(''.join(char if char.isprintable() else ' ' for char in str(text or '')).split())


def group_label(row, group_by):
    if group_by == 'sender':
        return ', '.join(label(sender.get('email') or sender.get('name')).lower()
                         for sender in row.get('from') or []) or '(unknown sender)'
    subject = re.sub(r'^(?:\s*(?:re|fw|fwd)\s*:\s*)+', '', label(row.get('subject')), flags=re.I)
    prefix = re.match(r'\[[^\]]+\]|[^:]{1,60}:', subject)
    return prefix[0] if prefix else ' '.join(subject.split()[:6]) or '(no subject)'


def show_sizes(report, folder, group_by, top):
    rows = report.envelopes(folder)
    print(f'{label(folder) + ":":10} {display_size(sum(row["size"] for row in rows)):>6}  ({len(rows)} messages)')
    if not group_by:
        for row in sorted(rows, key=lambda item: -item['size'])[:top]:
            print(f'           └ #{label(row["id"]):4} {display_size(row["size"])}')
        return
    groups = defaultdict(list)
    for row in rows:
        name = group_label(row, group_by)
        groups[name.casefold()].append((name, row['size']))
    results = [(group[0][0], sum(size for _, size in group), len(group)) for group in groups.values()]
    for name, size, count in sorted(results, key=lambda item: (-item[1], item[0]))[:top]:
        print(f'           └ {display_size(size):6} {count:4}  {name}')


def show_quota(report, prefix):
    used, limit = report.quota()
    percent = used * 100 // limit
    print(f'{prefix}: {used // 1024}MB / {limit // 1024}MB ({percent}%)')
    if percent >= 100:
        print('⚠️  Quota exceeded! Run: emails purge')
    elif percent >= 90:
        print('⚠️  Warning: Quota nearly full. Run: emails purge')


def show_message(report, folder, message_id):
    raw = report.inspect(folder, message_id)
    message = BytesParser(policy=policy.default).parsebytes(raw)
    print(f'ID:      {label(message_id)} ({label(folder)})')
    for header in ('Subject', 'From', 'To', 'Date'):
        print(f'{header + ":":8} {label(message.get(header))}')
    print(f'Size:    {len(raw)} bytes ({display_size(len(raw))})\n\nMIME Structure:')
    for part in message.walk():
        print(f'  - {label(part.get_content_type())}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('binary')
    parser.add_argument('config', type=Path)
    parser.add_argument('account')
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('quota')
    sizes = commands.add_parser('sizes')
    sizes.add_argument('--folder', default='')
    sizes.add_argument('--top', type=int, required=True)
    sizes.add_argument('--group-by', choices=('', 'sender', 'subject-prefix'), required=True)
    inspect = commands.add_parser('inspect')
    inspect.add_argument('--folder', required=True)
    inspect.add_argument('id')
    args = parser.parse_args()
    try:
        report = MailboxReport(args.binary, args.config, args.account)
        if args.command == 'quota':
            show_quota(report, 'Storage')
        elif args.command == 'inspect':
            show_message(report, args.folder, args.id)
        else:
            if args.top < 0:
                raise ReportError('--top must not be negative')
            for folder in (args.folder,) if args.folder else ('INBOX', 'Sent', 'Trash', 'Archive'):
                show_sizes(report, folder, args.group_by, args.top)
            if not args.folder and 'imap' in report.account:
                try:
                    show_quota(report, 'Quota')
                except ReportError as error:
                    print(f'Quota unavailable: {error}', file=sys.stderr)
    except (ReportError, ConfigError) as error:
        parser.exit(1, f'Error: {error}\n')
    except (OSError, KeyError, AttributeError, TypeError, ValueError):
        parser.exit(1, 'Error: invalid configuration or incomplete response from Himalaya\n')


if __name__ == '__main__':
    main()
