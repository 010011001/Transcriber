# CV and project references for Voice/Chat AI

Superseded by [Chat Assistant and Knowledge Library](CHAT_ASSISTANT.md). The CV
preview/apply workflow remains supported; conversational voice is retired.

Implemented and deployed 2026-11-15. The API was restarted with the mounted source
and the production frontend was rebuilt and published. Health and active Luna
readiness passed afterward. The previous frontend and backend source are saved
under `/mnt/external/transcriber-voice-knowledge-rollback-j2m026be`; previous
hashed frontend assets are retained for browsers with the old app open.

Open **Voice/Chat AI → Upload CV & add projects**. This opens the selected
Voice/Chat profile in AI Assistant. If no Voice profile exists, create one there.

1. Choose **Upload CV** and select a text-based PDF or DOCX, up to 5 MB.
2. Review the extracted sections, uncheck anything you do not want, then choose
   **Apply Selected**. Applying replaces the selected sections' existing content;
   previewing alone saves nothing. The source file is processed in memory.
3. Choose **Add projects for reference**, enter project names, your role,
   technologies and results, then **Save**. Include the useful details alongside
   any links; the assistant does not fetch those links automatically.
4. Return to Voice/Chat AI with that profile selected. Start a new voice session
   after editing its knowledge. Chat reloads the saved knowledge on each turn.

Only keep information you want this assistant to share with its users. The same
profile powers its website widget and connected channels, where configured.

## Cause and implementation

The editor previously rendered CV upload only for Interview profiles. The Voice
section menu offered five persona fields and excluded Projects. Furthermore,
`voice_agent_service.get_persona()` queried only those five fields, so adding CV
or project rows through another client would not have made them available to the
assistant. The in-app voice context was also capped at 2,500 characters.

The editor now accepts CV reference fields and Projects for Voice profiles;
the shared persona loader includes them for voice, in-app chat, website widgets
and other consumers. The existing ownership-protected knowledge and CV endpoints
are reused. Migration 16 already permits these section keys: no schema or account
changes are needed. Parsing continues through the configured central Codex/Luna
worker. It keeps the existing five-field CV parser contract; Projects can be
entered separately.

The default voice context budget is now 12,000 characters, matching the widget's
default. If a profile exceeds its budget, short sections keep their content and
long sections share the remaining space. Truncated sections end in an ellipsis;
Projects and Guardrails are not silently dropped by a long preceding CV section.
Keep reference text concise; this is bounded prompt context, not document search.

Changing profiles clears the CV preview and ignores late parse/load responses
from the previous profile. The Voice/Chat link includes the selected profile ID
so an active Interview profile cannot capture an intended Voice upload.

## Verification

- 373 focused backend tests passed across voice, chat, widget, Messenger and
  assistant ownership/UUID validation.
- Three offline Chromium regressions passed: upload/preview/apply/project save
  and reload; changing profiles during parsing; creating the first Voice profile.
  All API data in these browser tests is mocked; no customer records are written.
  The same three tests also passed against the deployed `soundinked.com` bundle.
- `scripts/smoke_voice_knowledge.py` exercises a real synthetic DOCX upload,
  active Luna parsing, persona loading and both chat/voice reply generation.
  Database lookups use in-memory fixtures; there are no customer records, credit
  deductions, speech calls or external tool actions. Post-deployment API-container
  timings: CV parse **3.62s**, project-grounded chat **2.52s**, voice reply
  **2.53s**. These measure synthetic text generation, not full speech latency.
- Production Vite build passed. Repository-wide TypeScript checking still has
  existing errors in unrelated files; none reference the changed components.
- The older `tier_gating.spec.ts` still has three stale copy assertions for
  Voice AI/TTS lock screens. The actual lock screens render the newer plan
  wording; this change does not alter subscription gates. Its two unlocked UI
  checks passed.

Run the feature checks:

```sh
PYTHONPYCACHEPREFIX=/tmp/transcriber-pycache venv/bin/python -m pytest \
  tests/unit/test_voice_agent.py tests/unit/test_voice_api.py \
  tests/unit/test_widget_voice.py tests/unit/test_assistant_uuid_validation.py \
  tests/unit/test_inapp_chat.py tests/unit/test_widget_service.py \
  tests/unit/test_messenger.py -q
cd frontend
BASE_URL=http://127.0.0.1:5179 npx playwright test tests/voice_knowledge.spec.ts
```

The browser test requires a Vite dev server on the chosen port. The live smoke
can be run inside the API container with `python scripts/smoke_voice_knowledge.py`
when scripts are available, or by passing the script on stdin to Python. It
requires the configured Codex worker to be ready and makes three LLM requests.
