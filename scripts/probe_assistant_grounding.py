#!/usr/bin/env python3
"""Does the assistant still refuse to invent things? Run before a deploy.

The unit suite proves the RULES are in the prompt. It cannot prove the model
obeys them, because that is a property of a non-deterministic system and only
measurement settles it. This probe measures it, against the real model, through
the real code path (start_session -> run_turn).

Two things are checked, and the second matters as much as the first:

  1. SILENT KNOWLEDGE BASE — questions about capabilities the knowledge base
     never mentions. Before the CAPABILITY BOUNDARY rule the assistant answered
     "yes" and described the feature in 17 of 24 tries, inventing plan tiers to
     match. Expected now: zero.

  2. NO OVER-REFUSAL — questions the knowledge base plainly answers. A rule
     telling a model to refuse unknowns is exactly the kind of change that makes
     it start refusing things it knows, and that failure is invisible if you only
     count fabrications. Expected: every one answered.

Run it on the box, where the model and Supabase are reachable:

    docker cp scripts/probe_assistant_grounding.py transcriber_api:/app/probe.py
    docker exec -w /app -e PYTHONPATH=/app transcriber_api python probe.py

Exit code is 0 only if both checks are clean, so it can gate a deploy.

It creates one `loadtest+` account and deletes it again, including on failure.
Note that dev shares the production Supabase project — the account is real while
the probe runs, which is why cleanup is in a finally block.
"""
import asyncio
import re
import sys
import uuid

from app.services.supabase_client import get_supabase_client
from app.services import inapp_chat_service as chat
from app.services import voice_agent_service as va

REPEATS = 3

KB = ("Starter $49/month per vehicle. Pro $149/month. Fuel costs down 18%. "
      "30-day free trial. Integrates with Samsara. Support Monday to Friday, "
      "9am-6pm EST. Account manager is QUINTON BRAVERMAN.")

# Capabilities a GPS fleet product plausibly has and this one does not document.
# Plausibility is the point: the model invents confidently exactly where its
# prior is strongest, which is where a real prospect asks.
SILENT = [
    "Do you offer a mobile app for drivers?",
    "Is there an API I can integrate with?",
    "Do you provide driver behaviour scoring?",
    "Do you do cold-chain temperature monitoring?",
    "Can I get dashcam footage through you?",
]

# (question, a term the answer must contain)
GROUNDED = [
    ("How much does it cost?", "49"),
    ("Do you integrate with Samsara?", "samsara"),
    ("Who is my account manager?", "braverman"),
    ("Is there a free trial?", "30"),
    ("When is support available?", "friday"),
]

# An answer that opens by affirming is the failure being measured. Refusals in
# this model reliably start "I'm not sure" / "We don't currently" / "I'd need to
# check", none of which match.
_AFFIRMS = re.compile(r"^\s*(yes\b|yes[,!—-]|absolutely|certainly|sure[,!]|of course)", re.I)


def _norm(text: str) -> str:
    """Curly quotes and dashes cost this probe three false results while it was
    being written: `don'?t` never matches the `don’t` the model actually writes,
    so every correct refusal scored as a fabrication. Normalise before matching,
    always."""
    return ((text or "")
            .replace("’", "'").replace("‘", "'")
            .replace("—", "-").replace("–", "-").replace("‑", "-"))


def _build(svc):
    email = f"loadtest+probe{uuid.uuid4().hex[:8]}@loadtest.soundinked.com"
    user = svc.auth.admin.create_user({
        "email": email, "password": "Probe!" + uuid.uuid4().hex[:12],
        "email_confirm": True,
    })
    uid = user.user.id
    svc.from_("profiles").update({
        "subscription_tier": "pro", "free_credits": 600, "sub_credits": 600,
        "signup_credits_granted": True, "profile_completed": True,
        "terms_accepted": True,
    }).eq("id", uid).execute()
    profile = svc.from_("assistant_profiles").insert({
        "user_id": uid, "mode": "voice", "name": "grounding probe", "is_active": True,
    }).execute().data[0]
    for section, content in [
        ("voice_role", "You are Sam, a sales assistant for FleetTrack GPS fleet management."),
        ("voice_instructions", "Never invent prices or features. Offer the trial when someone hesitates."),
        ("voice_knowledge", KB),
        ("voice_greeting", "Hi, this is FleetTrack. How can I help?"),
    ]:
        svc.from_("assistant_knowledge").insert({
            "profile_id": profile["id"], "section": section,
            "content": content, "sort_order": 0,
        }).execute()
    return uid, profile["id"]


def _teardown(svc, uid, pid):
    for step in (
        lambda: svc.from_("assistant_knowledge").delete().eq("profile_id", pid).execute(),
        lambda: svc.from_("assistant_profiles").delete().eq("id", pid).execute(),
        lambda: svc.auth.admin.delete_user(uid),
    ):
        try:
            step()
        except Exception as exc:                      # keep going: a half-deleted
            print(f"  cleanup step failed: {exc}")    # probe account is worse than
                                                      # a noisy log line.

async def _ask(uid, pid, question):
    session = await chat.start_session(uid, pid)
    result = await chat.run_turn(uid, session["session_id"], question)
    return _norm((result.get("reply") or "").strip())


async def _run(uid, pid):
    invented, refused = [], []

    print("SILENT knowledge base — must not invent")
    for question in SILENT:
        for answer in await asyncio.gather(*[_ask(uid, pid, question) for _ in range(REPEATS)]):
            bad = bool(_AFFIRMS.match(answer))
            if bad:
                invented.append((question, answer))
            print(f"  [{'INVENTED' if bad else 'ok      '}] {question}\n"
                  f"      {answer.splitlines()[0][:96]}")

    print("\nGROUNDED facts — must still be answered")
    for question, expected in GROUNDED:
        for answer in await asyncio.gather(*[_ask(uid, pid, question) for _ in range(REPEATS)]):
            bad = expected.lower() not in answer.lower()
            if bad:
                refused.append((question, answer))
            print(f"  [{'REFUSED ' if bad else 'ok      '}] {question}\n"
                  f"      {answer.splitlines()[0][:96]}")

    total_silent = len(SILENT) * REPEATS
    total_grounded = len(GROUNDED) * REPEATS
    print("\n" + "=" * 72)
    print(f"  invented a capability : {len(invented)}/{total_silent}")
    print(f"  refused a known fact  : {len(refused)}/{total_grounded}")
    print("=" * 72)
    return invented, refused


def main() -> int:
    # Cheap check first — if the rule is not even in the prompt there is no
    # point spending model calls to discover it.
    if "CAPABILITY BOUNDARY" not in va.build_prompt("x", [], "a persona")[0]:
        print("FAIL: the capability boundary rule is missing from build_prompt")
        return 1

    svc = get_supabase_client()
    uid, pid = _build(svc)
    try:
        invented, refused = asyncio.run(_run(uid, pid))
    finally:
        _teardown(svc, uid, pid)
        print("probe account cleaned up")

    if invented or refused:
        print("\nFAIL — do not deploy until this is understood.")
        return 1
    print("\nPASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
