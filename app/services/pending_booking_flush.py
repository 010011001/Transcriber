"""Deliver bookings that were held while the calendar provider was down.

Runs on a schedule. Everything held is retried oldest-first; anything that
lands is dropped from the queue, and anything that keeps failing is eventually
handed to a human WITH the caller's details rather than being discarded.

Deliberately sequential and small-batched. This is repairing a provider outage,
not a throughput problem, and hammering a service that has just come back is
how you push it over again.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict

logger = logging.getLogger(__name__)


def _deliver_one(row: Dict[str, Any]) -> bool:
    """Try to make one held booking real. True if it landed."""
    from app.services.connection_service import get_connection
    from app.services.voice_tools.base import ToolContext
    from app.services.voice_tools.providers import calcom

    conn = get_connection(row["user_id"], "calcom")
    if not conn:
        # The owner disconnected their calendar while this was waiting. It can
        # never be delivered, so stop pretending it can.
        raise RuntimeError("the calendar connection is gone")

    start = datetime.fromisoformat(
        str(row["start_at"]).replace("Z", "+00:00")).astimezone(timezone.utc)

    # Reuse the ordinary booking path so a held booking gets exactly the same
    # treatment as a live one — undeliverable-email fallback, conflict
    # reporting, ghost-booking verification. A second code path here would
    # drift from the real one and only be exercised during an outage, which is
    # the worst possible time to find out it had.
    args = {
        "startDateTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "name": row.get("attendee_name") or "",
        "email": row.get("attendee_email") or "",
        "phone": row.get("attendee_phone") or "",
        "notes": row.get("notes") or "",
        # Everything the owner can REQUIRE must survive the queue, or the
        # replay is refused for a field we had all along — which is what
        # an outage drill caught after the caller had been promised a slot.
        "service": row.get("service") or "",
    }
    if row.get("duration_min"):
        args["durationMinutes"] = row["duration_min"]

    ctx = ToolContext(user_id=row["user_id"], timezone=row.get("timezone") or "UTC",
                      channel="voice", surface="widget")
    result = calcom.book_appointment(args, ctx, conn)

    if result.startswith("BOOKED"):
        return True
    # A slot taken in the meantime is a real outcome, not a transient failure —
    # someone booked it directly in Cal.com while the provider was down. There
    # is nothing to retry, and the person we promised needs a human.
    if result.startswith("JUST TAKEN") or result.startswith("BAD EMAIL"):
        raise RuntimeError(result.split("—")[0].strip().lower() + " (no point retrying)")
    raise RuntimeError(result[:200])


def flush(limit: int = 25) -> Dict[str, Any]:
    """Deliver what we can. Returns a summary for the task log."""
    from app.services import pending_bookings as pb

    rows = pb.due(limit=limit)
    delivered = failed = 0

    for row in rows:
        try:
            if _deliver_one(row):
                pb.delivered(row["id"])
                delivered += 1
                logger.info("[Pending] delivered a held booking for %s at %s",
                            row.get("attendee_name"), row.get("start_at"))
                continue
            raise RuntimeError("booking did not confirm")
        except Exception as e:
            failed += 1
            pb.note_failure(row["id"], int(row.get("attempts") or 0), str(e))
            logger.warning("[Pending] could not deliver %s (attempt %s): %s",
                           row["id"], (row.get("attempts") or 0) + 1, str(e)[:120])

    if rows:
        logger.info("[Pending] flush: %d delivered, %d still waiting",
                    delivered, failed)
    return {"considered": len(rows), "delivered": delivered, "failed": failed}
