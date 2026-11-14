"""Actually call every external dependency, on a schedule, and see if it answers.

WHY THIS EXISTS
    On 2026-07-15 the provider retired ministral-3:8b. Nobody noticed for
    THIRTEEN DAYS. coach_service caught the error and returned None, so
    Interview / Sales / Discovery simply stopped suggesting anything while
    every dashboard stayed green. A provider retiring a model under you is
    routine; finding out from a customer is not.

    `coaching_model_alive` was added for that one model. This generalises it:
    every model we name in config, and every third-party API we depend on, gets
    called for real on a schedule. Phase 2's swallow() tells us when OUR code
    quietly fails; this tells us when SOMEONE ELSE'S does.

WHAT MAKES A GOOD CANARY HERE
    * It must exercise the thing we actually configured. "api.groq.com responds"
      is nearly worthless; "whisper-large-v3 is still in Groq's model list" is
      the question. Most failures of this class are a CONFIG-VS-REALITY drift,
      not an outage.
    * It must be free or near-free. Probes prefer list/auth endpoints over
      billable inference. The Ollama ones do a 5-token generation because the
      cloud plan is flat-rate, so it costs nothing per call.
    * It must separate PERMANENT from TRANSIENT. A retired model or a revoked
      key is silent, permanent breakage and deserves a page. A 429 or a
      timeout self-heals and must not wake anyone — so transient failures are
      counted, and only a persistent streak escalates.
    * It must never throw. It runs inside a Celery beat task next to real work.

The task writes results to Redis; the Hermes `dependency_canary` check reads
them and decides what to alert on. Same split as the payment reconciler: the
job acts, the check observes.
"""
import logging
import time
from typing import Any, Dict, List

logger = logging.getLogger(__name__)

REDIS_STATE_KEY = "canary:last"
STATE_TTL_SECONDS = 7 * 24 * 3600
HTTP_TIMEOUT = 15.0
# Keep aligned with Dockerfile and requirements.txt. Real downloads invoke this
# executable, so container liveness alone cannot prove downloader readiness.
EXPECTED_YTDLP_VERSION = "2026.10.26"

# Substrings that mean "this will never work again without a change from us",
# as opposed to "try again in a minute".
_PERMANENT_MARKERS = (
    "retired", "not found", "does not exist", "unknown model", "no such model",
    "invalid api key", "unauthorized", "forbidden", "invalid_api_key",
    "authentication", "401", "403", "404",
    # A credential that was never set will not appear on its own. Treating it
    # as transient would delay the alert by three runs for something that is
    # certain — and "alerting was never configured" is exactly what you do not
    # want to discover during an incident.
    "not configured",
)


def _classify(err: str) -> str:
    low = (err or "").lower()
    return "permanent" if any(m in low for m in _PERMANENT_MARKERS) else "transient"


def _ok(name: str, detail: str = "") -> Dict[str, Any]:
    return {"name": name, "ok": True, "detail": detail}


def _fail(name: str, err: str) -> Dict[str, Any]:
    return {"name": name, "ok": False, "kind": _classify(err), "error": str(err)[:220]}


# ── individual probes ──────────────────────────────────────────────────────

def _probe_ytdlp() -> Dict[str, Any]:
    import subprocess
    try:
        result = subprocess.run(["yt-dlp", "--ignore-config", "--version"],
                                capture_output=True, text=True, timeout=10)
        actual = result.stdout.strip()
        if result.returncode != 0:
            return _fail("yt-dlp", "version command failed")
        if actual != EXPECTED_YTDLP_VERSION:
            return {"name": "yt-dlp", "ok": False, "kind": "permanent",
                    "error": f"version mismatch: expected {EXPECTED_YTDLP_VERSION}, running {actual[:50] or 'unknown'}; rebuild images"}
        return _ok("yt-dlp", actual)
    except FileNotFoundError:
        return _fail("yt-dlp", "executable not found; rebuild images")
    except subprocess.TimeoutExpired:
        return _fail("yt-dlp", "version command timed out")
    except OSError:
        return _fail("yt-dlp", "version command unavailable")


def _probe_ollama_models() -> List[Dict[str, Any]]:
    """Every Ollama model we name in config, plus Hermes's own.

    A 5-token generation, not a real prompt — the flat-rate cloud plan makes
    this free, and it is the only way to learn a model is gone (there is no
    reliable list endpoint for cloud models).
    """
    from app.config import settings

    from app.services.codex_client import CodexClient, using_codex
    if using_codex():
        # Check the real worker transport/auth/cooldown without spending plan
        # allowance on one synthetic generation per former Ollama model.
        try:
            status = CodexClient().status()
            if not status["healthy"]:
                return [_fail("codex", "worker authentication, subscription or last inference failed")]
            return [_ok("codex", status["model"])]
        except Exception:
            return [_fail("codex", "worker unavailable")]

    wanted = {
        "ollama:studio": settings.OLLAMA_MODEL,
        "ollama:interview": settings.OLLAMA_INTERVIEW_MODEL,
        "ollama:voice_agent": settings.VOICE_AGENT_MODEL,
    }
    try:  # Hermes reasons with his own model and his own key pool
        from hermes.config import load_config
        wanted["ollama:hermes"] = load_config().model
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[canary] could not read Hermes model config: {e}")

    # Distinct model IDs only — several of these are usually the same string.
    by_model: Dict[str, List[str]] = {}
    for name, model in wanted.items():
        if model:
            by_model.setdefault(model, []).append(name)

    results = []
    for model, names in by_model.items():
        label = "ollama:" + "+".join(n.split(":", 1)[1] for n in names)
        try:
            from app.services.ollama_key_pool import get_ollama_key_pool
            client = get_ollama_key_pool().get_client(max_wait=10.0)
            client.generate(model=model, prompt="ok", options={"num_predict": 5})
            results.append(_ok(label, model))
        except Exception as e:  # noqa: BLE001
            results.append(_fail(label, f"{model}: {e}"))
    return results


def _probe_groq_models() -> Dict[str, Any]:
    """Free model-list call, then assert the IDs we configured are IN it.

    This is the config-vs-reality check: Groq being up tells us nothing if
    whisper-large-v3 has been renamed out from under us.
    """
    from app.config import settings
    import httpx

    # Take a key from the POOL, the way every real call site does. Reading the
    # singular settings.GROQ_API_KEY instead produced a false "not configured"
    # on the very first production run: prod loads GROQ_API_KEY_1..10 and leaves
    # the legacy single key empty. A canary that reports a healthy provider as
    # broken is worse than no canary, so it must authenticate exactly like the
    # code it is vouching for.
    key = ""
    try:
        from app.services.groq_key_pool import GroqKeyPool
        key = GroqKeyPool().acquire_key(max_wait=10.0)
    except Exception as e:  # noqa: BLE001 — fall through to the legacy setting
        logger.debug(f"[canary] groq pool unavailable ({e}); trying legacy key")
    key = key or settings.GROQ_API_KEY
    if not key:
        return _fail("groq", "no Groq key available: pool empty and "
                             "GROQ_API_KEY unset (not configured)")
    try:
        r = httpx.get("https://api.groq.com/openai/v1/models",
                      headers={"Authorization": f"Bearer {key}"}, timeout=HTTP_TIMEOUT)
        if r.status_code != 200:
            return _fail("groq", f"HTTP {r.status_code}: {r.text[:120]}")
        available = {m.get("id") for m in (r.json().get("data") or [])}
    except Exception as e:  # noqa: BLE001
        return _fail("groq", str(e))

    from app.services.groq_whisper import GroqWhisperService
    required = {
        "whisper (transcription)": GroqWhisperService.MODEL,
        "orpheus (TTS)": settings.GROQ_ORPHEUS_MODEL,
    }
    missing = {label: m for label, m in required.items() if m and m not in available}
    if missing:
        # Deliberately worded as permanent: a model vanishing from the list is
        # exactly the ministral-3:8b failure, and it will not fix itself.
        return _fail("groq", "model(s) no longer offered: " + ", ".join(
            f"{label}={m}" for label, m in missing.items()) + " (not found)")
    return _ok("groq", f"{len(available)} models, all configured IDs present")


def _probe_assemblyai() -> Dict[str, Any]:
    """Auth + reachability. Streaming models are not listable, so this proves
    the key works; a bad model surfaces as a session error at use time."""
    from app.config import settings
    import httpx

    key = settings.ASSEMBLYAI_API_KEY
    if not key:
        return _fail("assemblyai", "ASSEMBLYAI_API_KEY not configured")
    try:
        r = httpx.get("https://api.assemblyai.com/v2/transcript?limit=1",
                      headers={"Authorization": key}, timeout=HTTP_TIMEOUT)
        if r.status_code in (401, 403):
            return _fail("assemblyai", f"auth rejected: HTTP {r.status_code}")
        if r.status_code >= 400:
            return _fail("assemblyai", f"HTTP {r.status_code}: {r.text[:120]}")
        return _ok("assemblyai", f"auth ok ({settings.ASSEMBLYAI_LIVE_MODEL})")
    except Exception as e:  # noqa: BLE001
        return _fail("assemblyai", str(e))


def _probe_dodo() -> Dict[str, Any]:
    """The money path. A revoked key here means checkout is dead."""
    try:
        from app.routes.payments import dodo
        dodo.products.list(page_size=1)
        return _ok("dodo", "products.list ok")
    except Exception as e:  # noqa: BLE001
        return _fail("dodo", str(e))


def _probe_telegram() -> Dict[str, Any]:
    """The ALERT CHANNEL itself.

    If this dies, every Hermes alert vanishes into nothing and the silence
    looks like health — the same trap the dead-man's switch exists for, one
    layer out. Worth its own probe for that reason alone.
    """
    from app.config import settings
    import httpx

    token = settings.TELEGRAM_BOT_TOKEN
    if not token:
        return _fail("telegram", "TELEGRAM_BOT_TOKEN not configured")
    try:
        r = httpx.get(f"https://api.telegram.org/bot{token}/getMe", timeout=HTTP_TIMEOUT)
        if r.status_code != 200 or not r.json().get("ok"):
            return _fail("telegram", f"HTTP {r.status_code}: {r.text[:120]}")
        return _ok("telegram", r.json().get("result", {}).get("username", ""))
    except Exception as e:  # noqa: BLE001
        return _fail("telegram", str(e))


def _probe_resend() -> Dict[str, Any]:
    """Customer email — password resets, subscription-ended notices."""
    from app.config import settings
    import httpx

    key = settings.RESEND_API_KEY
    if not key:
        return _fail("resend", "RESEND_API_KEY not configured")
    try:
        r = httpx.get("https://api.resend.com/domains",
                      headers={"Authorization": f"Bearer {key}"}, timeout=HTTP_TIMEOUT)
        if r.status_code in (401, 403):
            return _fail("resend", f"auth rejected: HTTP {r.status_code}")
        if r.status_code >= 400:
            return _fail("resend", f"HTTP {r.status_code}: {r.text[:120]}")
        return _ok("resend", "auth ok")
    except Exception as e:  # noqa: BLE001
        return _fail("resend", str(e))


def _key_fp(key: str) -> str:
    """Stable identity for a key VALUE, safe to log. Never the key itself."""
    import hashlib
    return hashlib.sha256(key.encode()).hexdigest()[:10]


def _groq_keys() -> List[tuple]:
    """(label, key, fingerprint) for every DISTINCT Groq key, numbered first.

    Deduplicated by key VALUE, which is essential rather than tidy:
    docker-compose.yml gives each transcription worker its own dedicated key as
    the legacy GROQ_API_KEY (worker-1 -> GROQ_API_KEY_1, worker-2 -> _2, ...).
    So on any worker the naive scan finds 11 entries where one is a duplicate of
    a numbered key — and WHICH duplicate depends on which worker happens to run
    the canary. That made the usable count oscillate 4/11 <-> 5/11 between runs
    and paged CRITICAL for a regression that never happened (2026-08-04).
    """
    import os
    out, seen = [], set()
    for i in range(1, 17):
        v = os.getenv(f"GROQ_API_KEY_{i}", "").strip()
        if v and _key_fp(v) not in seen:
            seen.add(_key_fp(v))
            out.append((f"GROQ_API_KEY_{i}", v, _key_fp(v)))
    legacy = os.getenv("GROQ_API_KEY", "").strip()
    if legacy and _key_fp(legacy) not in seen:
        seen.add(_key_fp(legacy))
        out.append(("GROQ_API_KEY", legacy, _key_fp(legacy)))
    return out


def _probe_orpheus_keys() -> Dict[str, Any]:
    """How many keys can ACTUALLY synthesise with Orpheus?

    The /models listing is worthless for this: every key lists the model, but
    Groq enforces model-terms acceptance at INFERENCE time. Measured 2026-08-04:
    all 10 keys listed canopylabs/orpheus-v1-english, only 4 could use it.
    orpheus_service already copes (it cools a rejecting key for an hour and
    tries the next), so the damage is silent — reduced TTS capacity and wasted
    retries, never an error the user sees.

    Alerting is change-based, not state-based: nagging every 30 minutes about a
    known-degraded pool is the noise this project keeps deleting. It pages when
    the count reaches ZERO (TTS is dead) and warns when it DROPS (a key that
    used to work stopped — rotated, revoked, or terms withdrawn).
    """
    from app.config import settings
    keys = _groq_keys()
    if not keys:
        return _fail("groq:orpheus", "no Groq keys configured (not configured)")

    usable, terms_blocked, transient = {}, {}, {}
    for label, key, fp in keys:
        try:
            from groq import Groq
            resp = Groq(api_key=key).audio.speech.create(
                model=settings.GROQ_ORPHEUS_MODEL,
                voice=settings.GROQ_ORPHEUS_VOICE,
                input="ok", response_format="wav")
            data = resp.read() if hasattr(resp, "read") else getattr(resp, "content", b"")
            (usable if data else transient)[fp] = label
        except Exception as e:  # noqa: BLE001
            low = str(e).lower()
            if "model_terms_required" in low or "terms" in low:
                terms_blocked[fp] = label      # permanent until someone accepts
            else:
                transient[fp] = label          # 429 / network — says nothing about capacity

    detail = (f"{len(usable)}/{len(keys)} keys can synthesise"
              + (f", {len(transient)} transient" if transient else ""))

    # TTS is only actually dead if nothing worked AND nothing was merely
    # rate-limited — otherwise this is a blip, not an outage.
    if not usable and not transient:
        return _fail("groq:orpheus",
                     f"NO key can synthesise — TTS is dead. Terms-blocked: "
                     f"{', '.join(terms_blocked.values())} (not configured)")

    row = _ok("groq:orpheus", detail)
    row["usable"] = len(usable)
    row["total"] = len(keys)
    row["blocked"] = sorted(terms_blocked.values())
    # Identities, not counts: the comparison across runs has to survive keys
    # being added, removed, or seen in a different order.
    row["usable_fps"] = sorted(usable)
    row["terms_fps"] = sorted(terms_blocked)
    return row


PROBES = [
    ("yt-dlp", _probe_ytdlp),
    ("groq", _probe_groq_models),
    ("groq:orpheus", _probe_orpheus_keys),
    ("assemblyai", _probe_assemblyai),
    ("dodo", _probe_dodo),
    ("telegram", _probe_telegram),
    ("resend", _probe_resend),
]


def run_canary() -> Dict[str, Any]:
    """Probe everything, fold in a per-provider failure streak, publish."""
    started = time.time()
    results: List[Dict[str, Any]] = []

    for name, fn in PROBES:
        try:
            results.append(fn())
        except Exception as e:  # noqa: BLE001 — one bad probe must not stop the rest
            results.append(_fail(name, f"probe raised: {e}"))

    try:
        results.extend(_probe_ollama_models())
    except Exception as e:  # noqa: BLE001
        results.append(_fail("ollama", f"probe raised: {e}"))

    # Streaks let the check ignore a single blip while still catching a
    # provider that has been down for half an hour.
    previous = _load_previous_streaks()
    for row in results:
        row["streak"] = 0 if row["ok"] else previous.get(row["name"], 0) + 1

    # Orpheus regression is per-KEY IDENTITY, not a count.
    #
    # Counting was wrong twice over: the key set differs between workers (see
    # _groq_keys), and a rate-limited key is not a lost key. The only thing that
    # actually warrants a page is a SPECIFIC key that could synthesise and is
    # now terms-blocked — that is permanent and someone must go accept terms.
    prev_usable_fps = _load_previous_usable_fps()
    for row in results:
        if row["name"] == "groq:orpheus" and row.get("ok"):
            regressed = set(prev_usable_fps) & set(row.get("terms_fps", []))
            if regressed:
                row["ok"] = False
                row["kind"] = "permanent"
                row["error"] = (
                    f"{len(regressed)} Groq key(s) that could synthesise are now "
                    f"TERMS-BLOCKED — someone must accept the Orpheus terms again "
                    f"for that account. Now {row['usable']}/{row['total']} usable. "
                    f"Blocked: {', '.join(row.get('blocked', [])[:6])}")

    state = {
        "ts": started,
        "duration_s": round(time.time() - started, 2),
        "results": results,
        "failing": [r["name"] for r in results if not r["ok"]],
    }

    try:
        import json
        from app.services.redis_service import get_redis_client
        get_redis_client().set(REDIS_STATE_KEY, json.dumps(state), ex=STATE_TTL_SECONDS)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"[canary] could not publish state: {e}")

    if state["failing"]:
        logger.error(f"[canary] failing dependencies: {', '.join(state['failing'])}")
    else:
        logger.info(f"[canary] all {len(results)} dependencies healthy "
                    f"({state['duration_s']}s)")
    return state


def _load_previous_usable_fps() -> List[str]:
    """Fingerprints of the keys that could synthesise on the last run."""
    try:
        import json
        from app.services.redis_service import get_redis_client
        raw = get_redis_client().get(REDIS_STATE_KEY)
        if not raw:
            return []
        for r in json.loads(raw).get("results", []):
            if r.get("name") == "groq:orpheus":
                return list(r.get("usable_fps") or [])
        return []
    except Exception:  # noqa: BLE001
        return []


def _load_previous_streaks() -> Dict[str, int]:
    try:
        import json
        from app.services.redis_service import get_redis_client
        raw = get_redis_client().get(REDIS_STATE_KEY)
        if not raw:
            return {}
        prev = json.loads(raw)
        return {r["name"]: int(r.get("streak") or 0) for r in prev.get("results", [])}
    except Exception:  # noqa: BLE001
        return {}
