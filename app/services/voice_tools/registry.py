"""Tool registry and the never-raise execution wrapper."""
import logging
from typing import Any, Dict, List, Optional

from app.services.voice_tools.base import ToolContext, ToolSpec

logger = logging.getLogger(__name__)

_REGISTRY: Dict[str, ToolSpec] = {}


def register(spec: ToolSpec) -> ToolSpec:
    _REGISTRY[spec.name] = spec
    return spec


def get_spec(name: str) -> Optional[ToolSpec]:
    return _REGISTRY.get(name)


def get_tool_specs(context: ToolContext) -> List[ToolSpec]:
    """Tools this conversation may use.

    Availability is decided HERE, per account, rather than by offering
    everything and letting handlers refuse. A tool the model can see is a tool
    it will eventually try, and "I tried to check the calendar but you have not
    connected one" is a worse answer than never raising the subject.
    """
    # One cache for this call. The five booking tools ask the SAME question —
    # "does this account have a calendar connected" — and each answer used to
    # be its own round trip to the database. Five identical queries per turn
    # were visible in the logs of a live call, every one of them latency the
    # caller waits through before the model has even started thinking.
    cache: Dict[str, bool] = {}
    specs = []
    for spec in _REGISTRY.values():
        try:
            if _is_available(spec, context, cache):
                specs.append(spec)
        except Exception as e:
            logger.warning(f"[Tools] availability check failed for {spec.name}: {e}")
    return specs


def _is_available(spec: ToolSpec, context: ToolContext,
                  cache: Optional[Dict[str, bool]] = None) -> bool:
    """Per-tool gate. Booking tools need SOME calendar backend connected;
    utility tools never do.

    `cache` is scoped to a single get_tool_specs call, so availability is
    fetched once per turn rather than once per tool. Deliberately NOT longer
    lived: an owner who connects or disconnects a calendar should see it take
    effect on their next message, not after a cache expires.
    """
    if cache is None:
        cache = {}

    if context.extra.get('personal_chat') and (
        getattr(spec,'_requires_booking',False) or getattr(spec,'_requires_connection',None)
    ):
        return False

    if getattr(spec, "_requires_booking", False):
        key = "booking"
        if key not in cache:
            try:
                from app.services.voice_tools.providers.booking import booking_available
                cache[key] = booking_available(context.user_id)
            except Exception:
                cache[key] = False
        return cache[key]

    requires = getattr(spec, "_requires_connection", None)
    if not requires:
        return True
    key = f"conn:{requires}"
    if key not in cache:
        try:
            from app.services.connection_service import has_connection
            cache[key] = has_connection(context.user_id, requires)
        except Exception:
            cache[key] = False
    return cache[key]


def run_tool(name: str, arguments: Dict[str, Any], context: ToolContext) -> str:
    """Execute a tool and return a string for the model.

    NEVER raises. Every failure — unknown tool, bad arguments, a dead upstream,
    a timeout — comes back as a sentence the assistant can say. A raised
    exception here would end the turn, which on a live conversation reads as the
    assistant hanging up mid-sentence.
    """
    spec = _REGISTRY.get(name)
    if not spec:
        logger.warning(f"[Tools] model called unknown tool {name!r}")
        return (
            "That action isn't available. Tell the person you can't do that "
            "part yourself and offer to pass it on."
        )

    try:
        # Recheck at execution as well as discovery: model-proposed tool names
        # do not grant a lower-tier private conversation business permissions.
        if context.extra.get('personal_chat') and not _is_available(spec,context):
            return 'UNAVAILABLE — Business actions require Pro. No action was performed.'
        result = spec.handler(arguments or {}, context)
        text = (result or "").strip()
        if not text:
            return "No result came back. Say you couldn't check just now."
        return text
    except Exception as e:
        logger.error(f"[Tools] {name} failed: {e}", exc_info=True)
        return (
            "That lookup failed. Tell the person you couldn't check right now, "
            "and offer to take their details so someone can follow up."
        )
