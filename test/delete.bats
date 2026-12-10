#!/usr/bin/env bats
# Tests for the emails delete task and its Himalaya invocation boundary.

bats_require_minimum_version 1.5.0
load helpers

setup() {
  setup_agent
  setup_mock_himalaya
  cat > "$MOCK_BIN/himalaya" <<'MOCK'
#!/usr/bin/env bash
printf '%s\n' "$*" >> "$MOCK_HIMALAYA_CALLS"
case "$*" in
  *'mailbox list'*)
    printf '%s\n' '{"mailboxes":[{"id":"INBOX","name":"INBOX","role":"inbox"},{"id":"Trash","name":"Trash","role":"trash"}]}' ;;
  *' repl')
    uids="${MOCK_UIDS-10 20 30 42}"
    while IFS= read -r line; do
      printf '%s\n' "$line" >> "$MOCK_HIMALAYA_CALLS"
      case "$line" in
        'imap select -- '*)
          printf '%s\n' '{"status":"OK","uidValidity":42}' ;;
        'imap move --no-select -- '*)
          uids=''
          printf '%s\n' '{"status":"OK"}' ;;
        "imap raw -- 'ED"*)
          tag="${line#*\'}"
          tag="${tag%% *}"
          case "$line" in
            *' CAPABILITY'"'")
              printf '%s\n' '{"event":"untagged","kind":"CAPABILITY","text":"IMAP4rev1 UIDPLUS MOVE"}' ;;
            *' UID SEARCH ALL'"'")
              printf '{"event":"untagged","kind":"SEARCH","text":"%s"}\n' "$uids"
              if [[ "${MOCK_SEARCH_ERROR:-0}" = 1 ]]; then
                printf '%s\n' '{"code":"read-error","error":"incomplete"}'
                continue
              fi ;;
            *' UID STORE '*) ;;
            *' UID EXPUNGE '*) uids='' ;;
            *) exit 1 ;;
          esac
          printf '{"completions":[{"tag":"%s","status":"OK"}]}\n' "$tag" ;;
        *) exit 1 ;;
      esac
    done ;;
  *) exit 1 ;;
esac
MOCK
}

@test "delete: fails without arguments" {
  run emails delete
  [[ "$status" -ne 0 ]]
  [[ "$output" == *"Usage"* ]]
}

@test "delete: rejects non-numeric IDs" {
  run emails delete abc
  [[ "$status" -ne 0 ]]
  [[ "$output" == *"IDs must be numeric UIDs"* ]]
}

@test "delete: ignores inherited usage vars when args are omitted" {
  usage_ids=42 usage_all=true run emails delete
  [[ "$status" -ne 0 ]]
  [[ "$output" == *"Usage"* ]]
  [[ ! -s "$MOCK_HIMALAYA_CALLS" ]]
}

@test "delete: moves message to Trash by default" {
  run emails delete 42
  [[ "$status" -eq 0 ]]
  assert_himalaya_called "imap move --no-select -- 42 Trash"
  [[ "$output" == *"Moved 1 message(s) to Trash"* ]]
}

@test "delete: permanent IMAP deletion gates on capability and uses only the selected UID" {
  run emails delete --permanent 42
  [[ "$status" -eq 0 ]]
  assert_himalaya_called "ED1 CAPABILITY"
  assert_himalaya_called 'UID STORE 42 +FLAGS'
  assert_himalaya_called 'UID EXPUNGE 42'
  ! grep -q 'imap expunge' "$MOCK_HIMALAYA_CALLS"
}

@test "delete: rejects non-permanent delete from Trash" {
  run emails delete -f Trash 42
  [[ "$status" -ne 0 ]]
  [[ "$output" == *"Cannot move Trash messages to Trash"* ]]
}

@test "delete: allows --permanent from Trash" {
  run emails delete --permanent -f Trash 42
  [[ "$status" -eq 0 ]]
  assert_himalaya_called 'imap select -- Trash'
  assert_himalaya_called 'UID EXPUNGE 42'
}

@test "delete: failed search cannot trigger deletion from partial output" {
  export MOCK_SEARCH_ERROR=1
  run emails delete --all --permanent
  [[ "$status" -ne 0 ]]
  [[ "$output" != *"empty"* ]]
  ! grep -Eq 'UID STORE|UID EXPUNGE|imap move' "$MOCK_HIMALAYA_CALLS"
}

@test "delete: successful empty listing is not an error" {
  export MOCK_UIDS=''
  run emails delete --all
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"INBOX is empty"* ]]
  ! grep -Eq 'UID STORE|UID EXPUNGE|imap move' "$MOCK_HIMALAYA_CALLS"
}

@test "delete: multiple IDs" {
  run emails delete 10 20 30
  [[ "$status" -eq 0 ]]
  assert_himalaya_called 'imap move --no-select -- 10,20,30 Trash'
  [[ "$output" == *"Moved 3 message(s) to Trash"* ]]
}
