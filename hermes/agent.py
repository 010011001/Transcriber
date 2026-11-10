"""Hermes's focused analysis loop. Reads description + bundle; at most one follow-up."""
import json
import logging
import httpx

from hermes.config import load_config
from hermes.key_pool import HermesKeyPool
from hermes.episodes import record_episode

logger = logging.getLogger(__name__)
OLLAMA_CLOUD_HOST = "https://ollama.com"

_DEGRADED = {
    "category": "other", "severity": "medium",
    "root_cause": "SoundinkedAI could not complete analysis (model unavailable or unparseable response).",
    "suggestion": "Review the raw report manually.", "summary": "Automated analysis unavailable.",
}


def _default_chat_fn(model: str, messages: list, keypool: HermesKeyPool) -> dict:
    """Use the active transport; preserve Hermes's Ollama pool for rollback."""
    from app.services.codex_client import CodexClient, using_codex
    if using_codex():
        response = CodexClient(max_wait=30.0, lane="batch").chat(
            model=model, messages=messages, options={"num_predict": 4096},
        )
        return {"content": response["message"]["content"]}
    key = keypool.next_key()
    resp = httpx.post(
        f"{OLLAMA_CLOUD_HOST}/api/chat",
        headers={"Authorization": f"Bearer {key}"},
        json={"model": model, "messages": messages, "stream": False},
        timeout=load_config().timeout_sec,
    )
    if resp.status_code == 429:
        keypool.report_rate_limited(key)
    resp.raise_for_status()
    data = resp.json()
    return {"content": data.get("message", {}).get("content", "")}


def _parse_findings(content: str):
    try:
        start = content.index("{")
        end = content.rindex("}") + 1
        obj = json.loads(content[start:end])
        if "severity" in obj and "root_cause" in obj:
            return obj
    except (ValueError, json.JSONDecodeError):
        return None
    return None


def analyze(context: dict, data_tools: dict, report_id: str = "",
            user_id: str = "", chat_fn=None) -> dict:
    cfg = load_config()
    chat = chat_fn or _default_chat_fn
    keypool = HermesKeyPool(cfg)
    messages = [
        {"role": "system", "content": cfg.persona_prompt},
        {"role": "user", "content": json.dumps(context)},
    ]
    steps, used_followup, findings = [], False, None
    try:
        for _ in range(cfg.max_steps):
            resp = chat(cfg.model, messages, keypool)
            content = resp.get("content", "")
            findings = _parse_findings(content)
            if findings:
                break
            # Treat a non-findings response as an optional single follow-up request.
            if not used_followup and resp.get("wants_tool"):
                try:
                    req = json.loads(content[content.index("{"):content.rindex("}") + 1])
                    fn = data_tools.get(req.get("action"))
                    if fn:
                        result = fn(req.get("task_id"))
                        used_followup = True
                        steps.append({"action": req.get("action"), "result": result})
                        messages.append({"role": "tool", "content": json.dumps(result)})
                        continue
                except (ValueError, json.JSONDecodeError):
                    pass
            break
    except Exception as e:
        logger.warning(f"Hermes analyze failed for report {report_id}: {e}")
        findings = None

    if not findings:
        findings = dict(_DEGRADED)

    episode_id = record_episode(report_id, user_id, context, steps, findings) if report_id else ""
    return {**findings, "episode_id": episode_id, "used_followup": used_followup}
