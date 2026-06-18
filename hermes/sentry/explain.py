"""Hermes LLM explanation for high/critical incidents (his own key pool/model)."""
import json
import logging
from hermes.config import load_config
from hermes.key_pool import HermesKeyPool
from hermes.agent import _default_chat_fn
from hermes.sentry.checks import Incident

logger = logging.getLogger(__name__)
_PERSONA = ("You are Hermes, an SRE watching the SoundInk platform. Given an incident "
            "and any recall of past similar incidents, write 2-4 short lines: what is most "
            "likely wrong and what to check first. Be concrete. No fluff, no JSON.")


def explain(inc: Incident, recall: list, chat_fn=None) -> str:
    cfg = load_config()
    chat = chat_fn or _default_chat_fn
    try:
        keypool = HermesKeyPool(cfg)
        payload = {"incident": {"title": inc.title, "severity": inc.severity,
                                "detail": inc.detail, "metric": inc.metric},
                   "recall": recall}
        msgs = [{"role": "system", "content": _PERSONA},
                {"role": "user", "content": json.dumps(payload)}]
        out = chat(cfg.model, msgs, keypool).get("content", "").strip()
        return out or inc.detail
    except Exception as e:
        logger.warning(f"sentry explain failed for {inc.check_key}: {e}")
        return inc.detail
