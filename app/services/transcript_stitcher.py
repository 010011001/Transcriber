"""Stitches chunked transcripts together with overlap deduplication."""
import logging
import difflib
from typing import List

logger = logging.getLogger(__name__)

def stitch_transcripts(transcripts: List[str]) -> str:
    """Stitch multiple transcripts together, deduplicating 30-second overlaps.
    
    If overlap text is found, we truncate the trailing text of the current merge
    and seamlessly append the next chunk's overlap (preferring the later chunk's context).
    
    Args:
        transcripts: Ordered list of transcript strings to merge.
        
    Returns:
        A single merged transcript.
    """
    if not transcripts:
        return ""
    if len(transcripts) == 1:
        return transcripts[0].strip()
        
    merged = transcripts[0].strip()
    
    for i in range(1, len(transcripts)):
        next_t = transcripts[i].strip()
        
        if not next_t:
            continue
            
        # Extract the trailing part of the current merger, and beginning of the new sequence
        # We assume 30 secs is roughly 500-1000 characters
        overlap_a = merged[-800:] if len(merged) > 800 else merged
        overlap_b = next_t[:800] if len(next_t) > 800 else next_t
        
        s = difflib.SequenceMatcher(None, overlap_a, overlap_b)
        match = s.find_longest_match(0, len(overlap_a), 0, len(overlap_b))
        
        if match.size > 15:
            # Found a solid overlap sequence
            # Truncate merged string just before the match happens
            cut_index = len(merged) - len(overlap_a) + match.a
            merged = merged[:cut_index] + next_t[match.b:]
        else:
            # Fallback if no clean overlap found
            merged += " " + next_t
            
    return merged.strip()
