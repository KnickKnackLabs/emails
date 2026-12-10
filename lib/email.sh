# shellcheck shell=bash
# shellcheck disable=SC2317
# Sourceable helper for email tasks.
#
# Sets:
#   CONFIG_FILE        Himalaya config path
#   ACCOUNT            Resolved email account name
#   ACCOUNT_EMAIL      Resolved account email address
#   ACCOUNT_DOWNLOADS_DIR  Downloads dir for the resolved account
#
# Usage: source "$MISE_CONFIG_ROOT/lib/email.sh"

HIMALAYA_BIN="${HIMALAYA:-himalaya}"
EMAILS_LIB_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd -P)"

email_fail() {
  echo "$*" >&2
  return 1 2>/dev/null || exit 1
}

find_upward_email_config() {
  local dir="${EMAILS_CALLER_PWD:-$PWD}"
  while [[ -n "$dir" ]] && [[ "$dir" != "/" ]]; do
    if [[ -f "$dir/.emails/himalaya.toml" ]]; then
      printf '%s\n' "$dir/.emails/himalaya.toml"
      return 0
    fi
    dir="$(dirname "$dir")"
  done
  return 1
}

if [[ -n "${EMAILS_CONFIG:-}" ]]; then
  CONFIG_FILE="$EMAILS_CONFIG"
elif [[ -n "${HIMALAYA_CONFIG:-}" ]]; then
  CONFIG_FILE="$HIMALAYA_CONFIG"
elif CONFIG_FILE="$(find_upward_email_config)"; then
  :
else
  CONFIG_FILE="$HOME/.config/emails/himalaya.toml"
fi

CONFIG_DIR="$(dirname "$CONFIG_FILE")"

email_valid_account_name() {
  local account="$1"
  printf '%s\n' "$account" | grep -Eq '^[A-Za-z0-9_-]+$'
}

email_validate_toml_string() {
  local label="$1"
  local value="$2"
  case "$value" in
    *$'\n'*|*$'\r'*)
      echo "ERROR: $label must not contain control characters or newlines" >&2
      return 1
      ;;
  esac
  if printf '%s' "$value" | LC_ALL=C grep -q '[[:cntrl:]]'; then
    echo "ERROR: $label must not contain control characters or newlines" >&2
    return 1
  fi
}

email_validate_port() {
  local label="$1"
  local port="$2"
  if ! printf '%s\n' "$port" | grep -Eq '^[0-9]+$'; then
    echo "ERROR: $label must be numeric" >&2
    return 1
  fi
  local port_num=$((10#$port))
  if [[ "$port_num" -lt 1 ]] || [[ "$port_num" -gt 65535 ]]; then
    echo "ERROR: $label must be between 1 and 65535" >&2
    return 1
  fi
}

email_validate_gpg_local_user() {
  local value="$1"
  email_validate_toml_string "--gpg-local-user" "$value" || return 1
  if ! printf '%s\n' "$value" | grep -Eq '^[A-Za-z0-9_.@:+-]+$'; then
    echo "ERROR: --gpg-local-user may contain only letters, numbers, dot, underscore, @, colon, plus, or dash" >&2
    return 1
  fi
}

email_escape_toml_basic_string() {
  sed 's/\\/\\\\/g; s/"/\\"/g'
}

email_escape_header_quoted_string() {
  sed 's/\\/\\\\/g; s/"/\\"/g'
}

email_format_mailbox() {
  local email="$1"
  local display_name="$2"
  local escaped_display_name

  if [[ -z "$display_name" ]]; then
    printf '%s\n' "$email"
    return 0
  fi

  email_validate_toml_string "display-name" "$display_name" || return 1
  escaped_display_name="$(printf '%s' "$display_name" | email_escape_header_quoted_string)"
  printf '"%s" <%s>\n' "$escaped_display_name" "$email"
}

email_account_names() {
  [[ -f "$CONFIG_FILE" ]] || return 0
  awk '/^\[accounts\.[A-Za-z0-9_-]+\]$/ {
    name = $0
    sub(/^\[accounts\./, "", name)
    sub(/\]$/, "", name)
    print name
  }' "$CONFIG_FILE"
}

email_account_exists() {
  local account="$1"
  email_valid_account_name "$account" || return 1
  grep -qF "[accounts.$account]" "$CONFIG_FILE" 2>/dev/null
}

email_account_field() {
  local account="$1"
  local field="$2"
  awk -v section="[accounts.$account]" -v field="$field" '
    $0 ~ /^\[/ { in_section = ($0 == section); next }
    in_section && index($0, "=") {
      line = $0
      sub(/[[:space:]]+#.*/, "", line)
      key = line
      sub(/=.*/, "", key)
      gsub(/^[[:space:]]+|[[:space:]]+$/, "", key)
      if (key == field) {
        value = line
        sub(/^[^=]*=/, "", value)
        gsub(/^[[:space:]]+|[[:space:]]+$/, "", value)
        gsub(/^"/, "", value)
        gsub(/"$/, "", value)
        print value
        exit
      }
    }
  ' "$CONFIG_FILE"
}

email_default_accounts() {
  local account accounts
  accounts=$(email_account_names) || return
  while IFS= read -r account; do
    [[ -n "$account" ]] || continue
    if [[ "$(email_account_field "$account" default)" = "true" ]]; then
      printf '%s\n' "$account"
    fi
  done <<< "$accounts"
}

email_choose_account() {
  local requested="${1:-${EMAILS_ACCOUNT:-}}"
  local accounts defaults account_count default_count first_account

  if [[ ! -f "$CONFIG_FILE" ]]; then
    cat >&2 <<EOF
Email config not found.
Expected: $CONFIG_FILE

Create an account explicitly, for example:
  printf '%s' '<password>' | emails account setup personal --address you@example.com --imap-host imap.example.com --smtp-host smtp.example.com --password-stdin
EOF
    return 1
  fi

  accounts="$(email_account_names)" || return
  if [[ -z "$accounts" ]]; then
    cat >&2 <<EOF
No email accounts configured in $CONFIG_FILE.

Create one explicitly, for example:
  printf '%s' '<password>' | emails account setup personal --address you@example.com --imap-host imap.example.com --smtp-host smtp.example.com --password-stdin
EOF
    return 1
  fi

  if [[ -n "$requested" ]]; then
    if email_account_exists "$requested"; then
      printf '%s\n' "$requested"
      return 0
    fi
    cat >&2 <<EOF
Email account not configured: $requested
Configured accounts:
$(printf '%s\n' "$accounts" | sed 's/^/  - /')
EOF
    return 1
  fi

  account_count=$(printf '%s\n' "$accounts" | sed '/^$/d' | wc -l | tr -d ' ')
  if [[ "$account_count" -eq 1 ]]; then
    printf '%s\n' "$accounts" | sed -n '1p'
    return 0
  fi

  defaults="$(email_default_accounts)" || return
  default_count=$(printf '%s\n' "$defaults" | sed '/^$/d' | wc -l | tr -d ' ')
  if [[ "$default_count" -eq 1 ]]; then
    printf '%s\n' "$defaults" | sed -n '1p'
    return 0
  fi

  if [[ "$default_count" -gt 1 ]]; then
    cat >&2 <<EOF
Multiple email accounts are marked default in $CONFIG_FILE:
$(printf '%s\n' "$defaults" | sed 's/^/  - /')

Clear/fix the defaults with:
  emails account default <account>
EOF
    return 1
  fi

  first_account=$(printf '%s\n' "$accounts" | sed -n '1p')
  cat >&2 <<EOF
Multiple email accounts configured and no default is set:
$(printf '%s\n' "$accounts" | sed 's/^/  - /')

Choose one with the command's --account flag, for example:
  emails send --account <account> ...
or set a default:
  emails account default $first_account
EOF
  return 1
}

email_load_account() {
  ACCOUNT="$(email_choose_account "${1:-}")" || return 1

  ACCOUNT_EMAIL="$(email_account_field "$ACCOUNT" email)" || return 1
  if [[ -z "$ACCOUNT_EMAIL" ]]; then
    email_fail "Email account '$ACCOUNT' is missing an email field in $CONFIG_FILE"
    return 1
  fi

  ACCOUNT_DISPLAY_NAME="$(email_account_field "$ACCOUNT" display-name)" || return 1
  if ! ACCOUNT_FROM="$(email_format_mailbox "$ACCOUNT_EMAIL" "$ACCOUNT_DISPLAY_NAME")"; then
    email_fail "Email account '$ACCOUNT' has an invalid display-name in $CONFIG_FILE"
    return 1
  fi

  ACCOUNT_DOWNLOADS_DIR="$(email_account_field "$ACCOUNT" downloads-dir)" || return 1
  if [[ -z "$ACCOUNT_DOWNLOADS_DIR" ]]; then
    ACCOUNT_DOWNLOADS_DIR="$CONFIG_DIR/downloads/$ACCOUNT"
  fi
}

if [[ "${EMAILS_NO_ACCOUNT_RESOLUTION:-0}" = "1" ]]; then
  return 0 2>/dev/null || exit 0
fi

email_load_account "${usage_account:-}" || return 1 2>/dev/null || exit 1

email_run_himalaya() {
  local binary="$1" config="$2" account="$3"
  shift 3

  python3 -B "$EMAILS_LIB_DIR/himalaya_config.py" "$binary" "$config" "$account" -- "$@"
}

emails_himalaya() {
  email_run_himalaya "$HIMALAYA_BIN" "$CONFIG_FILE" "$ACCOUNT" "$@"
}

email_signing_mode() {
  local sign_requested="$1" unsigned_requested="$2"

  if [[ "$sign_requested" = true && "$unsigned_requested" = true ]]; then
    email_fail 'Error: use either --sign or --no-sign, not both'
    return 1
  fi

  if [[ "$sign_requested" = true ]]; then
    printf '%s\n' required
  elif [[ "$unsigned_requested" = true ]]; then
    printf '%s\n' disabled
  else
    printf '%s\n' auto
  fi
}

email_compose_draft() {
  local draft="$1" config="$2" account="$3" attachment_paths="$4"
  shift 4

  local attachment
  local -a attachment_args=()

  while IFS= read -r attachment; do
    [[ -n "$attachment" ]] || continue

    if [[ ! -f "$attachment" ]]; then
      email_fail "Error: Attachment not found: $attachment"
      return 1
    fi

    attachment_args+=("--attach=$attachment")
  done <<< "$attachment_paths"

  python3 -B "$EMAILS_LIB_DIR/compose_message.py" \
    --config "$config" --account "$account" \
    ${attachment_args[@]+"${attachment_args[@]}"} "$@" > "$draft"
}

email_submit_draft() {
  local binary="$1" config="$2" account="$3" draft="$4"
  local receipt

  if ! receipt=$(email_run_himalaya "$binary" "$config" "$account" --json message send "$draft"); then
    printf '%s\n' "$receipt" >&2
    email_fail 'Error: Send did not report full success. Check delivery before retrying.'
    return 1
  fi

  if ! jq -e '.sent == true and .errors == []' <<< "$receipt" > /dev/null; then
    printf '%s\n' "$receipt" >&2
    email_fail 'Error: Send did not confirm delivery. Check the receipt before retrying.'
    return 1
  fi
}

# Complete composition before starting SMTP. Never retry a partial send receipt.
email_send_message() (
  local binary="$1" config="$2" account="$3" attachment_paths="$4"
  shift 4

  local draft
  draft=$(mktemp "${TMPDIR:-/tmp}/emails-draft.XXXXXX") || return
  trap 'rm -f -- "$draft"' EXIT

  email_compose_draft "$draft" "$config" "$account" "$attachment_paths" "$@" || return
  email_submit_draft "$binary" "$config" "$account" "$draft"
)
