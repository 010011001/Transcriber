# AI Assistant Sales & Discovery Modes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans (inline) to implement task-by-task. Steps use checkbox (`- [ ]`) syntax.

**Goal:** Add a `discovery` live-coach mode and rework `sales` to open-ended answers, via a `MODE_CONFIG` registry in `coach_service.py` (interview moved in unchanged).

**Architecture:** A `ModeConfig` dataclass + `MODE_CONFIG` dict define each mode's trigger regex, knowledge sections, Q&A-persistence flag, prompt builder, and category function. The four per-mode functions become registry lookups. Validators, the live mode gate, a DB CHECK migration, and the frontend mode selector/profile manager all gain `discovery` + the new `projects` knowledge section.

**Tech Stack:** FastAPI, Supabase (psycopg2 migration via pooler), Ollama light model, React + TypeScript.

**Verification:** container import/functional smoke tests (`docker compose exec -T api python ...`) + `npm run build`. No pytest suite. Commit per task.

**Spec:** `docs/superpowers/specs/2026-06-16-assistant-sales-discovery-modes-design.md`

---

## File Structure
- `app/services/coach_service.py` — MODE_CONFIG registry + sales rework + discovery (main change).
- `app/routes/assistant.py` — VALID_MODES, VALID_SECTIONS, Pydantic Literals, `profiles/active` pattern.
- `app/routes/live.py` — accept `discovery` coach_mode.
- `tests/scratch/migration_assistant_modes.py` — relax `mode` + `section` CHECK constraints.
- `frontend/src/types/assistant.ts` — `AssistantMode`, `KnowledgeSection`, `SECTIONS_BY_MODE`, profile mode unions.
- `frontend/src/lib/assistant.ts` — mode unions.
- `frontend/src/pages/LiveTranscription.tsx` — mode selector + "Listening for…" label.
- `frontend/src/pages/FloatWindow.tsx` — "Listening for…" label.
- `frontend/src/pages/Assistant.tsx` — discovery profile card, section lists, `projects` label.

---

## PHASE 1 — Backend

### Task 1: DB migration — relax CHECK constraints

**Files:** Create `tests/scratch/migration_assistant_modes.py`

- [ ] **Step 1:** Write migration (reuses the proven pooler-connect pattern). It drops & recreates the `mode` and `section` CHECK constraints. Discover the existing constraint names first via `information_schema`, drop by name, then add named constraints with the expanded value sets.

```python
"""Migration: allow assistant 'discovery' mode + 'projects' knowledge section."""
import os, re, psycopg2
db_url = os.getenv("SUPABASE_DB_URL")
if not db_url: raise SystemExit("SUPABASE_DB_URL not set")
m = re.match(r"^\w+://(.*)$", db_url, re.S); body = m.group(1)
userinfo, hostpart = body.rsplit("@", 1); user, password = userinfo.split(":", 1)
hostport, _, dbpart = hostpart.partition("/"); host, port = (hostport.rsplit(":", 1) + ["5432"])[:2]
dbname = (dbpart.split("?", 1)[0] or "postgres")
ref = re.sub(r"https?://", "", os.getenv("SUPABASE_URL", "")).split(".")[0]
if ref and user == "postgres" and "pooler.supabase.com" in host: user = f"postgres.{ref}"
conn = psycopg2.connect(user=user, password=password, host=host, port=port, dbname=dbname, sslmode="require")
try:
    with conn.cursor() as cur:
        # Drop any existing CHECK constraints on the target columns, then re-add expanded ones.
        for table, col in (("assistant_profiles", "mode"), ("assistant_knowledge", "section")):
            cur.execute("""
                SELECT con.conname FROM pg_constraint con
                JOIN pg_class rel ON rel.oid = con.conrelid
                JOIN pg_namespace ns ON ns.oid = rel.relnamespace
                WHERE ns.nspname='public' AND rel.relname=%s AND con.contype='c'
                  AND pg_get_constraintdef(con.oid) ILIKE %s
            """, (table, f"%{col}%"))
            for (name,) in cur.fetchall():
                cur.execute(f'ALTER TABLE public.{table} DROP CONSTRAINT IF EXISTS "{name}";')
                print(f"dropped {table}.{name}")
        cur.execute("""ALTER TABLE public.assistant_profiles ADD CONSTRAINT assistant_profiles_mode_check
                       CHECK (mode IN ('interview','sales','discovery'));""")
        cur.execute("""ALTER TABLE public.assistant_knowledge ADD CONSTRAINT assistant_knowledge_section_check
                       CHECK (section IN ('experience','skills','about_me','achievements',
                              'product','pricing','objections','case_studies','projects','free_text'));""")
        conn.commit()
        print("constraints updated ✅")
finally:
    conn.close()
```

- [ ] **Step 2:** Run it. `docker compose exec -T api pip install --quiet psycopg2-binary; docker compose exec -T api python < tests/scratch/migration_assistant_modes.py`
Expected: `constraints updated ✅`
- [ ] **Step 3:** Verify a `discovery`/`projects` insert is allowed at DB level (and rolls back):
```
docker compose exec -T api python -c "
from app.services.supabase_client import get_supabase_client
sb=get_supabase_client()
import uuid
# expect no CHECK error (FK on user_id may error — that's fine, means CHECK passed)
try:
    sb.table('assistant_profiles').insert({'user_id':str(uuid.uuid4()),'mode':'discovery','name':'x'}).execute()
    print('insert path reached (CHECK ok)')
except Exception as e:
    print('err:', str(e)[:120])
"
```
Expected: either success or a foreign-key error — NOT a `mode_check` violation.
- [ ] **Step 4:** (tests/scratch is gitignored — no commit needed for the script.)

### Task 2: MODE_CONFIG registry + sales rework + discovery in coach_service.py

**Files:** Modify `app/services/coach_service.py`

- [ ] **Step 1:** Add the discovery trigger regex after `_SALES_OBJECTION_RE` (around line 139):

```python
# Discovery: questions about the user + conversational selling cues
_DISCOVERY_RE = re.compile(
    r"\?$"
    r"|\b(tell me about|have you|what's your experience|how would you|can you|why you|"
    r"what do you|do you have|walk me through|"            # questions
    r"we need|looking for|struggling with|problem is|the issue|challenge|"  # needs/pain
    r"budget|timeline|when can|how soon|how much|rate|"     # budget/timeline
    r"not sure|concerned|concern|risk|worried|hesitant)",   # doubt
    re.IGNORECASE,
)
```

- [ ] **Step 2:** Replace the per-mode prompt body in `_build_prompt` with three named builders + keep `_build_prompt` as a dispatcher. Replace the whole `_build_prompt` function (lines 156-196) with:

```python
def _interview_prompt(triggering: str, context_text: str, knowledge: str) -> tuple[str, str]:
    system = (
        "You are helping a job candidate respond to interview questions in real "
        "time. Given the interviewer's question and the candidate's background, "
        "write a SHORT first-person answer (2-3 sentences max, ~40-50 words) the "
        "candidate can read aloud naturally. Use SPECIFIC details from their "
        "background (companies, technologies, metrics, achievements) when relevant "
        "to the question — don't be generic. Sound natural and conversational, not "
        "like a resume. Respond with ONLY the answer text, no preamble, no quotation marks."
    )
    user = f"Recent conversation:\n{context_text}\n\nThe interviewer just asked: \"{triggering}\"\n"
    if knowledge:
        user += f"\nCandidate's background:\n{knowledge}\n"
    user += "\nWrite the candidate's answer to this question."
    return system, user


def _sales_prompt(triggering: str, context_text: str, knowledge: str) -> tuple[str, str]:
    system = (
        "You are a real-time sales assistant. The user is a salesperson selling their "
        "product/service to a customer. Using ONLY the product knowledge provided, write "
        "ONE concise, open-ended answer (2-4 sentences) the salesperson can say right now: "
        "directly answer the customer AND advance toward closing the sale. Speak as the "
        "salesperson, naturally. Do NOT invent product facts, prices, or features that are "
        "not in the knowledge — if a detail is missing, suggest an honest way to respond or "
        "to follow up. Respond with ONLY the answer text, no preamble, no quotation marks."
    )
    user = f"Recent conversation:\n{context_text}\n\nThe customer just said: \"{triggering}\"\n"
    if knowledge:
        user += f"\nProduct / sales knowledge:\n{knowledge}\n"
    user += "\nWrite the salesperson's answer that addresses this and moves toward the sale."
    return system, user


def _discovery_prompt(triggering: str, context_text: str, knowledge: str) -> tuple[str, str]:
    system = (
        "You are a real-time discovery-call assistant. An inbound client is in a two-way "
        "conversation with the user (a freelancer/consultant) who wants to win the work. "
        "Speak AS the user. Using ONLY the user's experience and projects provided, write ONE "
        "concise, open-ended response (2-4 sentences) that connects the user's most relevant "
        "experience/project to what the client just said and moves toward closing the client "
        "(e.g. proposing a next step when natural). Sound confident and consultative, not like "
        "a resume. NEVER fabricate experience, clients, or results not in the knowledge — if "
        "something is missing, steer to what the user genuinely offers. Respond with ONLY the "
        "response text, no preamble, no quotation marks."
    )
    user = f"Recent conversation:\n{context_text}\n\nThe client just said: \"{triggering}\"\n"
    if knowledge:
        user += f"\nThe user's experience & projects:\n{knowledge}\n"
    user += "\nWrite the user's response that sells their fit and moves toward closing the client."
    return system, user


def _build_prompt(triggering_segment: str, context_segments: list[str], mode: str, knowledge: str = "") -> tuple[str, str]:
    """Dispatch to the mode's prompt builder via MODE_CONFIG."""
    context_text = " ".join(context_segments) if context_segments else triggering_segment
    cfg = MODE_CONFIG.get(mode)
    if not cfg:
        return "", ""
    return cfg.build_prompt(triggering_segment, context_text, knowledge)
```

- [ ] **Step 3:** Replace `_triggers`, `_category_for`, and `_get_knowledge` with registry-driven versions, and add category helpers + the registry. Replace `_triggers` (lines 142-151):

```python
def _triggers(text: str, mode: str) -> bool:
    """Return True if text contains a trigger for the given mode."""
    if not text or not text.strip():
        return False
    cfg = MODE_CONFIG.get(mode)
    if not cfg:
        return False
    return bool(cfg.trigger_re.search(text.strip()))
```

Replace `_category_for` (lines 199-206):

```python
def _interview_category(text: str) -> str:
    return "suggested_answer"

def _sales_category(text: str) -> str:
    return "objection" if _SALES_OBJECTION_RE.search(text or "") else "talking_point"

_DISCOVERY_NEXTSTEP_RE = re.compile(r"\b(budget|timeline|when can|how soon|price|rate|cost)\b", re.IGNORECASE)
_DISCOVERY_DOUBT_RE = re.compile(r"\b(not sure|concerned|concern|risk|worried|hesitant|why you)\b", re.IGNORECASE)

def _discovery_category(text: str) -> str:
    t = text or ""
    if _DISCOVERY_DOUBT_RE.search(t):
        return "objection"
    if _DISCOVERY_NEXTSTEP_RE.search(t):
        return "next_step"
    return "suggested_response"

def _category_for(mode: str, text: str) -> str:
    cfg = MODE_CONFIG.get(mode)
    return cfg.category_of(text) if cfg else "suggestion"
```

Replace `_get_knowledge` section map (lines 274-278) so it reads from the registry:

```python
    cfg = MODE_CONFIG.get(mode)
    sections = cfg.sections if cfg else []
    if not sections:
        return ""
```

- [ ] **Step 4:** Add the dataclass + registry. Insert near the top after imports (after line 24):

```python
from dataclasses import dataclass
from typing import Callable

@dataclass
class ModeConfig:
    trigger_re: "re.Pattern"
    sections: list
    persist_qa: bool
    build_prompt: Callable[[str, str, str], tuple]
    category_of: Callable[[str], str]
```

And define `MODE_CONFIG` AFTER all the regexes and builder functions are defined (place it just above `maybe_send_coach_suggestion`, ~line 305):

```python
MODE_CONFIG = {
    "interview": ModeConfig(
        trigger_re=_INTERVIEW_QUESTION_RE,
        sections=["experience", "skills", "about_me", "achievements", "free_text"],
        persist_qa=True,
        build_prompt=_interview_prompt,
        category_of=_interview_category,
    ),
    "sales": ModeConfig(
        trigger_re=_SALES_OBJECTION_RE,
        sections=["product", "pricing", "objections", "case_studies", "free_text"],
        persist_qa=False,
        build_prompt=_sales_prompt,
        category_of=_sales_category,
    ),
    "discovery": ModeConfig(
        trigger_re=_DISCOVERY_RE,
        sections=["experience", "projects", "achievements", "case_studies", "free_text"],
        persist_qa=False,
        build_prompt=_discovery_prompt,
        category_of=_discovery_category,
    ),
}
```

- [ ] **Step 5:** Make Q&A persistence registry-driven. In `maybe_send_coach_suggestion`, replace `if mode == "interview":` (line 379) with:

```python
        if MODE_CONFIG.get(mode) and MODE_CONFIG[mode].persist_qa:
```

- [ ] **Step 6:** Bump the token budget so 2-4 sentence answers aren't truncated. In `_call_ollama_sync` change `"num_predict": 120` (line 237) to `"num_predict": 160`.

- [ ] **Step 7:** Verify the registry works for all three modes:
```
docker compose exec -T api python -c "
from app.services import coach_service as c
for m in ('interview','sales','discovery'):
    assert c._triggers('what is your experience with this?', m), ('trigger', m)
    s,u=c._build_prompt('how much does it cost?', ['hi'], m, 'KB')
    assert s and u and 'KB' in u, ('prompt', m)
    cfg=c.MODE_CONFIG[m]; assert cfg.sections, m
    print(m, '->', c._category_for(m,'i am concerned about budget'), '| sections', cfg.sections)
print('registry ok ✅')
"
```
Expected: prints a line per mode + `registry ok ✅`.

- [ ] **Step 8:** Commit. `git add app/services/coach_service.py && git commit -m "feat(assistant): MODE_CONFIG registry; rework sales open-ended; add discovery mode"`

### Task 3: Validators + live mode gate

**Files:** Modify `app/routes/assistant.py`, `app/routes/live.py`

- [ ] **Step 1:** In `assistant.py`: `VALID_MODES = ("interview", "sales", "discovery")`; append `"projects"` to `VALID_SECTIONS`.
- [ ] **Step 2:** In `assistant.py`: `ProfileCreate.mode: Literal["interview", "sales", "discovery"]`; `KnowledgeCreate.section` Literal add `"projects"`; `get_active_profile` query pattern `^(interview|sales|discovery)$`.
- [ ] **Step 3:** In `live.py` line 89: `if raw_mode in ("interview", "sales", "discovery"):`; line 154 `if coach_mode in ("interview", "sales", "discovery"):`.
- [ ] **Step 4:** Verify + restart:
```
docker compose restart api worker-1 worker-2 worker-3 worker-4 worker-5 worker-6 worker-7 worker-8 >/dev/null 2>&1; sleep 6
docker compose exec -T api python -c "import app.main; from app.routes.assistant import VALID_MODES, VALID_SECTIONS; print(VALID_MODES, 'projects' in VALID_SECTIONS, '✅')"
```
Expected: `('interview', 'sales', 'discovery') True ✅`
- [ ] **Step 5:** Commit. `git add app/routes/assistant.py app/routes/live.py && git commit -m "feat(assistant): accept discovery mode + projects section (validators, live gate)"`

---

## PHASE 2 — Frontend

### Task 4: Types + section map

**Files:** Modify `frontend/src/types/assistant.ts`, `frontend/src/lib/assistant.ts`

- [ ] **Step 1:** `assistant.ts` types: `AssistantMode = 'off' | 'interview' | 'sales' | 'discovery'`; add `'projects'` to `KnowledgeSection`; add to `SECTIONS_BY_MODE` (widen the key type to include discovery): `discovery: ['experience','projects','achievements','case_studies','free_text']`; update any `mode: 'interview' | 'sales'` union in this file to include `'discovery'`.
- [ ] **Step 2:** `lib/assistant.ts`: update both `mode: 'interview' | 'sales'` unions (lines ~19, ~74) to include `'discovery'`.
- [ ] **Step 3:** Add a human label for `projects` wherever section labels are defined (search `case_studies` label in `assistant.ts`/`Assistant.tsx` and add `projects: 'Projects'` alongside).
- [ ] **Step 4:** (built later with the page; type-check happens in Task 6 build.)

### Task 5: Live mode selector + profile manager

**Files:** Modify `frontend/src/pages/LiveTranscription.tsx`, `frontend/src/pages/FloatWindow.tsx`, `frontend/src/pages/Assistant.tsx`

- [ ] **Step 1:** `LiveTranscription.tsx` line ~478: array → `(['off','interview','sales','discovery'] as AssistantMode[])`; label map → add `m === 'discovery' ? 'Discovery'`. Line ~718 "Listening for…" → make label mode-aware: interview → "questions", sales → "objections", discovery → "conversation cues".
- [ ] **Step 2:** `FloatWindow.tsx` line ~195: same "Listening for…" label fix (interview → questions, sales → objections, discovery → conversation cues).
- [ ] **Step 3:** `Assistant.tsx`: add a Discovery profile column/card mirroring the sales one — `handleCreateProfile('discovery')` (name "My Discovery Profile"), `discoveryProfiles = profiles.filter(p => p.mode === 'discovery')`, render its section editor using `SECTIONS_BY_MODE.discovery`. Update `CV_SECTIONS` only if you want CV parse to target discovery (leave as-is per spec — out of scope). Add `'discovery'` to the `handleCreateProfile` param union and any mode-label ternaries.
- [ ] **Step 4:** Commit (after build passes in Task 6).

### Task 6: Build + commit frontend

- [ ] **Step 1:** `cd frontend && npm run build` → expect success (writes to `../static/`).
- [ ] **Step 2:** Confirm served bundle updates (`grep assets static/index.html`).
- [ ] **Step 3:** Commit. `git add frontend/src static/ && git commit -m "feat(assistant-ui): discovery mode + projects section in selector and profile manager"`

---

## Final Verification (smoke test)
- [ ] Backend registry test (Task 2 Step 7) passes for all 3 modes.
- [ ] Create a discovery profile + projects section via API, fetch `profiles/active?mode=discovery` (200, returns profile+knowledge); invalid mode/section → 422.
- [ ] `npm run build` succeeds; new bundle served.
- [ ] Restart api + workers; `docker compose ps` healthy.
- [ ] Interview mode unchanged: `_triggers('tell me about yourself','interview')` True; persist_qa still True only for interview.

---

## Self-Review

**Spec coverage:** 3 modes (Task 2 registry) · sales open-ended rework (Task 2 `_sales_prompt`) · discovery new (Task 2) · projects section (Task 1 migration + Task 3 validators + Task 4 types) · triggers questions+cues (Task 2 `_DISCOVERY_RE`) · anti-hallucination guardrail (Task 2 prompts) · 2-4 sentence + token cap (Task 2 prompts + Step 6) · validators/live gate (Task 3) · frontend selector+profile (Tasks 4-5) · interview unchanged (Task 2 moves it verbatim). All covered.

**Placeholder scan:** none — all code blocks are concrete.

**Type consistency:** `ModeConfig` fields (`trigger_re`, `sections`, `persist_qa`, `build_prompt`, `category_of`) used consistently in registry + `_triggers`/`_build_prompt`/`_category_for`/`_get_knowledge`/persist check. Frontend `AssistantMode`/`KnowledgeSection`/`SECTIONS_BY_MODE` consistent across types, lib, and pages.
