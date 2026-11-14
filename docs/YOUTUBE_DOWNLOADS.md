# YouTube ingestion — November 2026

Public YouTube downloads use yt-dlp **2026.10.26**, Deno, remote EJS challenge
support, anonymous requests, and `youtube:player_client=default,-web_embedded`.
This replaces the August `web_embedded,web_safari` workaround.

## What broke

On 2026-11-10, video `Mc5forNfXDQ` had no usable manual English captions. All
four audio-download attempts returned HTTP 403. The worker used yt-dlp
2026.07.04 and forced the embedded client. Separately, the API still held the
retired `http://172.17.0.1:8890` proxy in its container environment, so video-ID
extraction failed before the task was queued.

Small `--test` downloads succeeded even when full downloads failed, including
with the newer version. Updating yt-dlp alone therefore did not resolve this
incident. Excluding the embedded client and downloading anonymously exposed a
working audio-only HLS stream. Fragment retries handled transient read failures.

Upstream references:

- [November embedded-client 403 rollout](https://github.com/yt-dlp/yt-dlp/issues/17989)
- [YouTube extractor guidance](https://github.com/yt-dlp/yt-dlp/wiki/Extractors#youtube)
- [PO token providers for clients/content that need them](https://github.com/yt-dlp/yt-dlp/wiki/PO-Token-Guide)

## Settings

```dotenv
YTDLP_PLAYER_CLIENTS=default,-web_embedded
YTDLP_YOUTUBE_COOKIES_ENABLED=false
YTDLP_PROXY=
```

`YTDLP_COOKIES_FILE` may remain configured. Public YouTube URLs ignore it unless
`YTDLP_YOUTUBE_COOKIES_ENABLED=true`; other sites retain their configured cookies.
Opting into account cookies changes the available formats and may require a PO
token provider. It is not a general fix for 403. An empty `YTDLP_PLAYER_CLIENTS`
restores yt-dlp's unmodified defaults.

Keep `YTDLP_PROXY` empty on the current residential home server. The old EC2
reverse tunnel no longer exists. Metadata, captions and media must use the same
cookie/proxy policy. Video-ID extraction deliberately does not force media clients.

Downloads retry requests three times and individual fragments five times, with
a one-second fragment retry delay and two concurrent fragments. Exhausting retries
aborts the download instead of silently skipping audio. The existing 500 MB cap
and ten-minute subprocess deadline still apply.

## Build and rollout

`requirements.txt`, `Dockerfile`, and the dependency canary's
`EXPECTED_YTDLP_VERSION` pin the same yt-dlp release. Pip installs after the
Dockerfile's executable download and otherwise overrides that pin. A regression
test requires the three pins to agree. Image builds assert both the installed
CLI and Python package versions after pip finishes.

After committing, build and recreate the affected services from this checkout:

```bash
docker compose build api worker-1 worker-2 worker-3 worker-4
docker compose up -d --no-deps api worker-1 worker-2 worker-3 worker-4
```

Recreation is required to refresh an API container's stale `.env`; `restart`
does not reload environment values. Recreating an existing image does not update
its installed dependencies. Confirm the version and proxy in every
affected container, and verify health after recreation. Do not run
`scripts/deploy.sh` with an unpushed local commit: it resets to `origin/main`.

## Verification

Regression tests cover anonymous YouTube requests across URL forms, optional
cookies, preservation of other-site authentication, canonical-ID extraction,
caption-to-audio fallback, and failure/cleanup on missing fragments.

The incident URL was fully downloaded inside the production worker in an isolated
temporary directory using the new settings: **14,612,390 bytes**, audio-only AAC,
**2,370.33 seconds of decoded audio**. A short `--test` is insufficient. Decode
the entire output with FFmpeg, or verify the converted WAV duration; the source
HLS container's reported duration can underestimate the actual decoded duration.

This validated ingestion and conversion without submitting a billed transcription
or calling the LLM. The contemporary Ollama HTTP 402 incident was independent;
LLM jobs have since moved to the operator's Codex/Luna worker, documented in
[Codex operations](CODEX_WORKER.md).

The changed `Downloader` implementation was also exercised in a fresh worker
process with the pinned executable supplied only to that smoke test. Caption
fallback, full download, 16 kHz mono PCM WAV conversion, temporary-file cleanup,
and canonical ID `Mc5forNfXDQ` all passed. The WAV measured **2,370.386 seconds**
and **75,852,426 bytes**. This used temporary output paths and did not replace
the executable or reload the running API/Celery services.

Validation on 2026-11-10: the full backend unit suite passed, as did the focused
YouTube/caption/cache regression tests and `git diff --check`. Production rollout
is a separate step: the isolated smoke did not rebuild or recreate services.

## Repeat incident and deployment safeguards — 2026-11-14

Video `aXBHMZThUJ4` failed four attempts at 17:43–17:44 Dubai time. There were no
manual captions, and audio download returned HTTP 403 before STT or LLM work.
The API and all four download workers still had yt-dlp `2026.07.04`. The source
policy changes were loaded, with no proxy or YouTube cookies, but earlier
container recreations reused the existing images and did not install the pin.

A temporary, checksum-verified upstream `2026.10.26` executable was tested inside
an existing production worker with the unchanged application downloader. The
exact failed URL downloaded and converted successfully in 24.5s: **1,865.119625s**
of 16 kHz mono PCM, **59,683,906 bytes**. Temporary files were removed; this
diagnostic did not replace the production executable or submit a transcription.

The scheduled dependency canary now checks the actual `yt-dlp --version`
executable. A mismatch is permanent drift requiring an image rebuild; it surfaces
through the existing Hermes canary check. A local timeout remains transient.
This checks dependency installation, not continued availability of every video.

`scripts/deploy.sh` also checks configured API/worker services against the
requirements pin even on an empty Git diff, forces a rebuild on drift, and
verifies versions after deployment. Source restarts discover configured worker
services instead of attempting retired worker-5 through worker-8 services.
Do not run that script against local unpushed work: it resets to `origin/main`.

The repeatable full-ingestion smoke uses the production executable and application
download/conversion methods, verifies the decoded WAV, and removes its temporary
files. It does not write transcript records or use STT/LLM/application credits:

```bash
docker compose exec -T worker-1 python - \
  'https://www.youtube.com/watch?v=aXBHMZThUJ4' --expected-duration 1865 \
  < scripts/smoke_youtube_download.py
```

This is a complete download, not yt-dlp's short `--test` probe. A smoke failure
must stop the rollout before the remaining workers are recreated.

### Production rollout completed

The API/worker images were rebuilt from this checkout using a source-only build
context. The standalone Buildx and Compose plugins were invoked directly because
the host's Docker CLI executable remains affected by its storage fault. The
build asserted both yt-dlp versions. An isolated candidate passed package
consistency, API import, Redis, downloader-version and Codex connectivity checks.

Existing image IDs were retained under `transcriber-api:rollback-youtube-20261114`
and `transcriber-worker:rollback-youtube-20261114`. Container/environment snapshots
were saved outside Git under a private directory on `/mnt/external`. The validated
image was promoted to the normal `latest` tags. Worker-1 was recreated first,
and its installed production executable passed the full reported-video smoke
in **16.83 seconds**, producing **1,865.119625 seconds** of decoded audio and a
**59,683,906-byte** PCM WAV. No temporary binary or PATH override was used.

Only after that passed were worker-2, worker-3, worker-4, hermes-worker,
celery-beat and the API recreated sequentially. All seven services are healthy,
and each confirms CLI/package version **2026.10.26**, private Redis access,
anonymous YouTube policy, no proxy, and the ready `gpt-6-luna` worker. Redis and
nginx were not recreated. `/health` through nginx passed. Six synthetic LLM
application checks also passed on the rebuilt API without customer data or
external application actions.

Validation: **1,794 backend unit tests passed**, including six new dependency
drift checks; 56 focused downloader/caption/canary tests passed. Shell syntax,
Python compilation and `git diff --check` passed. The new drift probe reported
the old production version as a permanent mismatch before rollout and healthy
on every service afterward. All smoke-test audio and the isolated candidate
container were removed. The original failed transcription remains in history;
retrying the URL now uses the rebuilt workers.

The system SSD's medium-read fault remains unresolved. Successful image rebuild
and rollout do not repair that hardware problem.
