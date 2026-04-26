"""Stitches chunked segment lists together, deduplicating overlapping segments."""
import logging
from typing import List, Dict

logger = logging.getLogger(__name__)


def stitch_transcripts(segment_lists: List[List[Dict]]) -> str:
    """Merge multiple segment lists into a single JSON string, deduplicating overlaps.

    Each element of segment_lists is a list of segment dicts:
        [{"start": float, "end": float, "text": str}, ...]

    Segments from adjacent chunks that overlap in time (due to the 30-second
    overlap window in the chunker) are deduplicated by keeping the segment whose
    start time belongs to the current chunk's non-overlap window.

    Args:
        segment_lists: Ordered list of segment-list results from GroqWhisperService.

    Returns:
        A JSON string representing a flat list of deduplicated segments,
        suitable for storing in the ``transcript`` column in Redis / Supabase.
        Falls back to a plain-text join if the input contains plain strings
        (backward-compat with any cached tasks).
    """
    import json

    if not segment_lists:
        return json.dumps([])

    # Backward-compat: if callers somehow pass plain strings, join them
    if isinstance(segment_lists[0], str):
        return " ".join(s.strip() for s in segment_lists if s.strip())

    if len(segment_lists) == 1:
        return json.dumps(segment_lists[0])

    merged: List[Dict] = list(segment_lists[0])

    for i in range(1, len(segment_lists)):
        next_segs = segment_lists[i]
        if not next_segs:
            continue

        # The boundary is the start time of the first segment in the new chunk.
        # Because each chunk starts OVERLAP_SEC seconds before the previous one
        # ended, any merged segment whose start >= boundary is a duplicate.
        boundary = next_segs[0]["start"]

        # Trim duplicate tail from merged
        merged = [s for s in merged if s["start"] < boundary]
        merged.extend(next_segs)

    return json.dumps(merged)


def segments_to_plain_text(transcript_json: str) -> str:
    """Convert a stored segments JSON string to plain text for Ollama processing.

    Falls back gracefully if the value is already plain text (legacy tasks).

    Args:
        transcript_json: The value stored in the ``transcript`` Redis/Supabase field.

    Returns:
        Plain concatenated transcript text.
    """
    import json

    if not transcript_json:
        return ""

    try:
        segments = json.loads(transcript_json)
        if isinstance(segments, list):
            return " ".join(seg.get("text", "") for seg in segments if seg.get("text"))
        # Already a plain string stored as JSON string
        return str(segments)
    except (json.JSONDecodeError, TypeError):
        # Legacy plain-text transcript
        return transcript_json
