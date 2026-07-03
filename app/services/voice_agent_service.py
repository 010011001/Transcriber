"""Voice Agent orchestration logic (Feature 3).

Self-built conversational loop:
    user speech (AssemblyAI streaming STT)
      -> Ollama gpt-oss reply, shaped by a 'voice' profile persona + history
      -> Groq Orpheus TTS (English) played back to the user.

This module holds the PURE, testable pieces (persona fetch, prompt build,
reply generation). The WebSocket wiring/turn-taking lives in
app/routes/voice_agent.py.
"""
import asyncio
import logging
from typing import List, Dict, Optional

from app.config import settings

logger = logging.getLogger(__name__)

# 'voice' persona sections (Feature 3). A Voice AI profile is a configurable
# agent persona (appointment assistant, customer service, etc.), so these
# purpose-built sections shape the agent, not the interview coach's fields.
# Order here is the order they appear in the persona blob.
VOICE_SECTIONS = [
    "voice_role", "voice_instructions", "voice_knowledge",
    "voice_greeting", "voice_guardrails",
]

# Friendly labels used when building the persona blob, so the LLM reads
# "Role: ...\nInstructions: ..." rather than raw section keys.
_VOICE_SECTION_LABELS = {
    "voice_role": "Role / Persona",
    "voice_instructions": "Instructions",
    "voice_knowledge": "Knowledge & Context",
    "voice_greeting": "Greeting",
    "voice_guardrails": "Guardrails (never do this)",
}

# Keep the rolling conversation context small so replies stay fast + cheap.
MAX_HISTORY_TURNS = 6


async def get_persona(profile_id: Optional[str]) -> str:
    """Fetch the 'voice' profile's knowledge sections as a persona blob.

    Returns "" if no profile / on any failure — the agent still works, just
    without personalization.
    """
    if not profile_id:
        return ""

    def _fetch() -> str:
        try:
            from app.services.supabase_client import get_supabase_client
            client = get_supabase_client()
            res = (
                client.from_("assistant_knowledge")
                .select("section, content, sort_order")
                .eq("profile_id", profile_id)
                .in_("section", VOICE_SECTIONS)
                .order("sort_order", desc=False)
                .execute()
            )
            rows = getattr(res, "data", None) or []
            # Order by our canonical section order, then by sort_order, using
            # friendly labels so the persona reads naturally in the prompt.
            order = {s: i for i, s in enumerate(VOICE_SECTIONS)}
            rows.sort(key=lambda r: (order.get(r.get("section"), 99), r.get("sort_order", 0)))
            chunks = []
            for row in rows:
                content = (row.get("content") or "").strip()
                if not content:
                    continue
                label = _VOICE_SECTION_LABELS.get(row.get("section"), row.get("section"))
                chunks.append(f"{label}:\n{content}")
            return "\n\n".join(chunks)[:2500]
        except Exception as e:
            logger.warning(f"[VoiceAgent] persona fetch failed silently: {e}")
            return ""

    return await asyncio.get_event_loop().run_in_executor(None, _fetch)


def build_prompt(user_text: str, history: List[Dict[str, str]], persona: str) -> tuple[str, str]:
    """Build (system, user) prompts for the voice-agent reply.

    history: list of {"role": "user"|"agent", "text": ...} (most-recent last).
    Returns (system_prompt, user_prompt).
    """
    system_parts = [
        "You are a helpful, natural-sounding voice assistant in a spoken "
        "conversation. Reply in ENGLISH, in a concise, conversational tone "
        "(1-3 sentences) — your reply will be read aloud, so avoid lists, "
        "markdown, code, emojis, and stage directions. Just say what you'd say.",
    ]
    if persona:
        system_parts.append(
            "Adopt the following persona/context when relevant. Use ONLY these "
            "facts about yourself; do not invent details:\n" + persona
        )
    system = "\n\n".join(system_parts)

    # Compact rolling transcript for context.
    convo_lines = []
    for turn in history[-MAX_HISTORY_TURNS:]:
        who = "User" if turn.get("role") == "user" else "Assistant"
        convo_lines.append(f"{who}: {turn.get('text', '')}")
    convo = "\n".join(convo_lines)

    user_prompt = (
        (f"Conversation so far:\n{convo}\n\n" if convo else "")
        + f"User just said: {user_text}\n\nYour spoken reply:"
    )
    return system, user_prompt


def _generate_reply_sync(user_text: str, history: List[Dict[str, str]], persona: str) -> str:
    """Blocking Ollama call for the agent's reply. Never raises — returns "" on failure."""
    try:
        from app.services.ollama_processor import OllamaProcessor
        system, prompt = build_prompt(user_text, history, persona)
        op = OllamaProcessor()
        text, _, _ = op._generate_with_model(
            settings.VOICE_AGENT_MODEL, prompt, system,
            num_predict=200, temperature=0.6,
        )
        # Strip any stray wrapping quotes/emphasis the model may add.
        return (text or "").strip().strip('"').strip("*").strip()
    except Exception as e:
        logger.warning(f"[VoiceAgent] reply generation failed (swallowed): {e}")
        return ""


async def generate_reply(user_text: str, history: List[Dict[str, str]], persona: str) -> str:
    """Async wrapper — runs the blocking Ollama reply off the event loop."""
    cleaned = (user_text or "").strip()
    if not cleaned:
        return ""
    return await asyncio.to_thread(_generate_reply_sync, cleaned, history, persona)
