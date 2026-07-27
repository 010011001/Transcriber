"""Core types for assistant tools."""
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Optional


@dataclass
class ToolContext:
    """Who and where the conversation is, resolved SERVER-SIDE.

    Nothing here is ever taken from tool arguments. The model is repeating words
    a stranger typed; letting it name the account whose calendar to read, or
    whose credits to spend, would be the whole security model gone.
    """
    user_id: str                       # the ACCOUNT that owns the assistant
    profile_id: Optional[str] = None
    timezone: str = "UTC"              # IANA, e.g. "Asia/Manila"
    channel: str = "voice"             # "voice" | "chat"
    # Where the conversation is happening, for logs and per-surface limits.
    surface: str = "app"               # "app" | "widget" | "api"
    extra: Dict[str, Any] = field(default_factory=dict)


@dataclass
class ToolSpec:
    """A tool as the model sees it, plus the handler that runs it.

    `description` is doing real work — it is the ONLY thing deciding when the
    model reaches for this tool. Say when to call it and when not to.
    """
    name: str
    description: str
    parameters: Dict[str, Any]         # JSON Schema
    handler: Callable[[Dict[str, Any], ToolContext], str]
    # Spoken/shown the instant the tool fires, before the call goes out. Without
    # it a calendar lookup is several seconds of silence the user cannot
    # interrupt — which reads as the assistant having died.
    speak_while_running: str = "One moment."

    def to_ollama(self) -> Dict[str, Any]:
        return {
            "type": "function",
            "function": {
                "name": self.name,
                "description": self.description,
                "parameters": self.parameters,
            },
        }


@dataclass
class ToolResult:
    """What a handler hands back to the model.

    `text` is prose for the model to read, not data for a program to parse.
    """
    text: str
    ok: bool = True
