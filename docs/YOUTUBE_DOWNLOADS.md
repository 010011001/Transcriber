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

Both `requirements.txt` and `Dockerfile` pin the same yt-dlp release. Pip installs
after the Dockerfile's executable download and otherwise overrides that pin.
Do not update only one of them.

After committing, build and recreate the affected services from this checkout:

```bash
docker compose build api worker-1 worker-2 worker-3 worker-4
docker compose up -d --no-deps api worker-1 worker-2 worker-3 worker-4
```

Recreation is required to refresh an API container's stale `.env`; `restart`
does not reload environment values. Confirm the version and proxy in every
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

This validates ingestion and conversion without submitting a billed transcription
or calling the LLM. Ollama's separate HTTP 402 failures remain a provider-access
issue and are not fixed by a successful YouTube download.

The changed `Downloader` implementation was also exercised in a fresh worker
process with the pinned executable supplied only to that smoke test. Caption
fallback, full download, 16 kHz mono PCM WAV conversion, temporary-file cleanup,
and canonical ID `Mc5forNfXDQ` all passed. The WAV measured **2,370.386 seconds**
and **75,852,426 bytes**. This used temporary output paths and did not replace
the executable or reload the running API/Celery services.

Validation on 2026-11-10: the full backend unit suite passed, as did the focused
YouTube/caption/cache regression tests and `git diff --check`. Production rollout
is a separate step: the isolated smoke did not rebuild or recreate services.
