"""Built-in tools that need no external connection.

`get_current_time` exists mostly to exercise the loop end to end — registered,
offered, called, result fed back, reply produced — under real latency before any
calendar is involved. It is genuinely useful too: the prompt carries the date at
the moment the turn started, and a long conversation drifts.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict

from app.services.voice_tools.base import ToolContext, ToolSpec
from app.services.voice_tools.registry import register

logger = logging.getLogger(__name__)


def _resolve_tz(name: str):
    """IANA zone, falling back to UTC. Never raises — a bad timezone must not
    take down a turn, and UTC is a defensible answer."""
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo(name or "UTC")
    except Exception:
        return timezone.utc


def _current_time(arguments: Dict[str, Any], context: ToolContext) -> str:
    zone_name = (arguments.get("timeZone") or context.timezone or "UTC").strip()
    now = datetime.now(_resolve_tz(zone_name))
    return (
        f"It is currently {now.strftime('%A, %B %d, %Y at %I:%M %p').replace(' 0', ' ')} "
        f"({zone_name})."
    )


_CURRENT_TIME = ToolSpec(
    name="get_current_time",
    description=(
        "Get the current date and time. Call this ONLY when the exact current "
        "time matters to the answer — for example working out whether the "
        "business is open right now, or how long until something. Do not call "
        "it for general conversation; today's date is already known to you."
    ),
    parameters={
        "type": "object",
        "properties": {
            "timeZone": {
                "type": "string",
                "description": (
                    "IANA timezone such as Asia/Manila or Europe/London. Omit to "
                    "use the business's own timezone."
                ),
            },
        },
        "required": [],
    },
    handler=_current_time,
    speak_while_running="Let me check the time.",
)


def register_builtins() -> None:
    """Register the always-available tools. Idempotent, and called on every
    turn rather than relying on import side-effects — a module only executes
    once, so import-time registration silently does nothing if anything has
    swapped the registry since."""
    register(_CURRENT_TIME)
