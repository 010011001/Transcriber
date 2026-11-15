# Chat Assistant and searchable Knowledge Library

Date: 2026-11-15. Status: implemented and deployed; see
[rollout and verification](../../CHAT_ASSISTANT.md). Findings below record the
pre-migration audit baseline.

## Recommended product direction

Make **Chat Assistant** the product for website visitors and owner testing. Give
it a document library, a chat playground, instructions, and publishing settings.
Retire conversational voice from the dashboard, embedded widget and public
assistant API through a staged transition.

Scope assumption: this removes the assistant's spoken conversations. File/URL
transcription, live transcription, Interview/Sales/Discovery coaching, Live
Translator and TTS Translator remain separate products. The scope question was
sent to the owner; this assumption must be reconciled with any later answer.
Ordinary customers upload files through their browsers; the owner's local folder
is a pilot input, not a server-folder feature exposed to customers.

This is a product decision, not a measured finding that most visitors prefer
chat. The current data does not establish channel preference or conversion.

## Findings from the checkout and live configuration

Read-only audit against commit `ee03371`. Reference scan found 83 files across
app (24), frontend (22), tests (32) and docs (5), using assistant-related voice
identifiers. This is an impact indicator, not a list of files to delete.

| Finding | Evidence | Consequence |
| --- | --- | --- |
| Text chat already exists | `frontend/src/components/ChatLane.tsx`, `app/routes/inapp_chat.py`, `app/services/inapp_chat_service.py` | Reuse working conversation flows. |
| Text and voice share their engine | `voice_agent_service.py` provides persona loading, prompt construction, replies, truthfulness checks, conversation closing and transcript saving | Extract shared behavior before retiring speech modules. |
| Actions also have voice names | `app/services/voice_tools/` is used by chat, widget, Messenger, connections and booking flushes | Keep bookings, calendars, webhooks and confirmations working. |
| Access is tied to a voice gate | Chat and widgets use `Service.VOICE_AGENT`; current gate is Pro plus eligible trial | Rename entitlement with compatibility; do not accidentally change plans. |
| Billing has two different contracts | Live config: chat 1 credit/conversation; voice 12 credits/started 3 minutes | New chat API should use chat accounting. Existing voice sessions must retain their original settlement semantics. |
| One widget needs conversion | Live metadata: one enabled widget, mode `both`, retention enabled; two `voice` profiles | Preserve widget key, origins, theme, profile IDs, tools and retention choice. |
| No reliable preference metric | Saved conversations in last 30 days: `voice_ai=0`, `widget_chat=0`, `messenger=0`; no active in-app/voice API/registered voice sessions at audit time | Saved rows are not complete usage analytics. Zero saved rows does not prove no traffic. |
| Historical types mix channels | In-app typed chat saves `source_type=voice_ai`; webhooks use `voice_chat.saved` | Relabel historical records correctly without guessing their original channels or breaking integrations. |
| Persistence uses legacy keys | Profile mode `voice`, fields `voice_role`, `voice_knowledge`, etc.; widget mode constrained to `chat/voice/both` | Keep compatibility at the storage boundary during rollout. |
| Knowledge is bounded prompt text | Editors cap each field at 8,000 characters; default persona budget is 12,000 | Full documents need separate storage and retrieval. Raising the prompt limit alone is inadequate. |
| The owner's TXT pilot fits ingestion easily | 17 UTF-8 TXT files, 39,403 bytes / 39,389 characters; largest 3,646 bytes. One additional Markdown file exists | Import all 17 TXT documents as individual sources. Treat Markdown as a separately visible selection. |
| Speech dependencies are shared | Live transcription and TTS Translator also use AssemblyAI; TTS Translator shares microphone/audio helpers | Remove assistant speech call sites, not shared speech providers or credentials. |
| Product copy has existing drift | Privacy still describes Ollama cloud although active LLM transport is central Codex/Luna; some gate comments say API-only although dashboard chat exists | Review all affected pages against actual behavior, not old comments. |
| Widget script has independent caching | `nginx.conf` serves fixed `/widget.js` with 300-second browser/edge caching | Support old cached widget clients through the cutover. |

### Ownership defect: first implementation priority

`inapp_chat.start_chat()` validates entitlement, then accepts a caller-supplied
profile ID. `inapp_chat_service.start_session()` loads its greeting by profile ID
without verifying the profile belongs to that caller. `get_persona()` also does
not establish ownership itself. The browser voice start path likewise passes a
received profile ID into the persona loader without a visible owner lookup.

A local diagnostic used only MagicMock and fakeredis, with owner A and a
synthetic profile B. Session startup returned B's synthetic greeting; the only
queried table was `assistant_knowledge`, and no `user_id` predicate was used.
This demonstrates a missing authorization step, not evidence of real misuse.
No customer documents or conversations were fetched for that diagnostic.

The backend uses a Supabase service-role client that bypasses RLS, so new library
RLS alone cannot fix application authorization. Validate ownership and supported
profile mode before reading any greeting, knowledge, document, cache or tools.
Unknown and foreign profile IDs must both fail without revealing existence.

## Target user experience

- **Live Coach:** existing Interview, Sales and Discovery setup, distinguishable
  from the visitor-facing assistant. Keep `/assistant` links working during the
  navigation transition.
- **Chat Assistant:** a selected assistant with Playground, Knowledge, and
  Settings/Channels tabs. Use `/chat-assistant`; redirect `/voice-agent` there.
- **Knowledge:** multi-file and folder selection, TXT/Markdown/PDF/DOCX,
  per-file progress, preview, document title/tags, ready/failed states, replace,
  disable and delete. No terminal or server-path requirement for customers.
- **Playground:** choose the assistant before starting; view retrieved sources
  alongside replies. Clearly distinguish a real billed conversation from any
  future owner-only diagnostic preview; do not silently waive existing charges.
- **Website chat:** open directly to the greeting and text box, with no voice
  picker or microphone permission. Keep mobile layout, keyboard access,
  formatting, lead collection, calendar actions and existing embed snippets.
- **Publishing:** draft documents become available to selected assistants only
  when enabled. Show that enabled material can inform anonymous visitor answers.
  Owner-readable source previews must never become anonymous document downloads.

## Knowledge architecture

### Storage and import

Keep short persona/instruction fields separate from full reference documents.
Use additive migrations, provisionally the next unused migration numbers at
implementation time, for:

1. `knowledge_documents`: owner, title, filename, media type, normalized text,
   checksum, revision, status, timestamps and extraction error code.
2. `knowledge_chunks`: document/revision, ordinal, heading, text and search index.
3. `assistant_document_links`: owner-validated profile/document attachment and
   enabled state. A document can be reused across that owner's assistants.

Names are proposed, not existing tables. Prefer extracted text in Postgres for
the first release; retaining original binaries is a separate explicit choice.
TXT/Markdown imports need no LLM. PDF/DOCX can reuse extraction helpers while
keeping the original CV parser's five-section workflow available.

Process imports with existing Celery infrastructure and durable status in the
database. Apply finite batch, per-document and per-account byte/document limits;
make limits visible in the UI. Set initial values after testing representative
imports, rather than advertising unlimited storage. Chunk along headings and
paragraphs, preserve workflow step order, and retain adjacent-section pointers.

Use owner-scoped checksums for idempotent retries and duplicate detection.
Replacing a file creates a revision; switch search to the new revision only
after extraction/indexing succeeds. Deleting/disabling a document immediately
excludes it from future retrieval and invalidates revision-keyed caches. Saved
conversation transcripts retain their existing owner-controlled retention rules.

For the pilot, snapshot a filename/hash manifest, import the 17 TXT files through
the same ingestion service used by browser uploads, show a preview, and enable
them for the explicitly selected owner/profile. Do not guess the account from a
directory name or attach documents to every profile. Do not publish their text
or filenames into repository fixtures or this plan.

### Search and answer generation

Start with indexed Postgres full-text search, boosted titles/tags and a project
catalogue. This uses the existing database without a separate embedding model
or vector service. Keyword search can miss paraphrases; include those in release
tests. Add semantic/hybrid retrieval later if measured recall requires it.

For each turn:

1. Resolve authenticated owner and permitted assistant. For anonymous widgets,
   derive both from the verified widget/session configuration, never request
   parameters supplied by a visitor or model.
2. Load core instructions, then search only enabled documents attached to that
   assistant. Use the current question and limited recent conversational context
   to resolve follow-ups such as “what technologies did that project use?”
3. Retrieve bounded passages with source IDs, headings and relevant adjacent
   workflow steps. Keep the full document available for focused follow-up
   retrieval when a workflow crosses chunk boundaries.
4. Pass those passages into the shared Luna answer path as reference data.
   Update existing truthfulness and numerical grounding checks to include that
   authorized evidence in plain, tool and fallback reply paths. Documents cannot
   override platform instructions or authorize actions.
5. Validate cited source IDs against actual retrieved hits. Render owner-approved
   display titles in chat; never expose filesystem paths, raw storage URLs, or
   documents from another account. Ask a clarifying question when evidence is
   insufficient rather than inventing an answer.

“List all projects” needs a different path: query the document/project catalogue
and paginate a complete list with counts. A top-five passage search or a single
summary cannot honestly promise all projects. Multi-project comparisons can use
targeted retrieval across selected documents; large exhaustive reports can use
bounded background jobs with visible progress.

Introduce this through a common assistant service used by dashboard chat,
website chat, public text API and Messenger. Existing profile fields continue
to work. Search errors must be distinguishable from an empty library; do not
silently present a search outage as “you have no information about this.”

## Migration and compatibility

| Area | First release | Later retirement |
| --- | --- | --- |
| Shared Python engine | Extract `assistant_service` behavior; keep old import wrappers | Remove wrappers after all callers and tests migrate. |
| Tools | Retain existing handlers, ToolContext ownership, confirmations and provider connections | Rename package only after imports and integrations are covered. |
| Product routes | New `/chat-assistant`, old `/voice-agent` redirects | Keep inexpensive deep-link redirects. |
| Auth/access | Add Chat Assistant entitlement with existing Pro/trial policy; temporarily emit/read old key | Remove legacy key only after supported clients update. |
| Profile storage | Display neutral labels while mapping existing `voice` mode and `voice_*` fields | A later storage rename is optional; do not require destructive rewrites for branding. |
| Dashboard API | Canonical `/api/chat/...`, temporary `/api/voice-chat/...` aliases | Retire aliases only with client compatibility evidence. |
| Public API | Add authenticated `/api/v1/chat/sessions`, `/turn`, `/end` using JSON text and flat chat charging | Deprecate `/api/v1/voice-ai/...` with a migration guide and explicit retirement date. |
| Website widget | Preserve keys, signed tokens, origins, themes and retention; snapshot old mode; convert to chat under a rollout flag | Remove voice picker/audio code and `/ws/widget-voice` after cached clients and sessions drain. |
| Saved conversations | Continue rendering historical `voice_ai`, `widget_chat`, `messenger` | New neutral source type/channel metadata requires an additive CHECK update; do not mass-retag ambiguous history. |
| Webhooks/n8n/Make | Preserve existing `voice_chat.saved` delivery contract and subscription settings | Offer a versioned neutral event only with opt-in mapping; avoid duplicate deliveries. |
| Billing/sweepers | Keep chat charge-once, empty-session guards, owner billing and idle finalization | Retire voice metering and its sweep only after old sessions settle. |
| Speech services | Disable new assistant voice sessions at the chosen retirement milestone | Remove assistant-only code/config after drain; retain providers used by other products. |

The old public voice endpoint accepts text and optional speech synthesis. It may
be used as a text automation today: removing it without a replacement would break
those clients too. Do not silently turn its existing time-based voice contract
into flat chat billing. Publish new behavior under the text API, provide a
transition, and use Deprecation/Sunset metadata for the old API when dates are
actually decided. Customer announcements are a future rollout action; none were
sent as part of this research.

## Implementation sequence and acceptance gates

| Stage | Work | Required evidence before advancing |
| --- | --- | --- |
| 0: authorization and baseline | Fix profile ownership in current chat/voice paths; add regression tests; record chat latency and dependency contracts | Foreign/unknown profiles rejected before reads; legitimate Pro/trial behavior preserved; no new credit charge. |
| 1: separate shared engine | Extract assistant logic and persistence, retain compatibility imports, isolate speech transport | Existing chat/widget/Messenger, booking/timezone, grounding, close/save, billing and webhook tests pass with matching behavior. |
| 2: library storage and ingestion | Add tables/indexes/RLS and backend authorization, ingestion API/jobs, revision lifecycle and quotas | Multi-user isolation at API, search and direct Data API; retry/replacement/deletion tests; no cross-account cache hits. |
| 3: retrieval and pilot | Add shared retrieval/evidence handling and catalogue path; import selected pilot files privately | All 17 TXT files indexed exactly once; facts discoverable in every file; complete list, workflow and follow-up tests pass. |
| 4: chat product UI | Ship Chat Assistant navigation, Knowledge tab, playground, text API, chat-only widget mode and revised copy | Desktop/mobile browser tests; old embed unchanged; profile selection and file status work; widget requests no microphone. |
| 5: retirement rollout | Deprecate old voice API, transition widget settings, disable new assistant voice starts at agreed milestone, drain sessions | Client/API usage checked independently of transcript counts; existing sessions settle once; cached-widget compatibility and rollback rehearsed. |
| 6: cleanup and monitoring | Retire assistant-only speech paths and old promotions; refresh docs/examples/health checks | No unexpected assistant STT/TTS calls; transcription/translators pass regression; archived rollback/reference remains available. |

Stages 2–3 implement the already requested library. Stage 4 unifies its interface
with the chat product; stage 5 performs the externally visible retirement. Keep
these as separate reviewable commits/releases, not one global string replacement.

### Tests and measurements

- Golden questions covering each of the 17 pilot sources, paraphrases, ambiguous
  follow-ups, cross-project comparisons, whole workflows, unknown facts and a
  complete project list. Prepare expected evidence from files without copying
  private material into committed tests; commit synthetic equivalents instead.
- Tenant isolation for upload, attach, preview, search, citations and deletion;
  verify failures before greeting/persona retrieval. Test disabled documents,
  failed replacements, stale caches and direct anonymous Data API access.
- Existing booking/calendar actions remain behind the same ownership and
  confirmation rules. Reading a workflow document does not automatically execute
  it. Preserve anti-invention, injection and numerical grounding behavior.
- Charge once under retries/concurrent turns; zero charge for an empty or failed
  reply; no mixing old voice duration billing with new chat billing. Confirm
  trial access, credit exhaustion, session end and idle sweeps.
- Browser checks for multi-file/folder import, per-file errors, refresh/resume,
  mobile layout, keyboard access, widget origins, old URLs and stale widget JS.
- Performance at 1, 5 and 10 concurrent chats while imports run: measure queue,
  retrieval, Luna and total response times separately. Proposed initial retrieval
  target: p95 below 250 ms on the tested corpus; treat this as a release target,
  not a measured promise. Compare ordinary chat latency against the baseline.
- Storage/index growth, import queue saturation, retrieval failures, unanswered
  rate and source coverage. Log IDs/timings/counts without raw CV/document text.

Do not reuse probes that create real users, appointments or webhook deliveries
for a supposedly read-only smoke. Use synthetic fixtures and controlled tool
stubs, then a clearly scoped owner pilot. Existing repository-wide TypeScript
errors and stale tier-screen copy assertions were documented in
`docs/VOICE_KNOWLEDGE.md`; record a baseline and avoid attributing them to this
migration without comparison.

## Product copy and operations checklist

Audit `App.tsx`, `AppLayout`, `VoiceAgent`, `Assistant`, `ChatLane`,
`WidgetManager`, `Home`, `Pricing`, `Help`, `Developer`, `Terms`, `Privacy`,
`Transcripts`, `TranscriptView`, frontend types/plans/hints, public widget JS and
guide assets. Update current promises and prices; retain historical identifiers
only in explicit compatibility paths. Provider/retention statements need to
describe actual Codex/Luna and document handling, without asserting unverified
provider retention terms.

Backend audit includes `main.py`, assistant/chat/widget/voice/API routes,
`voice_agent_service`, `voice_api_service`, `inapp_chat_service`,
`widget_service`, `messenger_service`, `voice_tools`, connections, pending booking
flushes, access policy, config, Celery tasks/schedules and Sentry checks. Include
database constraints, nginx WebSocket locations, examples and n8n recipes.

Use independent flags for new chat UI, document retrieval and voice retirement.
Snapshot widget modes/config and back up new document tables before cutover.
Rollback should restore prior widget behavior and disable retrieval without
dropping imports, changing credits or rolling back unrelated work. Archive
assistant voice source/config references without auth files or API keys.

The previously reported host SSD fault is still an operations constraint; this
research did not repair or re-test it. Keep backups on external storage and use
the already working deployment tooling rather than relying on the damaged
Docker CLI executable.

## Cost and decisions

Keep the active central Luna worker for answers and existing Pro/trial access and
1-credit chat rates for the initial release. Removing conversational voice
removes that path's STT/TTS usage, but does not lower the cost of transcription
or translation products. TXT/Markdown indexing with full-text search has no
embedding-model call; database, storage, CPU and Luna usage still exist.
Optional summaries can use Luna once per document revision in the background.

Decisions to settle before their implementation milestone: scope of other
speech products, final navigation name, visible storage quotas, exact legacy API
retirement date and any future pricing changes. Recommended defaults above
allow implementation preparation without guessing a new subscription policy.

## Primary sources checked

- [Supabase full-text search](https://supabase.com/docs/guides/database/full-text-search): indexed matching and ranking within the existing database.
- [Supabase hybrid search](https://supabase.com/docs/guides/ai/hybrid-search): lexical and semantic retrieval solve different matching problems; semantic support is a measured follow-up option.
- [Supabase RLS](https://supabase.com/docs/guides/database/postgres/row-level-security): service-role requests bypass RLS, making application owner checks essential here.
- [Intercom knowledge sources](https://www.intercom.com/help/en/articles/9440354-knowledge-sources-to-power-ai-agents-and-self-serve-support): a current product example of managing sources separately from the channels allowed to use them. This supports the proposed library organization, not a claim that SoundInked visitors prefer chat.
- [RFC 9745](https://www.rfc-editor.org/rfc/rfc9745.html) and [RFC 8594](https://www.rfc-editor.org/rfc/rfc8594.html): communicate API deprecation and an announced retirement date as separate concepts.

Research performed: source/configuration mapping, aggregate live metadata reads,
pilot file inventory and an isolated authorization diagnostic. No production
code, schema, widget setting, subscription, document attachment or external
customer message was changed during planning.
