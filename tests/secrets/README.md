# tests/secrets/

This folder is the **single home for credentials, API keys, test-account data, and any other secrets** used by the test suite.

## Why this folder exists

Previously, credentials were scattered across the repo:
- `accounts.json` at the repo root (git-tracked)
- `frontend/tests/e2e_accounts/*.json` (git-tracked) with plaintext passwords
- `frontend/tests/test_session_refresh.spec.ts` (git-tracked) with plaintext passwords inlined in source

This folder is **doubly protected** from being committed:
1. The root `.gitignore` has `tests/secrets/` as an entry
2. This folder contains a `.gitignore` with a single `*` rule as a second layer of defence

If you ever see a file in this folder appear in `git status`, **stop** — it means a gitignore rule was bypassed. The nested `.gitignore` should be the last line of defence.

## Layout

| File | Purpose |
|---|---|
| `accounts.json` | Tier test accounts (free/basic/pro) with tokens, IDs, credits |
| `tests_accounts.json` | Duplicate of the original `tests/accounts.json` (kept for back-compat with helper scripts) |
| `e2e_accounts/` | One JSON per tier used by E2E test drivers |
| `e2e_accounts_frontend/` | The original `frontend/tests/e2e_accounts/` contents (basic/free/pro JSON with plaintext passwords) |
| `refresh_test_accounts.json` | Used by `frontend/tests/test_session_refresh.spec.ts` — array of `{email, password}` for refresh-token tests |

## How to add a new secret file

1. Drop the file in this folder.
2. The root `.gitignore` rule `tests/secrets/` will cover it automatically.
3. Confirm with `git check-ignore -v path/to/your/file` — it should print the rule that ignored it.

## How to use a secret in a test

Read it at runtime — never import it:

```ts
import * as fs from 'fs';
import * as path from 'path';

const FIXTURE = path.resolve(__dirname, '..', '..', 'tests', 'secrets', 'my_fixture.json');
const data = JSON.parse(fs.readFileSync(FIXTURE, 'utf-8'));
```

If the fixture is missing, fail fast with a clear error message that tells the next developer how to create it. See `test_session_refresh.spec.ts` for a worked example.

## How to seed this folder on a fresh checkout

This folder is intentionally empty in fresh checkouts. Each developer creates their own local copy of the secrets they need. For a new teammate, copy from a trusted source (1Password, a password manager, or another teammate's machine over an encrypted channel) — never from a chat log, screenshot, or git stash.
