#!/usr/bin/env bash

printf '%s\n' "$*" >> "$MOCK_HIMALAYA_CALLS"
jq -cn '{
  envelopes: [{ id: "42" }],
  errors: [{ code: "message-unreadable" }]
}'
exit 3
