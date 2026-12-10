# Integration test helpers for emails
#
# Uses Himalaya v3 Maildir and a loopback-only SMTP sink. No external mail service.
#
# Provides:
#   - setup_maildir()     — creates Maildir folders, config, and a local SMTP sink
#   - deposit_message()   — drops a raw message into a maildir folder
#   - emails()            — runs emails tasks via mise with test config
#   - MAILDIR_ROOT        — path to the test maildir

if [[ -z "${REPO_DIR:-}" ]]; then
  REPO_DIR="$(cd "$BATS_TEST_DIRNAME/../.." && pwd)"
  export REPO_DIR
fi

emails() {
  cd "$REPO_DIR" && mise run -q "$@"
}
export -f emails

# Create a maildir test environment matching our mxroute folder structure.
# Sets: MAILDIR_ROOT, HIMALAYA_CONFIG, AGENT, GIT_AUTHOR_EMAIL
setup_maildir() {
  unset EMAILS_CONFIG
  unset EMAILS_ACCOUNT
  unset EMAILS_CALLER_PWD
  unset EMAILS_NO_ACCOUNT_RESOLUTION

  export MAILDIR_ROOT="$BATS_TEST_TMPDIR/maildir"
  export AGENT="test-agent"
  export GIT_AUTHOR_EMAIL="test-agent@ricon.family"

  # Create maildir folder structure (INBOX, Sent, Trash, Archive)
  for folder in INBOX Sent Trash Archive Drafts; do
    mkdir -p "$MAILDIR_ROOT/$folder"/{cur,new,tmp}
  done

  local port_file="$BATS_TEST_TMPDIR/smtp-port" attempt
  python3 -B "$REPO_DIR/test/smtp_sink.py" "$MAILDIR_ROOT/INBOX" "$port_file" 3>&- &
  SMTP_SINK_PID=$!
  for attempt in {1..50}; do
    [[ ! -s "$port_file" ]] || break
    kill -0 "$SMTP_SINK_PID" || return 1
    sleep 0.02
  done
  [[ -s "$port_file" ]] || return 1

  # No legacy fields here: probes can also call stock Himalaya directly.
  export HIMALAYA_CONFIG="$BATS_TEST_TMPDIR/himalaya-config.toml"
  cat > "$HIMALAYA_CONFIG" << EOF
[accounts.test-agent]
default = true
email = "test-agent@ricon.family"
display-name = "Test Agent"
downloads-dir = "$BATS_TEST_TMPDIR/downloads"

maildir.root = "$MAILDIR_ROOT"
mailbox.alias.inbox = "INBOX"
mailbox.alias.sent = "Sent"
mailbox.alias.trash = "Trash"
smtp.server = "smtp://127.0.0.1:$(< "$port_file")"
message.send.save-copy = true
EOF

  # Keep attachment downloads inside this test's fixture root.
  mkdir -p "$BATS_TEST_TMPDIR/downloads"
}

teardown() {
  if [[ -n "${SMTP_SINK_PID:-}" ]]; then
    kill "$SMTP_SINK_PID"
    wait "$SMTP_SINK_PID" || [[ "$?" -eq 143 ]]
  fi
}

# Deposit a raw email into a maildir folder.
# Usage: deposit_message [--folder FOLDER] [--from FROM] [--subject SUBJECT] [--body BODY]
# Defaults: folder=INBOX, from=sender@example.com, subject=Test, body=...
deposit_message() {
  local folder="INBOX"
  local from="sender@example.com"
  local to="test-agent@ricon.family"
  local subject="Test message"
  local body="This is a test message with sufficient body content for testing purposes."
  local message_id=""
  local date=""
  local signed=false

  while [[ $# -gt 0 ]]; do
    case "$1" in
      --folder)  folder="$2"; shift 2 ;;
      --from)    from="$2"; shift 2 ;;
      --to)      to="$2"; shift 2 ;;
      --subject) subject="$2"; shift 2 ;;
      --body)    body="$2"; shift 2 ;;
      --message-id) message_id="$2"; shift 2 ;;
      --date)    date="$2"; shift 2 ;;
      --signed)  signed=true; shift ;;
      *) echo "Unknown arg: $1" >&2; return 1 ;;
    esac
  done

  [[ -z "$message_id" ]] && message_id="<$(date +%s).$RANDOM@test>"
  [[ -z "$date" ]] && date="$(date -R 2>/dev/null || date '+%a, %d %b %Y %H:%M:%S %z')"

  local filename
  filename="$(date +%s).${RANDOM}.$$:2,"

  cat > "$MAILDIR_ROOT/$folder/new/$filename" << EOF
From: $from
To: $to
Subject: $subject
Date: $date
Message-ID: $message_id
MIME-Version: 1.0
EOF
  if $signed; then
    cat >> "$MAILDIR_ROOT/$folder/new/$filename" << EOF
Content-Type: multipart/signed; protocol="application/pgp-signature"; boundary="fixture"

--fixture
Content-Type: text/plain; charset=utf-8

$body
--fixture
Content-Type: application/pgp-signature

mocked detached signature
--fixture--
EOF
  else
    printf 'Content-Type: text/plain; charset=utf-8\n\n%s\n' "$body" >> "$MAILDIR_ROOT/$folder/new/$filename"
  fi

  # Return the filename for reference
  echo "$filename"
}

# Count messages in a maildir folder (cur + new)
maildir_count() {
  local folder="${1:-INBOX}"
  local count=0
  count=$(find "$MAILDIR_ROOT/$folder/cur" "$MAILDIR_ROOT/$folder/new" -type f 2>/dev/null | wc -l | tr -d ' ')
  echo "$count"
}

# Create a mock gpg binary that returns canned output.
# Write the GnuPG status-fd output to $GPG_MOCK_RESPONSE_FILE before calling emails read.
# If $GPG_MOCK_RESPONSE_FILE is absent or empty, the mock exits 2 (no OpenPGP data).
setup_mock_gpg() {
  local mock_bin="$BATS_TEST_TMPDIR/mock-bin"
  mkdir -p "$mock_bin"
  export GPG_MOCK_RESPONSE_FILE="$BATS_TEST_TMPDIR/gpg-mock-response"
  cat > "$mock_bin/gpg" << 'MOCK'
#!/usr/bin/env bash
if [[ -f "$GPG_MOCK_RESPONSE_FILE" ]] && [[ -s "$GPG_MOCK_RESPONSE_FILE" ]]; then
  printf '[GNUPG:] VALIDSIG test-fingerprint\n'
  printf '[GNUPG:] GOODSIG test-key %s\n' "$(< "$GPG_MOCK_RESPONSE_FILE")"
  exit 0
fi
echo "gpg: no valid OpenPGP data found" >&2
exit 2
MOCK
  chmod +x "$mock_bin/gpg"
  export PATH="$mock_bin:$PATH"
}

# Get the envelope ID of the most recent message via himalaya
latest_envelope_id() {
  local folder="${1:-INBOX}"
  himalaya -c "$HIMALAYA_CONFIG" -a "$AGENT" --json envelope list -m "$folder" --page-size 1 \
    | jq -er '.envelopes[0].id'
}
