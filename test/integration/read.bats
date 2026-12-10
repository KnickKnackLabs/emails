#!/usr/bin/env bats

bats_require_minimum_version 1.5.0

setup() {
  load ../integration-helpers
  setup_maildir
}

@test "read: displays message content" {
  deposit_message --subject "Read me" --body "This is the body of the message to be read in the integration test."

  local id
  id=$(latest_envelope_id)
  [[ -n "$id" ]] || skip "could not get envelope ID"

  run emails read "$id"
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"Read me"* ]]
  [[ "$output" == *"body of the message"* ]]
}

@test "read: shows sender information" {
  deposit_message --from "alice@example.com" --subject "From Alice"

  local id
  id=$(latest_envelope_id)

  run emails read "$id"
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"alice@example.com"* ]]
}

@test "read: works with different folders" {
  deposit_message --folder Trash --subject "Trashed message" \
    --body "This message lives in the Trash folder and should be readable from there."

  local id
  id=$(latest_envelope_id Trash)

  run emails read "$id" -f Trash
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"Trashed message"* ]]
}

@test "read: nonexistent message returns empty output" {
  run emails read 99999
  [[ "$status" -ne 0 ]]
  [[ "$output" != *"Subject:"* ]]
}

@test "read: matching signer and sender shows checkmark" {
  setup_mock_gpg
  echo 'Test Agent <test-agent@ricon.family>' > "$GPG_MOCK_RESPONSE_FILE"

  deposit_message --signed --from "test-agent@ricon.family" --subject "Signed by sender"

  local id
  id=$(latest_envelope_id)
  [[ -n "$id" ]] || skip "could not get envelope ID"

  run emails read "$id"
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"✓ Signed by"* ]]
  [[ "$output" != *"sender mismatch"* ]]
}

@test "read: signer differs from sender shows mismatch warning" {
  setup_mock_gpg
  echo 'zeke <zeke@ricon.family>' > "$GPG_MOCK_RESPONSE_FILE"

  deposit_message --signed --from "quick@ricon.family" --subject "Signed by wrong identity"

  local id
  id=$(latest_envelope_id)
  [[ -n "$id" ]] || skip "could not get envelope ID"

  run emails read "$id"
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"⚠ Signed by"* ]]
  [[ "$output" == *"sender mismatch"* ]]
  [[ "$output" != *"✓ Signed by"* ]]
}

@test "read: signer without parseable email does not abort" {
  setup_mock_gpg
  echo 'Agent Without Email' > "$GPG_MOCK_RESPONSE_FILE"

  deposit_message --signed --from "quick@ricon.family" --subject "Signed without email"

  local id
  id=$(latest_envelope_id)
  [[ -n "$id" ]] || skip "could not get envelope ID"

  run emails read "$id"
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"⚠ Signed by Agent Without Email"* ]]
  [[ "$output" == *"sender mismatch"* ]]
}

@test "read: sender without parseable email does not abort" {
  setup_mock_gpg
  echo 'Zeke <zeke@ricon.family>' > "$GPG_MOCK_RESPONSE_FILE"

  deposit_message --signed --from "Zeke" --subject "Sender without email"

  local id
  id=$(latest_envelope_id)
  [[ -n "$id" ]] || skip "could not get envelope ID"

  run emails read "$id"
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"⚠ Signed by Zeke <zeke@ricon.family>"* ]]
  [[ "$output" == *"sender mismatch"* ]]
}

@test "read: signer and sender email comparison is case-insensitive" {
  setup_mock_gpg
  echo 'Quick <QUICK@RICON.FAMILY>' > "$GPG_MOCK_RESPONSE_FILE"

  deposit_message --signed --from "quick@ricon.family" --subject "Case-insensitive signer"

  local id
  id=$(latest_envelope_id)
  [[ -n "$id" ]] || skip "could not get envelope ID"

  run emails read "$id"
  [[ "$status" -eq 0 ]]
  [[ "$output" == *"✓ Signed by"* ]]
  [[ "$output" != *"sender mismatch"* ]]
}
