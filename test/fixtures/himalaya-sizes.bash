#!/usr/bin/env bash

case "$*" in
  *'envelope list'*)
    jq -c . "$FIXTURE"
    ;;

  *'GETQUOTAROOT INBOX'*)
    jq -cn '{
      event: "untagged",
      kind: "QUOTA",
      text: "\"\" (STORAGE 1024 4096)"
    }, {
      completions: [{ tag: "EQ1", status: "OK" }]
    }'
    ;;

  *) exit 99 ;;
esac
