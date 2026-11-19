# Chat Assistant and Knowledge Library

Deployed 2026-11-15. Chat Assistant replaces conversational voice in the dashboard
and website widget. File/YouTube transcription, Live Coach, Live Translator and
TTS Translator remain available.

Terms, Privacy, Cookie Policy and Recording Consent were aligned with the
chat-only product and actual knowledge/data lifecycle on 2026-11-15. See
[policy changes, sources, export coverage and remaining operator details](LEGAL_POLICIES.md).

## Using the assistant

Open **Chat Assistant** and select an assistant:

- **Playground:** start a real chat and see reference source titles with replies.
  Starter includes 50 private conversations/month, Creator 200; Pro/trial have
  no extra private cap. Each successful new conversation uses one shared credit.
  Website/Messenger publishing, bookings and Chat API remain Pro/trial.
  See [package access and quota rules](PRICING_ACCESS.md).
  Charging happens on the first successful reply; opening an empty session is free.
- **Knowledge:** select multiple files or a folder. TXT, Markdown, text-based PDF
  and DOCX are supported. Preview, edit titles/tags, and enable the documents the
  assistant may use. New imports are disabled by default. Enabled material can
  inform replies to website visitors and other configured channels.
- **Settings:** edit instructions, CV and short project sections, or open
  Integration to publish on a website. CV PDF/DOCX preview/apply remains available.

Full extracted text is stored separately from persona fields. Each question
searches enabled, attached sources and sends bounded relevant passages to Luna.
Small matching documents can be supplied whole, preserving workflow step order.
Search is lexical with title/tag boosts; it does not promise semantic matching
for arbitrary paraphrases. There is no additional embedding model.

Ask **“list all projects”** for the document catalogue. This is database metadata,
not a model summary that might omit titles. Above 60 sources, the reply explains
how to request `list projects page 2`. Document count is distinct from project
count: several documents can describe one project.

Limits: 5 MB/file, one million extracted characters/document, 100 files and 20 MB
per batch, 1,000 documents and 50 MB/account, at most 100 queued imports/account.
Pending replacement text counts toward storage. Replacements retain the old
searchable revision until successful indexing. Failed imports offer Retry.
Duplicate content is reused within an account. Existing documents can be
attached to another assistant owned by that account. Disabling excludes future
retrieval; deleting removes the document from every attached assistant. Saved
conversations retain their independent retention settings. Source files are unchanged.

## Implementation and compatibility

`app/services/assistant_service.py` is the shared engine. The former
`voice_agent_service` import resolves to the same module. Bookings, calendars,
confirmation rules, grounding, timezones, closing, persistence and Messenger
remain supported. Voice-named storage fields are compatibility identifiers.

Owner checks run before chat reads greetings and on subsequent turns. Library
routes and SQL functions scope documents to owner/profile; a database trigger
rejects cross-owner attachments. New tables deny anonymous/authenticated direct
Data API access. Backend service-role requests still require application owner
checks. Raw previews are owner-only; source references never expose server paths.

Migrations 38 and 39 add documents, chunks, links, staging/indexing/search RPCs,
quotas, RLS/grants, chat-only widget configuration and the `assistant_chat` source
type. Historical types remain valid. Celery handles indexing; a periodic recovery
task re-enqueues durable queued rows. Generation tokens prevent stale jobs from
overwriting replacements. TXT/Markdown indexing needs no LLM. Extracted text is
stored in Postgres; original file binaries are not retained.

Dashboard chat uses `/api/chat/sessions`, `/turn`, `/end`; `/api/voice-chat/...`
remains an alias. Public API clients use JSON and existing API-key authentication:

```text
POST /api/v1/chat/sessions
{"profile_id":"YOUR_ASSISTANT_ID"}
POST /api/v1/chat/sessions/SESSION_ID/turn
{"message":"Which projects use React?"}
POST /api/v1/chat/sessions/SESSION_ID/end
```

Replies include `reply`, `sources`, `credits_charged`, and `ended`. New voice API
sessions return 410 with a successor link. Existing voice turn/end paths and
sweepers remain for settling old sessions with original accounting. Assistant
voice WebSockets return a retirement message without acquiring STT/TTS resources.
The current widget has no microphone flow even if cached config says `both`.
Keys, origins, themes, retention preferences and old embed snippets are retained.
The widget script's cache policy is 300 seconds. Historical transcripts still
render; new typed chats use `assistant_chat`. The `voice_chat.saved` webhook
event/settings remain compatible with n8n/Make consumers.

## Pilot and verification

The portfolio's public contact email matched the configured app owner, resolving
to exactly one account and one active assistant. All 17 TXT files were imported,
enabled, indexed and individually retrievable there. The catalogue contains all
17. The additional Markdown file was not implicitly imported. A redacted source
secret scan found zero findings. No private text, email, IDs or filename inventory
is committed; manifests and mapping are in the private backup.

- Final full unit suite: **1,814 passed**, plus **44 focused worker/library checks**
  after extending the tool-round scheduling assertion. Legacy voice-client tests read
  the archived pre-migration widget; active text-widget behavior has browser tests.
- **12 Chromium checks:** bulk/folder upload, enable, preview, replacement/delete,
  mobile chat/sources, old URLs, text-only widget, CV/profile races, plan gates.
  These passed against the deployed public bundle with authenticated API fixtures.
- **15 real PostgreSQL checks:** 17-source retrieval/workflows, tags, 67-source
  pagination, duplicates, atomic replacement, stale jobs, disable/delete, owner
  isolation and anonymous access. All synthetic SQL rows roll back.
- **11 live checks:** temporary confirmed test account, actual HTTP handlers,
  real Celery/Postgres indexing, Luna replies, public API, CV and charge-once
  behavior. Charges are captured, tool actions and transcript/webhook saving are
  stubbed, and the synthetic account/documents are deleted. TestClient overrides
  authentication for that synthetic owner; actual subscription gates run.
  No emails or bookings are sent.
- Six further active-provider checks passed for CV, summarization, tool proposal
  and tool-result handling, Hermes and coaching tips, all using `gpt-6-luna`.
- Production build and secret guards pass. Existing unrelated repository-wide
  TypeScript errors remain; changed/new assistant components have no diagnostics.
  Stale tier-screen wording assertions were updated.

Observed synthetic import/index completion: **10.60 seconds for 17 files**.
Grounded chat replies: **4.58–6.48 seconds**; CV parsing: **4.39–4.46 seconds**.
These are samples, not guarantees. The actual portfolio's remote REST retrieval
measured median **441 ms**, p95 **464 ms** over 17 requests. The proposed 250 ms
retrieval target was not met; remote database round trips remain material.
Catalogue replies avoid LLM latency. Shared worker/account capacity is unchanged.

A concurrency check exposed a routing problem inherited from the combined
voice/chat service: short text replies used the single reserved live slot and a
12-second queue wait. Five of ten simultaneous probes returned empty replies.
Text chat, including tool rounds, now explicitly uses the existing scalable
batch pool with a 30-second queue bound and the live generation deadline (45
seconds by default). Live coaching retains its reserved slot. Pool limits and
the central account are unchanged.

With background indexing active, the repeat synthetic short-reply probe passed
1/1, 5/5 and 10/10 requests: elapsed 3.06s, 10.30s and 13.80s respectively. At
ten concurrent requests, median was 8.15s and maximum 13.80s. These measure short
generation/lookup probes, not ten full-length customer conversations. The
temporary disabled benchmark document was deleted afterward. Use
`scripts/benchmark_chat_knowledge.py` with a private verified owner mapping to
repeat the controlled check; it performs real model requests.

## Operations

### Knowledge Library layout correction (2026-11-15)

Hidden file inputs used `sr-only` (absolute positioning) without a containing
positioned ancestor inside the dashboard scroller. Their static positions
escaped to the root document: a 1440×900 browser with 17 sources had an HTML
scroll height of 4,187 pixels even though the app itself occupied 900 pixels.
The result was a large blank area below the app, visible in full-page captures.
The library and upload labels now contain those inputs; root height stays at
the viewport height on desktop and mobile.

Document cards now use theme borders, readable controls, status badges and a
two-column desktop grid. Title/tag fields are under **Edit document details**
and retain their existing save-on-blur behavior. Previews use a native modal
dialog with contained scrolling, keyboard focus containment, Escape dismissal
and focus restoration. Tag search and clear-search feedback are included.
All 16 browser checks passed, including new regression checks for 17-source
scrolling on desktop/mobile, editing, search and preview focus. No API, storage
or uploaded content was changed. The production frontend was rebuilt and deployed.

`KNOWLEDGE_LIBRARY_ENABLED=true` enables retrieval.
`ASSISTANT_VOICE_ENABLED=false` retires assistant speech; the latter is retained
for controlled rollback. Defaults are in `.env.example`. API, four workers,
Hermes and Beat restarted sequentially and became healthy. Existing pinned
images were retained, preserving the YouTube downloader fix.

Private rollback: `/mnt/external/transcriber-chat-rollout-_8hna0m5` holds prior
frontend/source, widget settings, rollout ledger, owner mapping and portfolio
manifests/reports. The source-only voice archive is
`archive/assistant-voice-2026-11-15/`, with SHA-256 manifest and no credentials.
Keep additive library tables during rollback; restore only affected code/widget
settings, preserve imports/credits, and review newer work before restoring.
The previously reported host SSD fault remains unresolved; this deployment used
the working standalone Compose plugin. No service definitions or credentials changed.

Checks: `scripts/smoke_knowledge_database.py` uses rolled-back SQL fixtures;
`scripts/smoke_chat_assistant.py` deliberately creates and cleans a synthetic
account; `scripts/smoke_codex_worker.py --require-active-provider` checks Luna
features without real tool actions. Operators can import a local collection via
`scripts/import_knowledge_folder.py` with explicit account email, assistant name
and folder. Imports remain disabled unless `--enable` is supplied.
