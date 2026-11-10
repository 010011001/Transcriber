"""Daily-refreshed coaching technique tips.

Two responsibilities, deliberately split by call path:
  - get_tips()  — fast Redis read used by the LIVE coach path. Never raises,
                  never touches the DB or network. Returns [] on any miss.
  - refresh_all() — the SLOW daily Celery-beat job. Reads NEW rows from the
                  global transcript cache (`url_cache`) since the last run,
                  classifies each into a coaching category and distills technique
                  tips via the HERMES Ollama pool (its own keys + model, NOT the
                  user-facing summary pool), MERGES them into the existing
                  per-category tip pool, and sends a Hermes Telegram report (what
                  was added, or "nothing new today").

Tips are STYLE guidance only — they shape how the assistant phrases answers,
never the facts it states (facts come only from the user's profile). The source
is the GLOBAL `url_cache` table (no user_id; shared transcript cache) — this
never reads any individual user's private transcripts.
"""
import json
import logging
import re

from app.config import settings
from app.services.redis_service import get_redis_client

logger = logging.getLogger(__name__)

VALID_CATEGORIES = ("interview", "sales", "discovery")
TIPS_KEY = "coaching:tips:{category}"
# Watermark: ISO timestamp of the newest url_cache row processed by the last run.
WATERMARK_KEY = "coaching:tips:last_created_at"

MAX_TIPS = 10
_MAX_TRANSCRIPT_CHARS = 16000   # cap distill/classify input to keep heavy calls bounded
_MIN_TRANSCRIPT_CHARS = 40
_MAX_NEW_ROWS_PER_RUN = 25      # bound daily Ollama cost even after a busy day

_DISTILL_SYSTEM = (
    "You are a communication coach. From the transcript of coaching content, "
    "extract the most useful, concrete TECHNIQUE tips for how to PHRASE and "
    "STRUCTURE spoken answers — framing, wording, handling objections, moving a "
    "conversation forward. Output ONLY a numbered list of short imperative tips "
    "(max 12 words each). No preamble, no facts about any company or person, no "
    "explanations — just the techniques."
)

_CLASSIFY_SYSTEM = (
    "You label coaching transcripts. Reply with EXACTLY ONE word from this set: "
    "interview, sales, discovery, none. "
    "Choose 'interview' for job-interview coaching, 'sales' for selling/closing/"
    "objection-handling, 'discovery' for needs-discovery/qualification calls, and "
    "'none' if the transcript is not relevant coaching content. One word only."
)

# Matches "1. tip", "1) tip", "- tip", "* tip"
_LINE_RE = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+(.*\S)\s*$")


# ── Live path: fast Redis read (never raises) ───────────────────────


def get_tips(category: str) -> list:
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


# ── Storage helpers ─────────────────────────────────────────────────


def _read_tips(category: str) -> list:
    """Internal read of stored tips (returns [] on miss/error)."""
    return get_tips(category)


def _merge_tips(existing: list, new: list) -> list:
    """Merge new tips into existing, de-duplicated (case-insensitive), cap MAX_TIPS.

    Existing tips are kept first so accumulated knowledge is never dropped when a
    day adds only a few new tips. Returns the merged list.
    """
    merged = []
    seen = set()
    for tip in list(existing) + list(new):
        t = str(tip).strip()
        if not t:
            continue
        key = t.lower()
        if key in seen:
            continue
        seen.add(key)
        merged.append(t)
    return merged[:MAX_TIPS]


def _store_tips(category: str, tips: list) -> None:
    """Cache tips for a category. Skips empty lists so a failed refresh
    never wipes the previous good tips."""
    if category not in VALID_CATEGORIES or not tips:
        return
    try:
        get_redis_client().set(TIPS_KEY.format(category=category), json.dumps(tips))
    except Exception as e:
        logger.warning(f"[CoachingTips] _store_tips failed: {e}")


def _get_watermark() -> str:
    """Return the ISO timestamp of the newest url_cache row seen last run, or ''."""
    try:
        raw = get_redis_client().get(WATERMARK_KEY)
        if not raw:
            return ""
        return raw.decode() if isinstance(raw, bytes) else str(raw)
    except Exception as e:
        logger.warning(f"[CoachingTips] _get_watermark failed: {e}")
        return ""


def _set_watermark(iso_ts: str) -> None:
    if not iso_ts:
        return
    try:
        get_redis_client().set(WATERMARK_KEY, iso_ts)
    except Exception as e:
        logger.warning(f"[CoachingTips] _set_watermark failed: {e}")


# ── Source: NEW rows from the global url_cache ──────────────────────


def _fetch_new_cache_rows(watermark: str) -> list:
    """Return url_cache rows created after `watermark`, oldest-first, bounded.

    Each row is a dict with at least source_url, transcript, content_type,
    created_at. Returns [] on any error (the run then reports 'nothing new').
    """
    from app.services.supabase_client import get_supabase_client

    try:
        client = get_supabase_client()
        q = (
            client.from_("url_cache")
            .select("source_url, transcript, content_type, created_at")
            .order("created_at", desc=False)
            .limit(_MAX_NEW_ROWS_PER_RUN)
        )
        if watermark:
            q = q.gt("created_at", watermark)
        resp = q.execute()
        return resp.data or []
    except Exception as e:
        logger.error(f"[CoachingTips] failed to fetch url_cache rows: {e}")
        return []


# ── Ollama via the HERMES pool ──────────────────────────────────────
#
# This is a BACKGROUND maintenance job, so it deliberately runs on Hermes's own
# Ollama key pool + model (HERMES_OLLAMA_KEY_*, minimax-m3:cloud) rather than the
# user-facing heavy summary pool (OLLAMA_MODEL / OllamaProcessor). That keeps the
# daily refresh from competing with live user summaries for keys.


def _hermes_chat(system: str, user: str, temperature: float = 0.0, num_predict: int = 256) -> str:
    """One Ollama chat call through Hermes's pool + model. Returns text ('' on failure)."""
    import httpx
    from hermes.config import load_config
    from hermes.key_pool import HermesKeyPool

    from app.services.codex_client import CodexClient, using_codex
    if using_codex():
        response = CodexClient(max_wait=30.0, lane="batch").generate(
            model="hermes", prompt=user, system=system,
            options={"num_predict": num_predict},
        )
        return response["response"]

    cfg = load_config()
    keypool = HermesKeyPool(cfg)
    key = keypool.next_key()
    resp = httpx.post(
        "https://ollama.com/api/chat",
        headers={"Authorization": f"Bearer {key}"},
        json={
            "model": cfg.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "options": {"temperature": temperature, "num_predict": num_predict},
        },
        timeout=cfg.timeout_sec,
    )
    if resp.status_code == 429:
        keypool.report_rate_limited(key)
    resp.raise_for_status()
    return resp.json().get("message", {}).get("content", "") or ""


# ── Classify + distill (background Ollama calls via Hermes pool) ─────


def _classify(transcript_text: str, content_type: str = "") -> str:
    """Pick a coaching category for one transcript via the Hermes Ollama pool.

    Returns one of VALID_CATEGORIES, or '' if not relevant / on failure.
    Uses content_type as a hint but lets the model decide.
    """
    text = (transcript_text or "").strip()
    if len(text) < _MIN_TRANSCRIPT_CHARS:
        return ""
    text = text[:_MAX_TRANSCRIPT_CHARS]
    try:
        hint = f"(content_type hint: {content_type})\n\n" if content_type else ""
        user = f"{hint}Transcript:\n{text}\n\nCategory:"
        # Generous budget so a reasoning-style model still emits the final
        # one-word answer after any internal thinking.
        raw = _hermes_chat(_CLASSIFY_SYSTEM, user, temperature=0.0, num_predict=256)
    except Exception as e:
        logger.warning(f"[CoachingTips] classify failed: {e}")
        return ""
    # Scan for a category keyword anywhere in the output; prefer the LAST mention
    # (closest to the conclusion if the model emits thinking text first).
    lowered = (raw or "").lower()
    found = [w for w in re.findall(r"[a-z]+", lowered) if w in VALID_CATEGORIES]
    return found[-1] if found else ""


def _distill(category: str, transcript_text: str) -> list:
    """One Ollama call (Hermes pool): transcript -> short technique tips. [] on failure."""
    text = (transcript_text or "").strip()
    if len(text) < _MIN_TRANSCRIPT_CHARS:
        return []
    text = text[:_MAX_TRANSCRIPT_CHARS]
    try:
        user = f"Coaching content category: {category}\n\nTranscript:\n{text}\n\nList the technique tips."
        raw = _hermes_chat(_DISTILL_SYSTEM, user, temperature=0.4, num_predict=400)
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


# ── Hermes report ───────────────────────────────────────────────────


def _send_report(summary: dict) -> None:
    """Send the daily coaching-refresh report to the admin via Telegram.

    Always sends: 'nothing new' on a quiet day, or a per-category breakdown of
    what new knowledge was added. Never raises (best-effort, like sentry alerts).
    """
    try:
        import httpx
        from app.services.telegram_service import _api

        new_rows = summary.get("new_rows", 0)
        added = summary.get("added", {})  # {category: count_of_new_tips}
        total_new_tips = sum(added.values()) if added else 0

        if new_rows == 0:
            text = "📚 Coaching refresh — no new knowledge today (no new cached transcripts)."
        elif total_new_tips == 0:
            text = (
                f"📚 Coaching refresh — {new_rows} new transcript(s) scanned, "
                f"but no new technique tips were added (already covered or not relevant)."
            )
        else:
            lines = [
                f"📚 Coaching refresh — added {total_new_tips} new tip(s) "
                f"from {new_rows} new transcript(s):"
            ]
            for cat in VALID_CATEGORIES:
                n = added.get(cat, 0)
                if n:
                    lines.append(f" • {cat}: +{n}")
            skipped = summary.get("uncategorized", 0)
            if skipped:
                lines.append(f" • (skipped {skipped} not-relevant transcript(s))")
            text = "\n".join(lines)

        if not settings.TELEGRAM_BOT_TOKEN or not settings.TELEGRAM_ADMIN_CHAT_ID:
            logger.info(f"[CoachingTips] (telegram not configured) report: {text}")
            return
        httpx.post(
            _api("sendMessage"),
            json={"chat_id": settings.TELEGRAM_ADMIN_CHAT_ID, "text": text},
            timeout=15,
        )
    except Exception as e:
        logger.warning(f"[CoachingTips] _send_report failed: {e}")


# ── Daily refresh pipeline (slow; Celery beat) ──────────────────────


def refresh_all() -> dict:
    """Process NEW url_cache transcripts into coaching tips, then report.

    Steps:
      1. Read url_cache rows created after the stored watermark.
      2. Classify each into a coaching category (Ollama); skip 'none'.
      3. Distill tips, MERGE into the existing per-category pool (dedupe, cap).
      4. Advance the watermark, send a Hermes report.

    Returns a summary dict: {new_rows, added: {cat: n}, uncategorized, watermark}.
    """
    watermark = _get_watermark()
    rows = _fetch_new_cache_rows(watermark)

    summary = {
        "new_rows": len(rows),
        "added": {c: 0 for c in VALID_CATEGORIES},
        "uncategorized": 0,
        "watermark": watermark,
    }

    if not rows:
        logger.info("[CoachingTips] no new url_cache rows since watermark")
        _send_report(summary)
        return summary

    # Accumulate newly-distilled tips per category before merging once at the end.
    new_by_cat = {c: [] for c in VALID_CATEGORIES}
    newest_created_at = watermark

    for row in rows:
        transcript = row.get("transcript") or ""
        content_type = row.get("content_type") or ""
        created_at = row.get("created_at") or ""
        if created_at and created_at > newest_created_at:
            newest_created_at = created_at

        try:
            category = _classify(transcript, content_type)
        except Exception as e:
            logger.warning(f"[CoachingTips] classify crashed: {e}")
            category = ""

        if category not in VALID_CATEGORIES:
            summary["uncategorized"] += 1
            continue

        try:
            tips = _distill(category, transcript)
        except Exception as e:
            logger.warning(f"[CoachingTips] distill crashed for {category}: {e}")
            tips = []
        new_by_cat[category].extend(tips)

    # Merge + store per category; count how many tips are genuinely NEW.
    for cat in VALID_CATEGORIES:
        if not new_by_cat[cat]:
            continue
        existing = _read_tips(cat)
        merged = _merge_tips(existing, new_by_cat[cat])
        added = max(0, len(merged) - len(existing))
        summary["added"][cat] = added
        _store_tips(cat, merged)
        logger.info(
            f"[CoachingTips] {cat}: +{added} new tip(s) "
            f"(existing {len(existing)} -> {len(merged)})"
        )

    # Advance watermark only after a successful pass over the rows.
    if newest_created_at and newest_created_at != watermark:
        _set_watermark(newest_created_at)
        summary["watermark"] = newest_created_at

    _send_report(summary)
    return summary
