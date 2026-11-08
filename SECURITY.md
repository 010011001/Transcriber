# Keeping public source free of credentials

Backend credentials belong in the ignored root `.env`, or in the deployment
platform's secret store. Admin usernames, passwords, password hashes, signing
secrets, provider keys, database credentials and connection tokens must never be
committed. `.gitignore` does not protect a file that is already tracked.

`frontend/.env.production` contains only the public API address, preserving the
existing production deployment target. The secret guard rejects additional
values in that file. Every `VITE_*` variable is visible in the browser bundle;
credentials must stay in the backend's private environment. Public API URLs and
localhost development URLs are addresses, not authentication credentials.

## Private test accounts

Copy `.env.test.example` to `.env.test` and fill it from a password manager.
Python manual tests and the test credential helpers load this ignored file.
Use the named inputs requested by each script; missing inputs fail clearly.
Existing browser suites also use their documented `F001_*`, `ADMIN_*`, or
`USER1_*` / `USER2_*` variables. Never use production admin accounts for tests.

Keep session fixtures in `tests/secrets/`. Test screenshots, reports, traces,
account dumps and other generated evidence remain local and ignored: they can
contain full tokens, transcripts or personal information even if their filenames
look harmless.

## Checks before publishing

Run `bash scripts/run_secret_scan.sh`. It checks tracked source with the Python
credential guard and a pinned official Gitleaks release verified with SHA-256. The
download helper targets Linux x86-64. CI runs the same checks on every PR and
before the existing deployment workflow can deploy a push to main.

For staged content, run `bash scripts/run_secret_scan.sh --staged`. This reads
the Git index and catches files forced past `.gitignore`. Optional local hook:

```sh
#!/bin/sh
exec bash scripts/run_secret_scan.sh --staged
```

Save that as `.git/hooks/pre-commit` and make it executable. Preserve any existing
hook by adding the check to it rather than overwriting it.

Run `bash scripts/run_secret_scan.sh --history` to scan all fetched history.
CI fetches complete history and runs this too, so merging an old branch cannot
silently restore leaked tokens. Existing exposed history must be cleaned before
that check can pass. A current-source pass alone does not clear earlier commits.

## When a secret has already been public

Reset affected account passwords and revoke sessions or API keys first. A new
commit or a visibility change cannot revoke copies someone already downloaded.
Review access and usage logs. Rotate provider or signing keys when exposure is
confirmed, using the provider's documented migration process.

Removing historical copies requires a coordinated history rewrite across all
affected public branches and tags. Old commits can also remain referenced by
pull requests, cached views, forks and other clones; GitHub Support may be needed
to remove retained references. See
[GitHub's sensitive-data removal guide](https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/removing-sensitive-data-from-a-repository).
