#!/usr/bin/env bash

printf '%s\n' "$*" >> "$MOCK_HIMALAYA_CALLS"
printf '%s\n' '{"envelopes":[{"id":"42"}],"errors":[{"code":"message-unreadable"}]}'
exit 3
