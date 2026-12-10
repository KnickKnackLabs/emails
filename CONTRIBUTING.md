# Contributing

`emails` is a KnickKnackLabs mail tool built around explicit account personas.
Keep that boundary intact: the tool knows email config and account policy, not agent identity.

## Structure

```text
emails/
├── mise.toml              # tools, settings, and codebase lint config
├── README.tsx             # source for generated README.md
├── README.md              # generated; keep in sync with README.tsx
├── CONTRIBUTING.md        # repo orientation surface
├── lib/email.sh           # shared Bash account/config resolution helpers
├── .mise/tasks/           # public command surface
├── src/                   # TSX email composition components
├── examples/              # compose examples
├── assets/                # README/logo assets
└── test/                  # BATS unit + maildir integration tests
```

## Local setup

```bash
mise trust
mise install
mise run dev:test
mise run dev:doctor
```

`dev:test` runs the BATS unit, Maildir/SMTP integration, Python, and Bun component suites. Run them individually with `dev:test:bats`, `dev:test:integration`, `dev:test:python`, and `dev:test:components`.

`dev:doctor` reports README freshness, configured codebase lints, himalaya availability,
and whether the optional local `codebase pre-commit` hook is installed.
Install it in your clone when you want convention lints to run before every commit:

```bash
codebase pre-commit
```

The hook lives under `.git/hooks/`, so it is intentionally not tracked by the repo.

## Design boundary

Do not add agent-specific behavior to `emails`.

Good inputs:

- `EMAILS_CONFIG` / `HIMALAYA_CONFIG`;
- upward `.emails/himalaya.toml`;
- `EMAILS_ACCOUNT` or `--account`;
- per-account GPG policy in config;
- password provided explicitly through stdin during setup.

Avoid:

- `AGENT`, `AGENT_HOME`, `CHAT_IDENTITY`, or Git identity;
- organization-specific domains or secret names;
- silent password lookup;
- guessing when multiple accounts have no default.

## Python tasks

`delete` and `purge` are thin Python mise tasks. They run with pinned uv and use the shared `pyproject.toml` and `uv.lock`; do not add per-script dependency metadata. Keep argument parsing, prompts, and command output in the task files. `lib/delete_messages.py` provides mailbox operations, and `lib/account_context.py` shares the existing account policy in `lib/email.sh`. Unmigrated `python3` callers still use the mise Python pin.

## README workflow

Edit `README.tsx`, then regenerate and check the output:

```bash
mise run dev:readme:build
mise run dev:readme:check
```

The animated logo source lives at `assets/emails-logo-frames.txt`.
The rendered GIF lives at `assets/emails-logo.gif`.
If frames change, regenerate the GIF before committing the README.

## Testing and validation before merge

```bash
mise run dev:readme:check
mise run dev:test
git diff --check
mise run dev:lint
```

CI runs the same core checks on Ubuntu and macOS.
