#!/usr/bin/env bash

log_call() {
  echo "$@" >> "$MOCK_HIMALAYA_CALLS"

  # Length prefixes preserve argument boundaries for exact argv assertions.
  local arg
  {
    printf 'argc=%s' "$#"
    for arg in "$@"; do
      printf '\t%s:%s' "${#arg}" "$arg"
    done
    printf '\n'
  } >> "$MOCK_HIMALAYA_ARGV_CALLS"
}

main() {
  log_call "$@"

  # Skip the global flags before matching the subcommand.
  if [[ "${1:-}" = -c ]]; then shift 2; fi
  if [[ "${1:-}" = -a ]]; then shift 2; fi
  if [[ "${1:-}" = --json ]]; then shift; fi

  if [[ "${1:-} ${2:-}" = 'message send' ]]; then
    cat -- "$3" >> "$MOCK_HIMALAYA_STDIN" || exit
    printf '%s\n' '{"sent":true,"saved":false,"errors":[]}'
  elif [[ -f "${MOCK_HIMALAYA_RESPONSE:-}" ]]; then
    cat "$MOCK_HIMALAYA_RESPONSE"
  fi
}

main "$@"
