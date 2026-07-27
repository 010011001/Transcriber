"""Tools the Voice/Chat AI assistant can call mid-conversation.

The assistant answers from its persona alone until a tool gives it a way to
reach something it genuinely cannot know — what is on a calendar right now, what
a booking system says is free. Everything here exists to make that safe on an
endpoint anonymous strangers can reach.

Design, largely following what Vapi got right:

  * The tool's DESCRIPTION is the routing logic. There is no state machine
    deciding when to check a calendar; the model decides, from that sentence.
    Write it as an instruction, not a label.

  * Results are STRINGS WRITTEN FOR THE MODEL, not JSON for a program.
    "BUSY — 2 PM is taken. Nearest free: 3 PM, 4:30 PM" produces a far better
    spoken reply than {"available": false}.

  * Handlers NEVER raise. A failure returns a sentence the assistant can say out
    loud. A tool that throws would kill the turn, and on a phone call or a live
    chat that reads as the assistant hanging up.

  * user_id/owner context comes from ToolContext, never from model-supplied
    arguments. The model is repeating words a stranger said; it must never be
    able to name whose calendar to read.
"""
from app.services.voice_tools.base import (  # noqa: F401
    ToolContext,
    ToolSpec,
    ToolResult,
)
from app.services.voice_tools.registry import (  # noqa: F401
    get_tool_specs,
    run_tool,
    register,
)
