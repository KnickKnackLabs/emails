#!/usr/bin/env bash

if [[ -f "$GPG_MOCK_RESPONSE_FILE" && -s "$GPG_MOCK_RESPONSE_FILE" ]]; then
  printf '[GNUPG:] VALIDSIG test-fingerprint\n'
  printf '[GNUPG:] GOODSIG test-key %s\n' "$(< "$GPG_MOCK_RESPONSE_FILE")"
  exit 0
fi

echo "gpg: no valid OpenPGP data found" >&2
exit 2
