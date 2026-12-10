#!/usr/bin/env bats
# Tests for emails export task

bats_require_minimum_version 1.5.0
load helpers

setup() {
  setup_agent
  setup_mock_himalaya
}

@test "export: writes requested message under strict shell" {
  set_mock_response "raw exported message"

  run emails export 42 -d "$BATS_TEST_TMPDIR/exported"

  [[ "$status" -eq 0 ]]
  [[ "$output" == *"Exported 1 message(s)"* ]]
  [[ "$(cat "$BATS_TEST_TMPDIR/exported/42.eml")" = "raw exported message" ]]
  assert_himalaya_called "message read -m INBOX --raw -- 42"
}

@test "export: failed listing cannot export partial results or claim an empty folder" {
  cat > "$MOCK_BIN/himalaya" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$MOCK_HIMALAYA_CALLS"
printf '%s\n' '{"envelopes":[{"id":"42"}],"errors":[{"code":"message-unreadable"}]}'
exit 3
MOCK

  run emails export --all -d "$BATS_TEST_TMPDIR/exported"

  [[ "$status" -ne 0 ]]
  [[ "$output" != *"No messages"* ]]
  ! grep -q 'message read' "$MOCK_HIMALAYA_CALLS"
  [[ ! -e "$BATS_TEST_TMPDIR/exported/42.eml" ]]
}

@test "export: successful empty listing is not an error" {
  set_mock_response '{"envelopes":[],"total":0,"nextPage":null,"errors":[]}'
  run emails export --all -d "$BATS_TEST_TMPDIR/exported"

  [[ "$status" -eq 0 ]]
  [[ "$output" == *"No messages to export"* ]]
}

@test "export: counts failed reads under strict shell" {
  cat > "$MOCK_BIN/himalaya" <<'MOCK'
#!/usr/bin/env bash
echo "$@" >> "$MOCK_HIMALAYA_CALLS"
case "$*" in
  *'message read'*) exit 1 ;;
esac
MOCK
  chmod +x "$MOCK_BIN/himalaya"

  run emails export 42 -d "$BATS_TEST_TMPDIR/exported"

  [[ "$status" -ne 0 ]]
  [[ "$output" == *"Failed: 42"* ]]
  [[ "$output" == *"Exported 0 message(s)"* ]]
  [[ "$output" == *"Failed to export 1 message(s)"* ]]
  [[ ! -e "$BATS_TEST_TMPDIR/exported/42.eml" ]]
}
