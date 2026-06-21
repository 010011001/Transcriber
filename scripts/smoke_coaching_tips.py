"""Manual smoke test: generate live answers for all 3 modes with sample tips
and a sample profile, using the REAL light model. Prints answers for review.

Run from repo root (inside the api container or venv with Ollama keys set):
    docker compose exec api python scripts/smoke_coaching_tips.py
    ./venv/bin/python scripts/smoke_coaching_tips.py
"""
import time

import app.services.coaching_tips_service as cts
from app.services import coach_service as coach

SAMPLE_TIPS = {
    "interview": ["Lead with a concrete result", "Tie the answer back to the role", "Keep it to two specifics"],
    "sales": ["Acknowledge the concern first", "Quantify the value, then ask for next step", "Use their own words"],
    "discovery": ["Mirror the client's stated problem", "Bridge to one relevant project", "Propose a clear next step"],
}

SAMPLE_KNOWLEDGE = {
    "interview": "[experience]\n6 years backend at a fintech; cut checkout latency 40%. Led a team of 4.\n[skills]\nPython, Postgres, Redis, AWS.",
    "sales": "[product]\nSoundInk: real-time transcription + AI assistant.\n[pricing]\nPro $29/mo, 1000 credits.\n[objections]\nVs Otter: we do live AI coaching they don't.",
    "discovery": "[experience]\nFreelance data engineer, 5 yrs.\n[projects]\nBuilt a churn-prediction pipeline that lifted retention 12% for a SaaS client.",
}

SAMPLE_TRIGGER = {
    "interview": "Why should we hire you over other candidates?",
    "sales": "Honestly it seems too expensive compared to Otter.",
    "discovery": "We're struggling to predict which customers will churn.",
}

# Words that signal a robotic / AI-generated tone — flagged if present.
BANNED = ["as an ai", "furthermore", "moreover", "in conclusion", "i'm excited to",
          "leverage", "utilize", "delve", "robust", "seamless", "navigate the"]


def main():
    for mode in ("interview", "sales", "discovery"):
        cts._store_tips(mode, SAMPLE_TIPS[mode])  # seed Redis so get_tips() returns them
        system, user = coach._build_prompt(
            SAMPLE_TRIGGER[mode], [SAMPLE_TRIGGER[mode]], mode, SAMPLE_KNOWLEDGE[mode]
        )
        print("=" * 72)
        print(f"MODE: {mode}")
        print(f"TRIGGER: {SAMPLE_TRIGGER[mode]}")
        print(f"TIPS ACTIVE: {coach.get_tips(mode)}")
        print("-" * 72)
        t0 = time.time()
        answer = coach._call_ollama_sync(system, user, timeout_sec=20)
        dt = time.time() - t0
        print(f"ANSWER ({dt:.1f}s):\n{answer}")
        if answer:
            hits = [w for w in BANNED if w in answer.lower()]
            print(f"\nAI-TELL CHECK: {'FAIL -> ' + str(hits) if hits else 'PASS (no banned words)'}")
        else:
            print("\nAI-TELL CHECK: NO ANSWER RETURNED")
        print()


if __name__ == "__main__":
    main()
