#!/usr/bin/env python3
"""Live smoke test: Voice AI strict turn-based flow (2026-07-09).

Runs against the LIVE dev server (default http://localhost:8002) as a real
authenticated Pro user. Drives /ws/voice-agent end-to-end with real speech
audio (espeak-generated PCM16 @16kHz):

  turn 1: speak -> wait for full agent turn
          while the agent is replying, SEND MORE AUDIO (interrupt attempt)
  turn 2: speak again -> wait for full agent turn
  stop   -> close

Asserts:
  1. Protocol grammar: ready, turn_state:user_turn, then per turn
     partial* -> transcript_user -> turn_state:agent_turn ->
     (agent_reply -> agent_audio? | truncated/timeout error) ->
     turn_state:user_turn
  2. ZERO partial_user / transcript_user events between agent_turn and the
     next user_turn (the mid-reply interruption is fully discarded)
  3. turn_state events fire at the right moments

Exit 0 on PASS, 1 on FAIL. Prints the full event log on failure.

Setup: promotes the test account to Pro with paid credits via the Supabase
service role (same pattern as smoke_test_idor_fix.py).
"""

# Test credentials live only in the ignored .env.test file.
from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

import asyncio
import base64
import json
import os
import subprocess
import sys
import tempfile
import time
from typing import List, Tuple

import requests

BASE_URL = os.environ.get("BASE_URL", "http://localhost:8002")
WS_URL = BASE_URL.replace("http://", "ws://").replace("https://", "wss://") + "/ws/voice-agent"

TEST_EMAIL = "idor_test_owner@example.com"
TEST_PASS = _test_environ['SOUNDINK_TEST_OWNER_PASSWORD']

SAMPLE_RATE = 16000
CHUNK_MS = 100
CHUNK_BYTES = SAMPLE_RATE * 2 * CHUNK_MS // 1000  # PCM16 mono

results: List[Tuple[str, bool, str]] = []


def check(name: str, ok: bool, details: str = ""):
    results.append((name, ok, details))
    print(f"  [{'PASS' if ok else 'FAIL'}] {name}" + (f" — {details}" if details else ""))


def load_env() -> dict:
    env = {}
    path = os.path.join(os.path.dirname(__file__), "..", ".env")
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def jwt_sub(token: str) -> str:
    payload = token.split(".")[1]
    payload += "=" * (-len(payload) % 4)
    return json.loads(base64.urlsafe_b64decode(payload))["sub"]


def login() -> requests.Session:
    """F-001: auth rides in httpOnly cookies — return the cookie session."""
    sess = requests.Session()
    r = sess.post(f"{BASE_URL}/auth/login", json={"email": TEST_EMAIL, "password": TEST_PASS}, timeout=15)
    if r.status_code != 200:
        raise SystemExit(f"login failed: {r.status_code} {r.text[:200]}")
    if BASE_URL.startswith("http://"):
        # requests won't SEND Secure cookies over plain http (local dev server).
        # Strip the flag client-side; prod is https and keeps it.
        for c in sess.cookies:
            c.secure = False
    return sess


def me_id(sess: requests.Session) -> str:
    r = sess.get(f"{BASE_URL}/auth/me", timeout=15)
    if r.status_code != 200:
        raise SystemExit(f"/auth/me failed: {r.status_code} {r.text[:200]}")
    return r.json()["id"]


def mint_ws_ticket(sess: requests.Session) -> str:
    """F-001: WS connects authenticate with a single-use 30s ticket."""
    r = sess.post(f"{BASE_URL}/auth/ws-ticket", timeout=15)
    if r.status_code != 200:
        raise SystemExit(f"ws-ticket failed: {r.status_code} {r.text[:200]}")
    return r.json()["ticket"]


def make_pro(user_id: str):
    """Grant the test account Pro tier + paid credits (service role)."""
    from supabase import create_client
    env = load_env()
    svc = create_client(env["SUPABASE_URL"], env["SUPABASE_SERVICE_ROLE_KEY"])
    svc.from_("profiles").update(
        {"subscription_tier": "pro", "pro_credits": 10.0}
    ).eq("id", user_id).execute()
    print(f"  test account {TEST_EMAIL} set to pro with 10 paid credits")


def gen_speech_pcm(text: str) -> bytes:
    """espeak-ng -> ffmpeg -> raw PCM16 mono 16kHz."""
    with tempfile.TemporaryDirectory() as d:
        wav = os.path.join(d, "s.wav")
        raw = os.path.join(d, "s.raw")
        subprocess.run(["espeak-ng", "-s", "140", "-w", wav, text], check=True)
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-i", wav,
             "-f", "s16le", "-acodec", "pcm_s16le", "-ac", "1", "-ar", str(SAMPLE_RATE), raw],
            check=True,
        )
        with open(raw, "rb") as f:
            return f.read()


SILENCE_CHUNK = b"\x00" * CHUNK_BYTES


class EventLog:
    def __init__(self):
        self.events: List[dict] = []   # {"t":…, "type":…, ...} plus SENT markers

    def add(self, ev: dict):
        ev = dict(ev)
        ev["t"] = round(time.monotonic(), 3)
        self.events.append(ev)
        kind = ev.get("type")
        if kind not in (None, "agent_audio"):
            preview = ev.get("state") or (ev.get("text") or ev.get("message") or "")[:60]
            print(f"    <- {kind}: {preview}")
        elif kind == "agent_audio":
            print(f"    <- agent_audio ({len(ev.get('audio_b64', ''))} b64 chars)")

    def wire(self) -> List[dict]:
        return [e for e in self.events if e.get("type") and not e.get("sent")]

    def dump(self):
        print("\n--- full event log ---")
        for e in self.events:
            e2 = {k: (v[:40] + "…" if isinstance(v, str) and len(v) > 40 else v)
                  for k, v in e.items() if k != "audio_b64"}
            print(f"  {e2}")


async def stream_pcm(ws, pcm: bytes, log: EventLog, label: str):
    """Send PCM in real-time-paced chunks, then 3.5s of silence (end of turn)."""
    log.events.append({"sent": True, "label": f"audio:{label}", "t": round(time.monotonic(), 3)})
    for i in range(0, len(pcm), CHUNK_BYTES):
        await ws.send(pcm[i:i + CHUNK_BYTES])
        await asyncio.sleep(CHUNK_MS / 1000)
    for _ in range(35):
        await ws.send(SILENCE_CHUNK)
        await asyncio.sleep(CHUNK_MS / 1000)


async def wait_until(cond, timeout: float, what: str):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if cond():
            return
        await asyncio.sleep(0.1)
    raise TimeoutError(f"timed out waiting for {what}")


def count(log: EventLog, typ: str, state: str = None) -> int:
    return sum(1 for e in log.wire()
               if e["type"] == typ and (state is None or e.get("state") == state))


def count_after(log: EventLog, marker_pred, types: set) -> int:
    seen_marker = False
    n = 0
    for e in log.wire():
        if marker_pred(e):
            seen_marker = True
        elif seen_marker and e.get("type") in types:
            n += 1
    return n


async def drive_session(ticket: str) -> EventLog:
    import websockets

    hello = gen_speech_pcm("Hello there. Can you hear me?")
    interrupt = gen_speech_pcm("Wait, stop, let me interrupt you right now.")
    second = gen_speech_pcm("Great. Tell me one short fun fact.")

    log = EventLog()
    async with websockets.connect(f"{WS_URL}?ticket={ticket}", max_size=32 * 1024 * 1024) as ws:

        async def reader():
            try:
                async for msg in ws:
                    if isinstance(msg, (bytes, bytearray)):
                        continue
                    log.add(json.loads(msg))
            except Exception:
                pass

        rtask = asyncio.create_task(reader())

        await ws.send(json.dumps({"type": "start"}))
        await wait_until(lambda: count(log, "ready") == 1, 15, "ready")
        await wait_until(lambda: count(log, "turn_state", "user_turn") == 1,
                         5, "initial turn_state user_turn")

        # ── Turn 1: speak, then try to interrupt the agent ──────────────
        print("  [turn 1] speaking…")
        # Stream in the background and pounce the instant the agent turn
        # starts — otherwise a fast reply closes the window before we can
        # exercise the mid-reply interruption.
        stream_task = asyncio.create_task(stream_pcm(ws, hello, log, "turn1"))
        await wait_until(lambda: count(log, "turn_state", "agent_turn") >= 1,
                         30, "turn_state agent_turn (turn 1)")
        stream_task.cancel()

        print("  [turn 1] agent replying — sending interrupt audio…")
        int_chunks = [interrupt[j:j + CHUNK_BYTES] for j in range(0, len(interrupt), CHUNK_BYTES)]
        # Talk over the agent until the mic reopens (2nd user_turn event).
        i = 0
        deadline = time.monotonic() + 90
        while count(log, "turn_state", "user_turn") < 2 and time.monotonic() < deadline:
            await ws.send(int_chunks[i % len(int_chunks)])
            log.events.append({"sent": True, "label": "audio:interrupt", "t": round(time.monotonic(), 3)})
            i += 1
            await asyncio.sleep(CHUNK_MS / 1000)
        if count(log, "turn_state", "user_turn") < 2:
            raise TimeoutError("mic never reopened after turn 1")
        turn1_reopen_idx = len(log.wire())

        # Give any (wrongly) buffered interrupt speech time to surface.
        print("  [turn 1] mic reopened — settling 4s to catch stray STT…")
        for _ in range(40):
            await ws.send(SILENCE_CHUNK)
            await asyncio.sleep(CHUNK_MS / 1000)
        stray = [e for e in log.wire()[turn1_reopen_idx:]
                 if e["type"] in ("partial_user", "transcript_user")]

        # ── Turn 2: normal second exchange ──────────────────────────────
        print("  [turn 2] speaking…")
        a_base = count(log, "turn_state", "agent_turn")
        u_base = count(log, "turn_state", "user_turn")
        await stream_pcm(ws, second, log, "turn2")
        await wait_until(lambda: count(log, "turn_state", "agent_turn") > a_base,
                         30, "turn_state agent_turn (turn 2)")
        await wait_until(lambda: count(log, "turn_state", "user_turn") > u_base,
                         90, "turn_state user_turn (after turn 2 reply)")

        await ws.send(json.dumps({"type": "stop"}))
        await asyncio.sleep(1)
        rtask.cancel()

    log.stray_after_reopen = stray
    return log


def validate(log: EventLog):
    wire = log.wire()

    # 1. Session opens with ready then turn_state:user_turn.
    check("opens with ready + turn_state:user_turn",
          len(wire) >= 2 and wire[0]["type"] == "ready"
          and wire[1] == {k: wire[1][k] for k in wire[1]} and wire[1]["type"] == "turn_state"
          and wire[1]["state"] == "user_turn")

    # 2. Grammar walk: no user-speech events during any agent window; every
    #    agent_turn window ends with a user_turn; replies/errors only inside.
    in_agent = False
    grammar_ok, grammar_err = True, ""
    violations = 0
    agent_windows = 0
    replies = 0
    for e in wire[1:]:
        t = e["type"]
        if t == "turn_state":
            if e["state"] == "agent_turn":
                if in_agent:
                    grammar_ok, grammar_err = False, "agent_turn while already agent_turn"
                in_agent = True
                agent_windows += 1
            else:
                in_agent = False
        elif t in ("partial_user", "transcript_user"):
            if in_agent:
                violations += 1
        elif t == "agent_reply":
            replies += 1
            if not in_agent:
                grammar_ok, grammar_err = False, "agent_reply outside agent_turn window"
        elif t == "agent_audio":
            if not in_agent:
                grammar_ok, grammar_err = False, "agent_audio outside agent_turn window"
    check("event grammar valid", grammar_ok, grammar_err)
    check("session ends back in user_turn (mic open)", not in_agent)
    check(">=2 complete agent turns", agent_windows >= 2, f"{agent_windows} windows, {replies} replies")

    # 3. THE core assertion: zero user-speech events inside agent windows.
    check("no partial_user/transcript_user during agent reply", violations == 0,
          f"{violations} violation(s)")

    # 4. Interrupt audio never surfaced after the mic reopened either.
    #    (Tolerate a <=2-word fragment: 1-2 chunks are inevitably in flight
    #    when the reopen event reaches the client.)
    stray = getattr(log, "stray_after_reopen", [])
    stray_texts = [e.get("text", "") for e in stray]
    leaked = [s for s in stray_texts if "interrupt" in s.lower() or len(s.split()) >= 3]
    check("interrupt speech never transcribed", not leaked, "; ".join(leaked[:3]))

    # 5. transcript_user precedes each agent_turn (partial->final promotion).
    order_ok = True
    last_transcript_idx = -1
    for i, e in enumerate(wire):
        if e["type"] == "transcript_user":
            last_transcript_idx = i
        if e["type"] == "turn_state" and e.get("state") == "agent_turn":
            if last_transcript_idx == -1 or last_transcript_idx > i:
                order_ok = False
    check("transcript_user precedes agent_turn", order_ok)

    # 6. Honesty check: interrupt audio really was sent INSIDE the first
    #    agent window (otherwise assertion 3 proved nothing).
    a_t = next((e["t"] for e in log.events if e.get("type") == "turn_state"
                and e.get("state") == "agent_turn"), None)
    reopen_t = next((e["t"] for e in log.events if e.get("type") == "turn_state"
                     and e.get("state") == "user_turn" and a_t and e["t"] > a_t), None)
    in_window = sum(1 for e in log.events if e.get("sent") and e.get("label") == "audio:interrupt"
                    and a_t and reopen_t and a_t <= e["t"] <= reopen_t)
    check("interrupt audio sent during agent reply window", in_window >= 5,
          f"{in_window} chunks in window")

    partials = sum(1 for e in wire if e["type"] == "partial_user")
    if partials == 0:
        print("  [WARN] no partial_user events observed (AAI may finalize fast for short clips)")


def main():
    print(f"=== Voice AI strict turn-based smoke test against {BASE_URL} ===\n")
    sess = login()
    make_pro(me_id(sess))
    sess = login()  # re-login after tier change (fresh claims not needed, but cheap)

    log = None
    try:
        log = asyncio.run(drive_session(mint_ws_ticket(sess)))
    except Exception as e:
        check("session drive completed", False, f"{type(e).__name__}: {e}")
    if log is not None:
        check("session drive completed", True)
        validate(log)

    print()
    failed = [r for r in results if not r[1]]
    if failed:
        if log:
            log.dump()
        print(f"\nRESULT: FAIL ({len(failed)}/{len(results)} checks failed)")
        sys.exit(1)
    print(f"RESULT: PASS ({len(results)} checks)")
    sys.exit(0)


if __name__ == "__main__":
    main()
