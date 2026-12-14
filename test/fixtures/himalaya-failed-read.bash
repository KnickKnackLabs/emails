#!/usr/bin/env bash

printf '%s\n' "$*" >> "$MOCK_HIMALAYA_CALLS"
if [[ "$*" == *'message read'* ]]; then
  exit 1
fi
