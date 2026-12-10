#!/usr/bin/env bats

bats_require_minimum_version 1.5.0
load helpers

setup() {
  setup_agent
  setup_mock_himalaya
  export FIXTURE="$BATS_TEST_TMPDIR/envelopes.json"
  jq -n '[
    ["101", 10485760, "[Triangle Therapists] Office sublet", "alice@example.com"],
    ["102", 5242880, "Re: [Triangle Therapists] Another listing", "bob@example.com"],
    ["103", 1048576, "Fwd: Re: [Triangle Therapists] Forwarded listing", "carol@example.com"],
    ["104", 204800, "Session: Morning report", "agent@example.com"],
    ["105", 102400, "session: Evening report", "agent@example.com"]
  ] | map({id: .[0], size: .[1], subject: .[2], from: [{email: .[3]}]}) |
  {envelopes: ., total: length, nextPage: null, errors: []}' > "$FIXTURE"

  cat > "$HIMALAYA" <<'MOCK'
#!/usr/bin/env bash
case "$*" in
  *'envelope list'*) jq . -c "$FIXTURE" ;;
  *'GETQUOTAROOT INBOX'*)
    printf '%s\n' '{"event":"untagged","kind":"QUOTA","text":"\"\" (STORAGE 1024 4096)"}' \
      '{"completions":[{"tag":"EQ1","status":"OK"}]}' ;;
  *) exit 99 ;;
esac
MOCK
}

@test "sizes lists the largest messages and limits the number of rows" {
  run emails sizes -f INBOX --top 2
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"INBOX:"* && "$output" == *"#101"* && "$output" == *"10MB"* ]]
  [[ "$output" == *"#102"* && "$output" != *"#103"* ]]
}

@test "sizes all-folder default shows mailbox summaries and quota" {
  run emails sizes
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"INBOX:"* && "$output" == *"Sent:"* && "$output" == *"Trash:"* && "$output" == *"Archive:"* ]]
  [[ "$output" == *"Quota: 1MB / 4MB (25%)"* ]]
}

@test "sizes groups reply and forwarded subjects without changing display case" {
  run emails sizes -f INBOX --group-by subject-prefix --top 3
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"   3  [Triangle Therapists]"* && "$output" == *"   2  Session:"* ]]
  [[ "$output" != *"Re:"* && "$output" != *"Fwd:"* && "$output" != *"session:"* ]]
}

@test "sizes groups by sender" {
  run emails sizes -f INBOX --group-by sender --top 4
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"alice@example.com"* && "$output" == *"bob@example.com"* ]]
  [[ "$output" == *"   2  agent@example.com"* ]]
}

@test "sizes rejects partial pages instead of printing incorrect totals" {
  jq '.nextPage = "more"' "$FIXTURE" > "$FIXTURE.next"
  mv "$FIXTURE.next" "$FIXTURE"
  run emails sizes -f INBOX
  [[ "$status" -ne 0 ]]
  [[ "$output" == *"Incomplete size information"* ]]
}

@test "sizes rejects unsupported group fields" {
  run emails sizes -f INBOX --group-by domain
  [[ "$status" -ne 0 ]]
  [[ "$output" == *"invalid choice"* ]]
}

@test "quota reads the IMAP storage result without reimplementing login" {
  run emails quota
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"Storage: 1MB / 4MB (25%)"* ]]
}
