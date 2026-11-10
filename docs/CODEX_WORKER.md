# Codex worker and Ollama rollback

## Status and scope

The application supports `LLM_PROVIDER=codex` for every former Ollama inference
path. Codex uses `gpt-6-luna` with reasoning disabled and the host's existing
ChatGPT sign-in. Groq speech-to-text/TTS and AssemblyAI are unchanged.

This is one operator-managed worker using the server owner's Codex login for
all LLM jobs. Customers do not supply ChatGPT accounts and never receive the
operator's credentials. It does not implement customer Sign in with ChatGPT or
customer subscription linking.

[Codex non-interactive execution](https://learn.chatgpt.com/docs/non-interactive-mode)
documents reuse of saved CLI authentication for automation. The separate
[Sign in with ChatGPT integration](https://developers.openai.com/siwc) has its own
availability requirements if customer plan linking is added later. Those
integration requirements were not established as an activation gate for this
private CLI runner. Subscription limits and account/service terms still apply.

The host service is installed, enabled and authenticated. Production application
routing is now `codex`: all seven application services were recreated on
2026-11-10 after the operator explicitly authorized proceeding despite the
storage fault below. Each service selects `gpt-6-luna`, uses `CodexPool`, and can
reach the ready host worker. No ChatGPT credentials are copied into containers.

## Covered jobs

| Entry point | Jobs | Codex route |
|---|---|---|
| `OllamaProcessor._generate` | Summaries, cleanup, transcript translation, CV sections and other prompt-based tasks | Worker generate |
| `OllamaProcessor._generate_with_model` | Studio cards/synthesis, live translation and translation judging, voice/chat replies | Worker generate; old model aliases map to the configured Luna model |
| `OllamaProcessor.chat_with_tools` | Voice/chat/widget and integration assistant tool rounds | Structured application tool proposals, then application-owned execution |
| `coach_service._call_ollama_sync` | Interview, sales, discovery coaching | Provider-aware pool factory |
| `hermes.agent._default_chat_fn` | Bug analysis and Sentry incident explanations | Worker chat |
| `coaching_tips_service._hermes_chat` | Coaching-source classification, distillation and merging | Worker generate |
| Dependency canary and coaching-model Sentry check | Model/provider availability | Worker status, without repeated paid/quota-consuming test generations |
| Widget admission and admin pool health | Capacity, active provider and diagnostics | Worker status; Ollama key health does not run when Codex is selected |

Legacy class/function names and database fields such as `ollama_tokens` remain
for compatibility. Their counters contain Codex token usage in Codex mode, not
an estimate of subscription charges. Historical Ollama pool statistics remain
available to the admin UI; `active_provider` and `codex_worker` identify the
actual transport. There is no automatic provider fallback.

## Architecture

The API and Celery processes connect to a private Unix socket in the existing
shared `uploads` directory. A host worker owns the Codex CLI and sign-in. No new
TCP port, Docker service definition, Redis queue, or credential mount is needed.
Socket permissions are `0600`. The host and existing containers use UID 1000.

Each request runs an ephemeral Codex session in a fresh temporary working
directory. Input and results are passed through stdin/private temporary files;
there is no per-document conversation reuse or raw document logging. Child
process environments exclude application secrets and API-key overrides. User
Codex configuration and plugins are disabled. Shell, image, app, code-mode and
multi-agent tools are disabled; web search is disabled. Unexpected model tool
execution is rejected.

Application tools are different: Luna returns an allowed tool name and JSON
arguments. The app's existing tool registry, server-resolved user context,
confirmation rules and handlers execute it. Their output is sent in the next
round. The CLI never receives credentials to operate Cal.com, email, or other
application integrations.

A bounded admission limit permits 16 pending requests. Live and batch requests
have separate single-concurrency lanes, so a batch job cannot occupy the live
slot. Classification uses the existing output budgets: <=1024 tokens is live.
Hermes and coaching-tip jobs explicitly use the batch lane even with short output
budgets, so background learning cannot occupy the live slot.
The two lanes share the same subscription allowance. A subscription-limit error
opens a shared five-minute cooldown rather than retrying every API key.
Authentication failures require sign-in and a worker restart. Health checks also
report the last inference failure without generating more text.

Defaults are 45 seconds per live generation and 240 seconds per batch generation,
plus the caller's bounded queue wait (up to 300 seconds). A timeout kills the
entire CLI process group. Worker shutdown also kills active CLI groups. An
exhausted queue returns a controlled failure. Codex inference bypasses the old
Ollama three-attempt/thread retry loops.

The coach's outer deadline is increased to allow CLI startup. CV parsing runs
in a thread pool so it cannot block an API event loop while waiting. These are
functional live-feature routes, not a claim of real-time performance: the
initial synthetic tests measured 4–18 seconds per CLI request. Tool rounds can
require several requests. Re-measure latency and plan capacity before rollout.

`num_predict` is included as an instruction and used for queue selection; the
CLI route does not provide an exact hard output-token cap. Transport message
size, concurrency and wall-clock limits are enforced. CLI usage includes its
agent instructions, which can materially exceed the document's token count.

## Install the host service

Use the existing host virtual environment and Codex CLI. Tested CLI version:
`0.167.0`. Revalidate the runner after separately upgrading Codex.

```bash
codex login status
# If needed, run codex login interactively as the service's Linux user.
mkdir -p ~/.config/systemd/user
cp ops/systemd/soundinked-codex-worker.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now soundinked-codex-worker
systemctl --user status soundinked-codex-worker
```

The supplied unit targets the current project at
`/mnt/external/Projects/Transcriber`; adjust paths on another machine. To keep
user services running after logout/reboot, configure lingering for the service
user with `sudo loginctl enable-linger "$USER"` when appropriate.

The service never mounts or exports the ChatGPT auth cache. Protect the Linux
account that owns it. If sign-in expires or is revoked, reauthenticate with
`codex login` and restart the worker. Do not paste auth files into tickets or Git.

A foreground alternative for a personal local trial:

```bash
CODEX_BIN="$HOME/.local/bin/codex" \
  venv/bin/python -m app.services.codex_worker
```

## Activate application routing

First confirm the host worker is ready. Then set these values in the untracked
application `.env`:

```dotenv
LLM_PROVIDER=codex
CODEX_MODEL=gpt-6-luna
CODEX_WORKER_SOCKET=./uploads/codex-worker.sock
CODEX_LIVE_TIMEOUT_SECONDS=45
CODEX_BATCH_TIMEOUT_SECONDS=240
```

All services that load `.env` must be recreated, not merely restarted. Preserve
an unpushed local commit: `scripts/deploy.sh` resets to `origin/main`.

```bash
docker compose up -d --no-deps --force-recreate \
  api worker-1 worker-2 worker-3 worker-4 hermes-worker celery-beat
```

The shared source code is bind-mounted. No application image rebuild is required
for this transport, which uses only Python's standard library on the host/client.
Recreate during an appropriate maintenance window, allowing ongoing Celery jobs
to finish. Verify all seven services are running and healthy; check worker status
from inside the API container, then test a CV, a summary and a tool round trip:

```bash
docker compose exec -T api python -c \
  'from app.services.codex_client import CodexClient; print(CodexClient().status())'
```

## Restore Ollama

The active Ollama implementation is retained behind the provider switch, and
its keys/model settings are unchanged. To route back:

```dotenv
LLM_PROVIDER=ollama
```

Recreate the same seven application services. Ollama requires working provider
entitlements; the original HTTP 402 problem does not disappear on rollback.
Stop the host worker if it is no longer needed:

```bash
systemctl --user stop soundinked-codex-worker
```

A separate pre-migration source backup is committed under
[`archive/ollama-2026-11-10`](../archive/ollama-2026-11-10/README.md). Its manifest
records the baseline commit and SHA-256 for each of 47 source/config/template files.
Extract it into a temporary directory for comparison; do not overwrite a live
checkout or replace current business prompts blindly. It contains no live `.env`,
keys, documents, transcripts, cookies, or runtime data.

## Validation

`tests/unit/test_codex_worker.py` exercises the real Unix-socket framing against
a fake runner, provider rollback, live/batch isolation, cooldowns, secret stripping,
structured tool proposals and provider-independent callers. Live synthetic
integration tests exercise the existing CV parser, summariser, a two-round
application tool exchange, Hermes chat and coaching-tip classification. No live
external application action or customer document is needed for these tests.

Reproduce the synthetic smoke with a running worker (consumes subscription usage):

```bash
venv/bin/python scripts/smoke_codex_worker.py
```

Measured integration results on 2026-11-10, including CLI startup:

| Existing application path | Result | Seconds |
|---|---|---:|
| CV parser | Passed | 6.33 |
| Summariser | Passed | 10.29 |
| Tool proposal | Passed | 7.15 |
| Tool result answer | Passed | 6.78 |
| Hermes | Passed | 5.66 |
| Coaching tips | Passed | 6.02 |

The tool test requests a synthetic time lookup, injects a synthetic result and
checks that the reply uses that result. It executes no actual calendar, booking,
email, messaging or other external action. The CV and meeting are synthetic.

Validation also covers the archived backup's SHA-256 hashes and membership,
killing a timed-out CLI process group, benign CLI startup diagnostics, CV event
loop responsiveness, and explicit background routing for short learning jobs.
The provided systemd user unit passes `systemd-analyze --user verify`.

Final backend validation: **1,777 unit tests passed**, including 25 worker-specific
checks. All six live synthetic integration checks passed. `git diff --check`,
Python compilation (with a temporary bytecode cache), and systemd unit validation
also passed. The host worker has since been installed and enabled under the
operator account. Production activation and its verification are recorded below.

## Host activation, storage fault and authorized rollout — 2026-11-10

The `soundinked-codex-worker` user service is enabled and active, with lingering
already enabled for its Linux user. Its socket is owned by the operator with
mode `0600`. The API container can reach that socket and use the central account.
A fresh process in the existing API container successfully exercised the existing
CV parser with a synthetic CV through Luna. This process explicitly selected
Codex for the smoke; it did not change the running API's provider setting.

The installed `/usr/bin/docker` could not be copied because of an input/output
error and faulted when executed. Kernel diagnostics report repeated **critical
medium read errors on `nvme0n1`**, the system drive. The Docker daemon and current
application containers continued to respond as healthy. Container recreation
was initially held. A later production check at 22:52 Dubai time confirmed
Studio summary/key-points and CV parsing were still reaching Ollama and failing
with HTTP 402. CV text extraction had succeeded; the API returned HTTP 503 when
inference failed. Merely installing the host worker had not changed routing.

The operator then explicitly authorized recreation despite the storage fault.
Before rollout, all five Celery workers reported zero active or reserved jobs.
Private copies of the old runtime environment and seven container configurations
were saved outside the checkout under a mode-0700 directory on `/mnt/external`.
The runtime `.env` now selects Codex and Luna with the documented socket and
deadlines. The admin password hash was verified against the previous container
values; its `.env` quoting was normalized without changing the effective hash.

The standalone Compose plugin was readable and worked, bypassing the faulty
Docker CLI executable. The actual recreation command was:

```bash
/usr/libexec/docker/cli-plugins/docker-compose up -d \
  --no-build --pull never --no-deps --force-recreate --wait --wait-timeout 180 \
  api worker-1 worker-2 worker-3 worker-4 hermes-worker celery-beat
```

All seven services passed their health checks. Fresh Python processes in each
container confirmed `LLM_PROVIDER=codex`, `CODEX_MODEL=gpt-6-luna`, `CodexPool`,
and a ready, authenticated host worker. The API health endpoint through nginx
also passed. No model-provider override was used for the post-rollout checks.
Redis and nginx were not recreated, and no images were rebuilt or pulled.

Post-rollout synthetic checks from inside the API container all passed using
the deployed provider setting. They called existing application methods without
writing customer records, charging application credits or executing external
tools; they do not replace an authenticated browser upload test.

| Application path | Seconds |
|---|---:|
| CV parser | 6.41 |
| Summariser | 9.13 |
| Application tool proposal | 5.48 |
| Reply using a synthetic tool result | 3.93 |
| Hermes | 4.05 |
| Coaching tips | 3.43 |
| AI Studio summary card | 6.93 |
| AI Studio key-points card | 4.79 |

The worker finished with 13 completed requests, zero failed requests and no
pending jobs, including five successful requests before production activation.

The NVMe read fault remains unresolved; successful recreation does not repair
the drive. All LLM jobs now use the operator account; no customer ChatGPT sign-in
is required. The preserved Ollama implementation remains available for explicit
rollback, subject to its own provider entitlements.
