#!/usr/bin/env bash

# Only the first parse fails; let any subsequent cleanup use the real xargs.
if [[ ! -e "$BATS_TEST_TMPDIR/parser-failed" ]]; then
  : > "$BATS_TEST_TMPDIR/parser-failed"
  printf '%s\n' "${PARTIAL_ARGUMENT-42}"
  exit 41
fi

exec "$REAL_XARGS" "$@"
