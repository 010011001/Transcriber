# AI Assistant — Sales & Discovery Modes Design Spec

**Date:** 2026-06-16
**Status:** Approved (user delegated authority to apply recommendations)
**Approach:** A — introduce a `MODE_CONFIG` registry in `coach_service.py` driving the per-mode functions; add `discovery` mode; rework `sales` mode to open-ended.

## Goal

Extend the live AI assistant (real-time coach during a live transcription call) from 2 modes to **3 distinct modes**, each with its own goal, triggers, knowledge sources, and prompt:

- **Interview** (unchanged) — answer interview questions; sell your *skills to an employer*.
- **Sales** (reworked) — *you sell a product/service* to a customer; goal = close the **sale**. Output changes from a terse ≤25-word talking point to a **concise open-ended answer**.
- **Discovery** (new) — an inbound client is in a *two-way conversation* with you (a freelancer/consultant); you sell *yourself* using your experience/projects; goal = close the **client**.

## Context (current architecture)

- `assistant_profiles` table: one profile per `(user, mode)`; `mode` CHECK in `('interview','sales')`. `assistant_knowledge`: sections per profile, `section` CHECK over the 9 current sections.
- Live coach ([app/services/coach_service.py](app/services/coach_service.py)) runs per live session: trigger detect → cooldown → fetch knowledge → build prompt → call light Ollama model (`OLLAMA_INTERVIEW_MODEL`) → push suggestion card. Four functions branch on mode: `_triggers`, `_build_prompt`, `_get_knowledge`, `_category_for`. Q&A persistence is interview-only.
- Mode flows: client start message → [live.py](app/routes/live.py) (accepts only `interview`/`sales`) → `live_transcription_service` (stores `coach_mode`) → `coach_service.maybe_send_coach_suggestion`.
- Frontend: `AssistantMode = 'off'|'interview'|'sales'`, `SECTIONS_BY_MODE`, mode selector in `LiveTranscription.tsx`, profile manager in `Assistant.tsx`.

## Locked decisions

1. **3 separate modes** — interview, sales, discovery.
2. **Output = concise open-ended answer (~2–4 sentences)** for sales AND discovery. Interview output unchanged.
3. **Discovery knowledge sections:** `experience, projects (NEW), achievements, case_studies, free_text`.
4. **Discovery triggers:** direct questions **+** conversational cues (need/pain, budget/timeline, doubt, asking about background).
5. **Goals baked into prompts:** sales → close the sale (sell the product); discovery → close the client (sell yourself).
6. **Anti-hallucination guardrail** in sales + discovery prompts: use only provided knowledge; never invent product facts or experience.

## Architecture — `MODE_CONFIG` registry

In `coach_service.py`, replace scattered `if mode == ...` branches with one registry; all three modes (incl. interview, moved in verbatim) live here.

```python
@dataclass
class ModeConfig:
    triggers: list[str]                              # keyword/substring cues
    sections: list[str]                              # knowledge sections to pull
    persist_qa: bool                                 # save Q&A to transcript?
    build_prompt: Callable[[str, list[str], str], tuple[str, str]]  # (triggering, context, knowledge) -> (system, user)
    category_of: Callable[[str], str]                # UI card tag

MODE_CONFIG: dict[str, ModeConfig] = {
    "interview": ModeConfig(...),   # existing behavior, relocated unchanged
    "sales":     ModeConfig(...),   # reworked: open-ended, sell product
    "discovery": ModeConfig(...),   # new
}
```

The four functions become lookups (`MODE_CONFIG.get(mode)`). Unknown/`off` modes → no suggestion (unchanged). The live pipeline, cooldown, WebSocket flow, and interview behavior are otherwise untouched.

### Per-mode definitions

**interview** (unchanged): triggers = existing question cues; sections = `experience, skills, about_me, achievements, free_text`; persist_qa = True; prompt = existing interview system/user text; category = existing logic.

**sales** (reworked):
- triggers: `how much, price, cost, pricing, does it, can it, what about, compare, vs, competitor, not sure, too expensive, why should, worth it, discount, trial`
- sections: `product, pricing, objections, case_studies, free_text`
- persist_qa: False
- system prompt (essence): "Real-time sales assistant. The salesperson is selling their product/service to a customer. Using ONLY the product knowledge below, give ONE concise, open-ended answer (2–4 sentences) they can say now — answer the customer directly and advance toward closing the sale. Do not invent product facts not in the knowledge; if missing, suggest an honest way to respond."
- category_of: objection vs pricing vs product (keyword-based).

**discovery** (new):
- triggers: questions (`tell me about, have you, what's your experience, how would you, can you, why you`) + cues (`we need, looking for, struggling with, problem is, challenge, budget, timeline, when can, how soon, not sure, concerned, risk`)
- sections: `experience, projects, achievements, case_studies, free_text`
- persist_qa: False
- system prompt (essence): "Real-time discovery-call assistant. An inbound client is in conversation with the user (a freelancer/consultant). Speak AS the user. Using ONLY the user's experience/projects below, give ONE concise, open-ended response (2–4 sentences) that connects their relevant background to what the client just said and moves toward closing the client. Never fabricate experience not in the knowledge."
- category_of: e.g. `fit`, `experience`, `objection`, `next_step`.

**Output length control:** prompts state "2–4 sentences"; the Ollama call adds a token cap (`num_predict`/`max_tokens` ≈ 160) so suggestions stay glanceable.

## Data model changes

- **Migration** (`tests/scratch/migration_assistant_modes.py`, psycopg2 via pooler): drop+recreate the two CHECK constraints:
  - `assistant_profiles.mode` → allow `('interview','sales','discovery')`.
  - `assistant_knowledge.section` → add `'projects'` to the allowed set.
  - Idempotent (drop constraint if exists, re-add).
- **Backend validators** ([app/routes/assistant.py](app/routes/assistant.py)): `VALID_MODES += discovery`; `VALID_SECTIONS += projects`; `ProfileCreate.mode` and `get_active_profile` pattern accept `discovery`; `KnowledgeCreate.section` accepts `projects`.
- **Live** ([app/routes/live.py](app/routes/live.py)): accepted `coach_mode` set includes `discovery`.

## Frontend changes

- `types/assistant.ts`: `AssistantMode` += `'discovery'`; `KnowledgeSection` += `'projects'`; `SECTIONS_BY_MODE.discovery = ['experience','projects','achievements','case_studies','free_text']`; profile `mode` unions += `discovery`.
- `lib/assistant.ts`: mode unions += `discovery`.
- `LiveTranscription.tsx`: mode selector array `['off','interview','sales','discovery']` + labels; "Listening for…" label handles discovery ("conversation cues"). `FloatWindow.tsx`: same label fix.
- `Assistant.tsx`: add a Discovery profile card + create handler (`handleCreateProfile('discovery')`), section list for discovery, label "Discovery"; `projects` section label/placeholder in the knowledge editor.
- Section display labels: add human labels for `projects` ("Projects") wherever section labels are mapped.

## Out of scope (YAGNI)

- CV auto-parse into discovery's `projects` section (discovery profile filled manually for now).
- Changing interview behavior.
- Data-driven/DB-stored prompts (Approach C).
- Persisting discovery/sales Q&A to the transcript (interview-only stays).

## Error handling

- Unknown mode / `off` → no suggestion (existing guard).
- Missing/empty knowledge → prompt still runs; guardrail tells the model to suggest an honest response rather than fabricate.
- Ollama failure/timeout → swallowed (existing behavior); no card pushed.
- All four registry functions tolerate an unknown mode via `MODE_CONFIG.get(mode)` returning None → treated as `off`.

## Testing / verification (container smoke-test pattern; no pytest suite)

- Registry: for each mode, `_triggers` fires on a sample cue, `_build_prompt` returns non-empty (system,user) with the goal text, `_get_knowledge` maps the right sections.
- Endpoints: create a `discovery` profile (200), add a `projects` knowledge section (200), `profiles/active?mode=discovery` returns it; invalid mode/section still 422.
- Migration applied: profiles/knowledge inserts with new values succeed at the DB level.
- Frontend: `npm run build` passes with the new mode/section.
- Smoke test run inside the live `api` container; restart api + workers so coach picks up the registry.

## Success criteria

- A user can create a **discovery** profile with a **projects** section and run a live call in discovery mode.
- Sales suggestions are concise open-ended answers (not 25-word talking points) that advance the sale.
- Discovery suggestions tie the user's experience/projects to the client's cues and push toward closing — grounded only in provided knowledge.
- Interview mode behaves exactly as before.
