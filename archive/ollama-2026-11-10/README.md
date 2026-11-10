# Ollama implementation backup — 2026-11-10

`source.tar.gz` contains the original source files listed in `manifest.json`,
from the recorded Git baseline. The 47 files cover every tracked Ollama
reference under `app/` and `hermes/`, plus the dependency/build/environment
template. No live `.env`, keys, credentials, user documents, transcripts, cookies
or runtime state are included.

The active implementation retains the Ollama provider for configuration rollback.
See `docs/CODEX_WORKER.md` before changing providers. To inspect this snapshot,
extract it into a new temporary directory, then verify each extracted file against
its SHA-256 entry in the manifest. Do not extract over a running checkout.

```bash
mkdir -p /tmp/soundinked-ollama-restore
tar -xzf archive/ollama-2026-11-10/source.tar.gz -C /tmp/soundinked-ollama-restore
```
