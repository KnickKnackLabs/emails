#!/usr/bin/env bats
# Tests for emails wait task — specifically the variadic-query arg handling.
#
# Himalaya v3 takes its search expression as a single positional argument.
# The public task joins query arguments without evaluating shell syntax.

bats_require_minimum_version 1.5.0
load helpers

setup() {
  setup_agent
  setup_mock_himalaya
  set_mock_response '{"envelopes":[],"total":0,"nextPage":null,"errors":[]}'
}

# wait's contract: --timeout 0 means "poll forever", --timeout 1 + --interval 1
# yields one snapshot+poll cycle then exit (~1s wall time). Pass these through
# the real CLI; explicit #USAGE defaults intentionally ignore inherited usage_*.

@test "wait: quoted multi-word --query is passed as a single himalaya arg" {
  run emails wait --timeout 1 --interval 1 "from groups.io"
  [[ "$status" -eq 0 ]]
  # The argv log records argument boundaries as length-prefixed fields. The
  # query must be one 14-byte arg, not two args (`from` + `groups.io`).
  run cat "$MOCK_HIMALAYA_ARGV_CALLS"
  [[ "$output" == *$'\t14:from groups.io'* ]]
  [[ "$output" != *$'\t4:from\t9:groups.io'* ]]
}

@test "wait: multiple query args preserve quotes and metacharacters literally" {
  run emails wait --timeout 1 --interval 1 "from groups.io" 'subject "hello";rm'
  [[ "$status" -eq 0 ]]
  run cat "$MOCK_HIMALAYA_ARGV_CALLS"
  [[ "$output" == *$'\t33:from groups.io subject "hello";rm'* ]]
}

@test "wait: empty --query omits query args from himalaya call" {
  run emails wait --timeout 1 --interval 1
  [[ "$status" -eq 0 ]]
  run cat "$MOCK_HIMALAYA_ARGV_CALLS"
  [[ "$output" == *$'\t2:-c\t'* ]]
  [[ "$output" != *$'\t0:'* ]]
  assert_himalaya_called 'envelope list'
  ! grep -q 'envelope search' "$MOCK_HIMALAYA_CALLS"
}
