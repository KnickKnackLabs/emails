#!/usr/bin/env bash

printf '%s\n' "$*" >> "$MOCK_HIMALAYA_CALLS"

case "$*" in
  *'message read'*|*'message parse'*)
    printf 'From: sender@example.test\n\nSynthetic message\n'
    ;;

  *'attachment list'*)
    jq -cn '{
      attachments: [
        { id: "2", role: "attachment", mime: "text/plain" }
      ]
    }'
    exit 3
    ;;
esac
