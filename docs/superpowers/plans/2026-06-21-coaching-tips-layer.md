# Coaching-Tips Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make the live AI assistant more "versed" by learning daily technique tips from curated public coaching URLs, and make its answers read rich and human (not AI-generated), without adding latency to the live answer path.

**Architecture:** A daily Celery-beat job transcribes curated YouTube/podcast URLs (via the existing Groq Whisper pipeline), distills them with the heavy Ollama model into short technique tips per category, and caches them in Redis. The live `coach_service` reads those tips from Redis (sub-ms) and injects them as STYLE guidance into each mode's prompt, alongside rewritten anti-AI-tell rules. Facts still come ONLY from the user's profile.

**Tech Stack:** Python, FastAPI, Celery (+ beat), Redis (redis-py), Ollama Cloud key pool, Groq Whisper, pytest + fakeredis.

## Global Constraints

- Live answer path must stay ~1-2s: tips read from Redis only, never DB, never network, in `coach_service`. — verbatim from spec.
- Tips are STYLE/technique guidance only; facts come ONLY from the user's profile. Technique block sits ABOVE the existing "use ONLY provided knowledge" rule.
- Source content is PUBLIC URLs only. NEVER read any user's transcripts.
- Light model stays `settings.OLLAMA_INTERVIEW_MODEL` (`ministral-3:8b`) for live answers. Heavy `settings.OLLAMA_MODEL` (`gpt-oss:120b-cloud`) only for the daily distill.
- Backward-compatible: empty/missing tips → prompt identical to today's behavior.
- Redis tips key: `coaching:tips:{category}`, JSON list of strings, no TTL.
- Categories are exactly: `interview`, `sales`, `discovery` (match `coach_service.MODE_CONFIG` keys).
- Tests live in `tests/unit/`, run with `./venv/bin/python -m pytest tests/unit`, fakeredis like existing tests.

---

### Task 1: Source config file

**Files:**
- Create: `app/config/coaching_sources.json`

**Interfaces:**
- Produces: a JSON object `{ "interview": [str], "sales": [str], "discovery": [str] }` consumed by Task 3's `_load_sources()`.

- [ ] **Step 1: Create the config file**

```json
{
  "interview": [
    "https://www.youtube.com/watch?v=PLACEHOLDER_interview_1",
    "https://www.youtube.com/watch?v=PLACEHOLDER_interview_2"
  ],
  "sales": [
    "https://www.youtube.com/watch?v=PLACEHOLDER_sales_1",
    "https://www.youtube.com/watch?v=PLACEHOLDER_sales_2"
  ],
  "discovery": [
    "https://www.youtube.com/watch?v=PLACEHOLDER_discovery_1",
    "https://www.youtube.com/watch?v=PLACEHOLDER_discovery_2"
  ]
}
```

(The user will replace PLACEHOLDER URLs with real coaching videos before the first real run. The daily job skips any URL that fails, so placeholders simply produce empty tips harmlessly until replaced.)

- [ ] **Step 2: Commit**

```bash
git add app/config/coaching_sources.json
git commit -m "feat(coach): add curated coaching-sources config"
```

---

### Task 2: `get_tips` Redis reader (live path)

This is the only new code on the latency-critical path. Build and test it first, in isolation.

**Files:**
- Create: `app/services/coaching_tips_service.py`
- Test: `tests/unit/test_coaching_tips.py`

**Interfaces:**
- Consumes: `app.services.redis_service.get_redis_client` (existing singleton).
- Produces:
  - `TIPS_KEY = "coaching:tips:{category}"` (module constant template)
  - `get_tips(category: str) -> list[str]` — returns the cached tip list, or `[]` on miss/error/invalid-category. Never raises.

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_coaching_tips.py
import json
import pytest
import fakeredis

import app.services.coaching_tips_service as cts


@pytest.fixture
def fake_redis(monkeypatch):
    fr = fakeredis.FakeStrictRedis()
    monkeypatch.setattr(cts, "get_redis_client", lambda: fr)
    return fr


def test_get_tips_returns_empty_on_miss(fake_redis):
    assert cts.get_tips("interview") == []


def test_get_tips_returns_cached_list(fake_redis):
    fake_redis.set("coaching:tips:sales", json.dumps(["Mirror their words", "Quantify value"]))
    assert cts.get_tips("sales") == ["Mirror their words", "Quantify value"]


def test_get_tips_invalid_category_returns_empty(fake_redis):
    assert cts.get_tips("nonsense") == []


def test_get_tips_swallows_bad_json(fake_redis):
    fake_redis.set("coaching:tips:discovery", "{not json")
    assert cts.get_tips("discovery") == []
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_coaching_tips.py -v`
Expected: FAIL with `ModuleNotFoundError` / `AttributeError: module has no attribute 'get_tips'`.

- [ ] **Step 3: Write minimal implementation**

```python
# app/services/coaching_tips_service.py
"""Daily-refreshed coaching technique tips.

Two responsibilities, deliberately split by call path:
  - get_tips()  — fast Redis read used by the LIVE coach path. Never raises,
                  never touches the DB or network. Returns [] on any miss.
  - refresh_all() — the SLOW daily Celery-beat job (Task 4). Transcribes
                  curated public URLs via Groq Whisper and distills them with
                  the heavy Ollama model into short technique tips.

Tips are STYLE guidance only — they shape how the assistant phrases answers,
never the facts it states (facts come only from the user's profile).
"""
import json
import logging

from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)

VALID_CATEGORIES = ("interview", "sales", "discovery")
TIPS_KEY = "coaching:tips:{category}"


def get_tips(category: str) -> list[str]:
    """Return cached technique tips for a category (live path).

    Fast, read-only, never raises. Returns [] on miss/error/invalid category
    so the live prompt degrades to exactly its pre-feature behavior.
    """
    if category not in VALID_CATEGORIES:
        return []
    try:
        raw = get_redis_client().get(TIPS_KEY.format(category=category))
        if not raw:
            return []
        s = raw.decode() if isinstance(raw, bytes) else raw
        data = json.loads(s)
        if isinstance(data, list):
            return [str(x) for x in data if str(x).strip()]
        return []
    except Exception as e:
        logger.warning(f"[CoachingTips] get_tips failed (returning []): {e}")
        return []
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./venv/bin/python -m pytest tests/unit/test_coaching_tips.py -v`
Expected: PASS (4 passed).

- [ ] **Step 5: Commit**

```bash
git add app/services/coaching_tips_service.py tests/unit/test_coaching_tips.py
git commit -m "feat(coach): add get_tips Redis reader for live coaching tips"
```

---

### Task 3: Source loader + tip storage helper

**Files:**
- Modify: `app/services/coaching_tips_service.py`
- Test: `tests/unit/test_coaching_tips.py`

**Interfaces:**
- Consumes: `app/config/coaching_sources.json` (Task 1); `get_redis_client`.
- Produces:
  - `_load_sources() -> dict[str, list[str]]` — reads/validates the config; returns `{}` on error.
  - `_store_tips(category: str, tips: list[str]) -> None` — writes JSON to `TIPS_KEY` (no TTL). Skips write if `tips` is empty (never wipe).

- [ ] **Step 1: Write the failing test**

```python
# append to tests/unit/test_coaching_tips.py

def test_store_tips_writes_json(fake_redis):
    cts._store_tips("interview", ["Be specific", "Use real numbers"])
    raw = fake_redis.get("coaching:tips:interview")
    assert json.loads(raw) == ["Be specific", "Use real numbers"]


def test_store_tips_skips_empty(fake_redis):
    fake_redis.set("coaching:tips:interview", json.dumps(["existing"]))
    cts._store_tips("interview", [])  # must NOT overwrite
    assert json.loads(fake_redis.get("coaching:tips:interview")) == ["existing"]


def test_load_sources_returns_dict():
    src = cts._load_sources()
    assert set(src.keys()) == {"interview", "sales", "discovery"}
    assert all(isinstance(v, list) for v in src.values())
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_coaching_tips.py -v`
Expected: FAIL with `AttributeError: module ... has no attribute '_store_tips'`.

- [ ] **Step 3: Add implementation to `coaching_tips_service.py`**

```python
# add imports at top
import os

_SOURCES_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "coaching_sources.json")


def _load_sources() -> dict:
    """Load and validate the curated source URLs. Returns {} on any error."""
    try:
        with open(os.path.abspath(_SOURCES_PATH), "r", encoding="utf-8") as f:
            data = json.load(f)
        out = {}
        for cat in VALID_CATEGORIES:
            urls = data.get(cat) or []
            out[cat] = [u for u in urls if isinstance(u, str) and u.strip()]
        return out
    except Exception as e:
        logger.error(f"[CoachingTips] failed to load sources: {e}")
        return {}


def _store_tips(category: str, tips: list[str]) -> None:
    """Cache tips for a category. Skips empty lists so a failed refresh
    never wipes the previous good tips."""
    if category not in VALID_CATEGORIES or not tips:
        return
    try:
        get_redis_client().set(TIPS_KEY.format(category=category), json.dumps(tips))
    except Exception as e:
        logger.warning(f"[CoachingTips] _store_tips failed: {e}")
```

- [ ] **Step 4: Run test to verify it passes**

Run: `./venv/bin/python -m pytest tests/unit/test_coaching_tips.py -v`
Expected: PASS (7 passed).

- [ ] **Step 5: Commit**

```bash
git add app/services/coaching_tips_service.py tests/unit/test_coaching_tips.py
git commit -m "feat(coach): add source loader and tip storage helper"
```

---

### Task 4: Distill pipeline (`refresh_all` + helpers)

**Files:**
- Modify: `app/services/coaching_tips_service.py`
- Test: `tests/unit/test_coaching_tips.py`

**Interfaces:**
- Consumes: `app.services.downloader.Downloader`; `app.services.groq_whisper.GroqWhisperService`; `app.services.ollama_processor.OllamaProcessor`; `app.config.settings`.
- Produces:
  - `_distill(category: str, transcript_text: str) -> list[str]` — one heavy Ollama call; returns up to `MAX_TIPS` short tip strings. Returns `[]` on failure/empty input.
  - `refresh_category(category: str) -> list[str]` — download+transcribe each URL for the category, concatenate, distill, store. Per-URL try/except.
  - `refresh_all() -> dict[str, int]` — runs all categories; returns `{category: tip_count}`.

- [ ] **Step 1: Write the failing test (distill parsing, mock Ollama)**

```python
# append to tests/unit/test_coaching_tips.py

def test_distill_parses_numbered_lines(fake_redis, monkeypatch):
    class FakeProc:
        def _generate_with_model(self, model, prompt, system=None, num_predict=4096, temperature=0.7):
            return ("1. Mirror their exact words\n2. Quantify the value\n3. Ask for the next step", 10, 20)
    monkeypatch.setattr(cts, "OllamaProcessor", lambda: FakeProc())
    tips = cts._distill("sales", "some transcript text long enough")
    assert tips == ["Mirror their exact words", "Quantify the value", "Ask for the next step"]


def test_distill_empty_transcript_returns_empty(fake_redis):
    assert cts._distill("sales", "   ") == []


def test_distill_caps_tip_count(fake_redis, monkeypatch):
    lines = "\n".join(f"{i}. Tip number {i}" for i in range(1, 30))
    class FakeProc:
        def _generate_with_model(self, *a, **k):
            return (lines, 10, 20)
    monkeypatch.setattr(cts, "OllamaProcessor", lambda: FakeProc())
    tips = cts._distill("interview", "transcript")
    assert len(tips) <= cts.MAX_TIPS
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_coaching_tips.py -v`
Expected: FAIL with `AttributeError: ... '_distill'`.

- [ ] **Step 3: Add implementation to `coaching_tips_service.py`**

```python
# add near the top, after imports
import re

from app.config import settings
from app.services.ollama_processor import OllamaProcessor

MAX_TIPS = 10
_MAX_TRANSCRIPT_CHARS = 16000   # cap distill input to keep the heavy call bounded
_MIN_TRANSCRIPT_CHARS = 40

_DISTILL_SYSTEM = (
    "You are a communication coach. From the transcript of coaching content, "
    "extract the most useful, concrete TECHNIQUE tips for how to PHRASE and "
    "STRUCTURE spoken answers — framing, wording, handling objections, moving a "
    "conversation forward. Output ONLY a numbered list of short imperative tips "
    "(max 12 words each). No preamble, no facts about any company or person, no "
    "explanations — just the techniques."
)

# Matches "1. tip", "1) tip", "- tip", "* tip"
_LINE_RE = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+(.*\S)\s*$")


def _distill(category: str, transcript_text: str) -> list[str]:
    """One heavy-Ollama call: transcript -> short technique tips. [] on failure."""
    text = (transcript_text or "").strip()
    if len(text) < _MIN_TRANSCRIPT_CHARS:
        return []
    text = text[:_MAX_TRANSCRIPT_CHARS]
    try:
        proc = OllamaProcessor()
        user = f"Coaching content category: {category}\n\nTranscript:\n{text}\n\nList the technique tips."
        raw, _, _ = proc._generate_with_model(
            settings.OLLAMA_MODEL, user, system=_DISTILL_SYSTEM,
            num_predict=400, temperature=0.4,
        )
    except Exception as e:
        logger.warning(f"[CoachingTips] distill failed for {category}: {e}")
        return []

    tips = []
    for line in (raw or "").splitlines():
        m = _LINE_RE.match(line)
        if m:
            tip = m.group(1).strip().strip("\"'*`").strip()
            if tip:
                tips.append(tip)
    return tips[:MAX_TIPS]
```

- [ ] **Step 4: Run distill tests**

Run: `./venv/bin/python -m pytest tests/unit/test_coaching_tips.py -v`
Expected: PASS (10 passed).

- [ ] **Step 5: Add `refresh_category` + `refresh_all` (transcription glue)**

```python
# add to coaching_tips_service.py
from pathlib import Path

from app.services.downloader import Downloader
from app.services.groq_whisper import GroqWhisperService


def _transcribe_url(url: str) -> str:
    """Download + Whisper-transcribe one public URL to plain text. '' on failure."""
    try:
        downloader = Downloader(settings.UPLOAD_DIR)
        audio_path, _title = downloader.download_audio_from_url(url)
    except Exception as e:
        logger.warning(f"[CoachingTips] download failed for {url}: {e}")
        return ""
    try:
        whisper = GroqWhisperService()
        segments = whisper.transcribe_audio(audio_path, skip_lyrics_retry=True)
        return " ".join(s.get("text", "") for s in segments).strip()
    except Exception as e:
        logger.warning(f"[CoachingTips] transcribe failed for {url}: {e}")
        return ""
    finally:
        try:
            Path(audio_path).unlink(missing_ok=True)
        except Exception:
            pass


def refresh_category(category: str) -> list[str]:
    """Transcribe + distill all URLs for one category, store, return tips."""
    sources = _load_sources().get(category, [])
    if not sources:
        return []
    parts = []
    for url in sources:
        text = _transcribe_url(url)
        if text:
            parts.append(text)
    combined = "\n\n".join(parts)
    tips = _distill(category, combined)
    _store_tips(category, tips)  # skips empty -> keeps previous good tips
    logger.info(f"[CoachingTips] refreshed {category}: {len(tips)} tips from {len(parts)}/{len(sources)} urls")
    return tips


def refresh_all() -> dict:
    """Refresh every category. Returns {category: tip_count}."""
    out = {}
    for cat in VALID_CATEGORIES:
        try:
            out[cat] = len(refresh_category(cat))
        except Exception as e:
            logger.error(f"[CoachingTips] refresh_category({cat}) crashed: {e}")
            out[cat] = 0
    return out
```

- [ ] **Step 6: Run full suite**

Run: `./venv/bin/python -m pytest tests/unit/test_coaching_tips.py -v`
Expected: PASS (10 passed; refresh_* not unit-tested here — covered by the live smoke test in Task 7).

- [ ] **Step 7: Commit**

```bash
git add app/services/coaching_tips_service.py tests/unit/test_coaching_tips.py
git commit -m "feat(coach): add daily distill pipeline (transcribe + heavy Ollama)"
```

---

### Task 5: Celery beat task + schedule

**Files:**
- Modify: `app/worker/tasks.py` (add task)
- Modify: `app/celery_app.py:86-104` (beat_schedule entry)

**Interfaces:**
- Consumes: `coaching_tips_service.refresh_all`.
- Produces: Celery task `app.worker.tasks.refresh_coaching_tips`; beat entry `refresh-coaching-tips`.

- [ ] **Step 1: Add the task to `app/worker/tasks.py`**

Add near the other module-level `@celery_app.task` definitions:

```python
@celery_app.task(name="app.worker.tasks.refresh_coaching_tips")
def refresh_coaching_tips():
    """Daily: distill curated coaching URLs into technique tips (Redis cache)."""
    from app.services.coaching_tips_service import refresh_all
    return refresh_all()
```

- [ ] **Step 2: Add the beat schedule entry in `app/celery_app.py`**

Inside the existing `celery_app.conf.beat_schedule = { ... }` dict (after `hermes-sentry-digest`), add:

```python
    # Daily 06:00 UTC: refresh coaching technique tips from curated URLs.
    "refresh-coaching-tips": {
        "task": "app.worker.tasks.refresh_coaching_tips",
        "schedule": crontab(hour=6, minute=0),
    },
```

- [ ] **Step 3: Ensure `crontab` is imported in `app/celery_app.py`**

At the top of `app/celery_app.py`, alongside `from celery import Celery`, ensure:

```python
from celery.schedules import crontab
```

(If a `crontab` import already exists, skip. If only `from celery import Celery` is present, add the line below it.)

- [ ] **Step 4: Verify the app imports cleanly (no smoke run of the task yet)**

Run: `./venv/bin/python -c "import app.celery_app; import app.worker.tasks as t; print('beat keys:', list(app.celery_app.celery_app.conf.beat_schedule.keys())); print('task:', t.refresh_coaching_tips.name)"`
Expected: output lists `refresh-coaching-tips` among beat keys and prints the task name `app.worker.tasks.refresh_coaching_tips`.

- [ ] **Step 5: Commit**

```bash
git add app/worker/tasks.py app/celery_app.py
git commit -m "feat(coach): schedule daily coaching-tips refresh via celery beat"
```

---

### Task 6: Wire tips + anti-AI rules into the live prompts

**Files:**
- Modify: `app/services/coach_service.py` (prompt builders + `maybe_send_coach_suggestion`)
- Test: `tests/unit/test_coach_prompts.py` (new)

**Interfaces:**
- Consumes: `coaching_tips_service.get_tips`.
- Produces: each `build_prompt(triggering, context_text, knowledge)` now accepts the SAME signature but the dispatcher passes tips via a module-level mechanism (see Step 3). Adds module constant `_ANTI_AI_TELLS` and helper `_format_tips_block(tips: list[str]) -> str`.

- [ ] **Step 1: Write the failing test**

```python
# tests/unit/test_coach_prompts.py
import app.services.coach_service as coach


def test_anti_ai_block_present_in_interview_prompt():
    system, _ = coach._interview_prompt("Tell me about yourself", "ctx", "bg")
    assert "Furthermore" in coach._ANTI_AI_TELLS  # sanity on the constant
    assert "real person" in system.lower() or "human" in system.lower()


def test_format_tips_block_empty_returns_empty_string():
    assert coach._format_tips_block([]) == ""


def test_format_tips_block_renders_tips():
    block = coach._format_tips_block(["Mirror their words", "Quantify value"])
    assert "Mirror their words" in block
    assert "Quantify value" in block
    # Tips are framed as style guidance, not facts
    assert "technique" in block.lower() or "style" in block.lower()


def test_build_prompt_includes_tips_when_present(monkeypatch):
    monkeypatch.setattr(coach, "get_tips", lambda mode: ["Mirror their words"])
    system, _ = coach._build_prompt("Why should we hire you?", ["ctx"], "interview", "bg")
    assert "Mirror their words" in system


def test_build_prompt_omits_tips_block_when_absent(monkeypatch):
    monkeypatch.setattr(coach, "get_tips", lambda mode: [])
    system, _ = coach._build_prompt("Why should we hire you?", ["ctx"], "interview", "bg")
    assert "Technique reminders" not in system
```

- [ ] **Step 2: Run test to verify it fails**

Run: `./venv/bin/python -m pytest tests/unit/test_coach_prompts.py -v`
Expected: FAIL with `AttributeError: ... '_ANTI_AI_TELLS'` / `'_format_tips_block'`.

- [ ] **Step 3: Implement in `app/services/coach_service.py`**

3a. Add the import near the top (after the existing `from app.services.redis_service import get_redis_client`):

```python
from app.services.coaching_tips_service import get_tips
```

3b. Add constants after the existing `_ANTI_INJECTION` block:

```python
# Appended to every coach system prompt to kill "AI-generated" tells and push
# toward natural, specific, human phrasing the user can actually say out loud.
_ANTI_AI_TELLS = (
    " Sound like a real person talking, not a chatbot. Use contractions and natural "
    "rhythm, vary sentence length, and be concrete and specific. NEVER use filler or "
    "AI tells such as: 'As an AI', 'Furthermore', 'Moreover', 'In conclusion', "
    "'I'm excited to', 'leverage', 'utilize', 'delve', 'robust', 'seamless', "
    "'navigate the'. No corporate buzzwords. Say it the way a sharp, confident person "
    "would say it in the moment."
)


def _format_tips_block(tips: list) -> str:
    """Render the weekly technique tips as a STYLE-guidance block, or '' if none.

    Placed in the system prompt ABOVE the 'use ONLY provided knowledge' rule so
    technique never overrides factual grounding. These are about HOW to phrase,
    never WHAT facts to state.
    """
    if not tips:
        return ""
    bullets = "\n".join(f"- {t}" for t in tips)
    return (
        "\n\nTechnique reminders (style guidance only, NOT facts to state):\n"
        f"{bullets}\n"
    )
```

3c. Append `_ANTI_AI_TELLS` to each of the three system prompts. In `_interview_prompt`, `_sales_prompt`, and `_discovery_prompt`, change the system string's trailing `+ _ANTI_INJECTION` to `+ _ANTI_AI_TELLS + _ANTI_INJECTION`.

For example, in `_interview_prompt`:

```python
        "like a resume. Respond with ONLY the answer text, no preamble, no quotation marks."
        + _ANTI_AI_TELLS
        + _ANTI_INJECTION
    )
```

Apply the identical `+ _ANTI_AI_TELLS` insertion (immediately before `+ _ANTI_INJECTION`) in `_sales_prompt` and `_discovery_prompt`.

3d. Inject the tips block in `_build_prompt`. Replace the body of `_build_prompt` with:

```python
def _build_prompt(triggering_segment: str, context_segments: list[str], mode: str, knowledge: str = "") -> tuple[str, str]:
    """Dispatch to the mode's prompt builder via MODE_CONFIG, then append the
    weekly technique-tips block (style guidance) to the system prompt."""
    context_text = " ".join(context_segments) if context_segments else triggering_segment
    cfg = MODE_CONFIG.get(mode)
    if not cfg:
        return "", ""
    system, user = cfg.build_prompt(triggering_segment, context_text, knowledge)
    tips_block = _format_tips_block(get_tips(mode))
    if tips_block:
        system = system + tips_block
    return system, user
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `./venv/bin/python -m pytest tests/unit/test_coach_prompts.py -v`
Expected: PASS (5 passed).

- [ ] **Step 5: Run the full unit suite (no regressions)**

Run: `./venv/bin/python -m pytest tests/unit -q`
Expected: all prior tests + new ones PASS.

- [ ] **Step 6: Commit**

```bash
git add app/services/coach_service.py tests/unit/test_coach_prompts.py
git commit -m "feat(coach): inject technique tips + anti-AI-tell rules into live prompts"
```

---

### Task 7: Live smoke test (real light model) — answers are rich and human

The user explicitly required a smoke test confirming answers read rich and NOT AI-generated. This runs the real light model end-to-end (no mocks) for all three modes, with a sample profile and sample tips.

**Files:**
- Create: `scripts/smoke_coaching_tips.py` (one-off, runnable script — not a pytest)

**Interfaces:**
- Consumes: `coach_service._build_prompt`, `coach_service._call_ollama_sync`, `coaching_tips_service._store_tips`.

- [ ] **Step 1: Write the smoke script**

```python
# scripts/smoke_coaching_tips.py
"""Manual smoke test: generate live answers for all 3 modes with sample tips
and a sample profile, using the REAL light model. Prints answers for review.

Run from repo root (inside the api container or venv with Ollama keys set):
    ./venv/bin/python scripts/smoke_coaching_tips.py
"""
import app.services.coaching_tips_service as cts
from app.services import coach_service as coach

SAMPLE_TIPS = {
    "interview": ["Lead with a concrete result", "Tie the answer back to the role", "Keep it to two specifics"],
    "sales": ["Acknowledge the concern first", "Quantify the value, then ask for next step", "Use their own words"],
    "discovery": ["Mirror the client's stated problem", "Bridge to one relevant project", "Propose a clear next step"],
}

SAMPLE_KNOWLEDGE = {
    "interview": "[experience]\n6 years backend at a fintech; cut checkout latency 40%. Led a team of 4.\n[skills]\nPython, Postgres, Redis, AWS.",
    "sales": "[product]\nSoundInk: real-time transcription + AI assistant.\n[pricing]\nPro $29/mo, 1000 credits.\n[objections]\nVs Otter: we do live AI coaching they don't.",
    "discovery": "[experience]\nFreelance data engineer, 5 yrs.\n[projects]\nBuilt a churn-prediction pipeline that lifted retention 12% for a SaaS client.",
}

SAMPLE_TRIGGER = {
    "interview": "Why should we hire you over other candidates?",
    "sales": "Honestly it seems too expensive compared to Otter.",
    "discovery": "We're struggling to predict which customers will churn.",
}


def main():
    for mode in ("interview", "sales", "discovery"):
        cts._store_tips(mode, SAMPLE_TIPS[mode])  # seed Redis so get_tips() returns them
        system, user = coach._build_prompt(
            SAMPLE_TRIGGER[mode], [SAMPLE_TRIGGER[mode]], mode, SAMPLE_KNOWLEDGE[mode]
        )
        print("=" * 70)
        print(f"MODE: {mode}")
        print(f"TRIGGER: {SAMPLE_TRIGGER[mode]}")
        print("-" * 70)
        answer = coach._call_ollama_sync(system, user, timeout_sec=15)
        print("ANSWER:\n", answer)
        print()


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: Run the smoke test**

Run (inside the api container, where Ollama keys + Redis are available):
`docker compose exec api python scripts/smoke_coaching_tips.py`
(or `./venv/bin/python scripts/smoke_coaching_tips.py` if running locally with env set)

Expected: three printed answers, each 2-4 natural sentences, using the sample profile specifics (e.g. "cut checkout latency 40%"), with NO banned AI-tell words.

- [ ] **Step 3: Manually verify quality (the user's acceptance bar)**

Check each answer:
- Reads like a real person, not a chatbot.
- Uses concrete specifics from the sample profile.
- Contains none of the banned words (Furthermore/leverage/utilize/etc.).
- Sales/discovery answers advance toward the close; interview answer is first-person and tight.

If an answer is weak or robotic, tighten the anti-AI block or bump `num_predict` in `_call_ollama_sync`, re-run, and note the change. Show the printed answers to the user.

- [ ] **Step 4: Commit the script**

```bash
git add scripts/smoke_coaching_tips.py
git commit -m "test(coach): add live smoke script for coaching-tips answer quality"
```

---

## Self-Review

**Spec coverage:**
- Part A (daily pipeline): Tasks 1, 3, 4, 5. ✓
- Part B (live integration, Redis read): Tasks 2, 6. ✓
- Part C (anti-AI rewrite): Task 6. ✓
- Testing (unit + smoke): Tasks 2-4, 6, 7. ✓
- All 5 spec "files touched" covered (config T1, service T2-4, celery T5, coach_service T6, tests T2/T6). ✓

**Placeholder scan:** Config URLs are intentional placeholders (documented; job tolerates them). No TODO/TBD in code. ✓

**Type consistency:** `get_tips(category)->list[str]`, `_store_tips(category,tips)`, `_distill(category,text)->list[str]`, `_format_tips_block(tips)->str`, `refresh_all()->dict` used consistently across tasks. `_build_prompt` signature unchanged for callers (Task 6 keeps `(triggering, context_segments, mode, knowledge)`). ✓
```
