#!/usr/bin/env bash
# The REPL keeps one mailbox state across commands. An explicit empty list is valid.
uids="${MOCK_UIDS-10 20 30 42}"

list_mailboxes() {
  printf '%s\n' '{"mailboxes":[{"id":"INBOX","name":"INBOX","role":"inbox"},{"id":"Trash","name":"Trash","role":"trash"}]}'
}

raw_command() {
  # The REPL passes a quoted request such as 'ED1 UID SEARCH ALL'.
  local request="$1"
  local tag="${request%% *}"
  local command="${request#* }"

  case "$command" in
    CAPABILITY)
      printf '%s\n' '{"event":"untagged","kind":"CAPABILITY","text":"IMAP4rev1 UIDPLUS MOVE"}'
      ;;
    'UID SEARCH ALL')
      printf '{"event":"untagged","kind":"SEARCH","text":"%s"}\n' "$uids"

      # A partial result must not be followed by a successful completion.
      if [[ "${MOCK_SEARCH_ERROR:-0}" = 1 ]]; then
        printf '%s\n' '{"code":"read-error","error":"incomplete"}'
        return
      fi
      ;;
    'UID STORE '*) ;; # Marking messages doesn't remove them yet.
    'UID EXPUNGE '*) uids='' ;;
    *) exit 1 ;;
  esac

  printf '{"completions":[{"tag":"%s","status":"OK"}]}\n' "$tag"
}

repl() {
  local line request

  while IFS= read -r line; do
    printf '%s\n' "$line" >> "$MOCK_HIMALAYA_CALLS"

    case "$line" in
      'imap select -- '*)
        printf '%s\n' '{"status":"OK","uidValidity":42}'
        ;;
      'imap move --no-select -- '*)
        uids=''
        printf '%s\n' '{"status":"OK"}'
        ;;
      "imap raw -- 'ED"*"'")
        request="${line#*\'}"
        raw_command "${request%\'}"
        ;;
      *) exit 1 ;;
    esac
  done
}

main() {
  printf '%s\n' "$*" >> "$MOCK_HIMALAYA_CALLS"

  case "$*" in
    *'mailbox list'*) list_mailboxes ;;
    *' repl') repl ;;
    *) exit 1 ;;
  esac
}

main "$@"
