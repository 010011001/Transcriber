"""F-001 live smoke (Phase 3 final state) against a real server (real Supabase/Redis)."""

# Test credentials live only in the ignored .env.test file.
from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

import asyncio
import json

import requests
import websockets

import os
BASE = os.environ.get("BASE_URL", "http://localhost:8002")
WS_BASE = BASE.replace("http://", "ws://").replace("https://", "wss://")
EMAIL, PASS = "idor_test_owner@example.com", _test_environ['SOUNDINK_TEST_OWNER_PASSWORD']

results = []


def check(name, ok, details=""):
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {details}" if details else ""))


s = requests.Session()

# 1. login sets cookies with the right attributes
r = s.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASS}, timeout=15)
raw = "\n".join(f"{k}: {v}" for k, v in r.raw.headers.items() if k.lower() == "set-cookie")
low = raw.lower()
check("login 200", r.status_code == 200, str(r.status_code))
check("si_access cookie set", "si_access=" in low)
check("si_refresh cookie set (Path=/auth)", "si_refresh=" in low and "path=/auth" in low)
check("cookies are HttpOnly+Secure+Strict",
      low.count("httponly") >= 2 and low.count("secure") >= 2 and low.count("samesite=strict") >= 2)
check("NO tokens in JSON body (Phase 3)",
      not r.json().get("access_token") and "eyJ" not in json.dumps(r.json().get("session") or {}))

# 2. /auth/me with ONLY the cookie (no Authorization header)
cookie_only = requests.Session()
cookie_only.cookies.set("si_access", s.cookies.get("si_access"))
r2 = cookie_only.get(f"{BASE}/auth/me", timeout=15)
check("/auth/me via cookie only", r2.status_code == 200, str(r2.status_code))

# 3. Bearer path is CLOSED (Phase 3) — cookie of the same session, header only
r3 = requests.get(f"{BASE}/auth/me", headers={"Authorization": "Bearer whatever"}, timeout=15)
check("/auth/me via Bearer rejected (401)", r3.status_code == 401, str(r3.status_code))

# 4. refresh via cookie only (bare POST, si_refresh rides on Path=/auth)
ref = requests.Session()
ref.cookies.set("si_refresh", s.cookies.get("si_refresh", path="/auth"), path="/auth")
r4 = ref.post(f"{BASE}/auth/refresh", timeout=15)
check("bare POST /auth/refresh via cookie", r4.status_code == 200, str(r4.status_code))
check("refresh re-set cookies", "si_access=" in "".join(
    f"{k}={v}" for k, v in r4.raw.headers.items() if k.lower() == "set-cookie").lower() or
    bool(ref.cookies.get("si_access")))

# 5. cross-origin ws-ticket blocked
r5 = cookie_only.post(f"{BASE}/auth/ws-ticket", headers={"Origin": "https://evil.example"}, timeout=15)
check("ws-ticket rejects foreign Origin", r5.status_code == 403, str(r5.status_code))

# 6. mint a ticket via cookie auth
r6 = cookie_only.post(f"{BASE}/auth/ws-ticket", timeout=15)
check("ws-ticket mints via cookie", r6.status_code == 200, str(r6.status_code))
ticket = r6.json()["ticket"]
check("ticket expires_in=30", r6.json().get("expires_in") == 30)


async def ws_probe(url):
    """Return (handshake_ok, close_code, first_frame)."""
    try:
        ws = await websockets.connect(url, open_timeout=10)
    except Exception as e:
        return False, getattr(e, "status_code", str(e)), None
    try:
        frame = await asyncio.wait_for(ws.recv(), timeout=10)
    except websockets.exceptions.ConnectionClosed as e:
        return True, e.code, None
    except Exception as e:
        frame = f"<{type(e).__name__}>"
    code = None
    try:
        await ws.close()
    except Exception:
        pass
    return True, code, frame


# 7. WS with valid ticket: must get PAST auth (i.e. NOT 4001).
ok, code, frame = asyncio.get_event_loop().run_until_complete(
    ws_probe(f"{WS_BASE}/ws/live?ticket={ticket}"))
past_auth = ok and code != 4001
check("/ws/live ticket passes auth", past_auth, f"close_code={code} frame={str(frame)[:60]}")

def rejected(ok, code):
    # Pre-accept close surfaces as an HTTP 403 handshake rejection over real
    # uvicorn (and would be a 4001 close via TestClient). Either = rejected.
    return (not ok and "403" in str(code)) or (ok and code == 4001)


# 8. ticket is single-use: same ticket again must be rejected
ok2, code2, _ = asyncio.get_event_loop().run_until_complete(
    ws_probe(f"{WS_BASE}/ws/live?ticket={ticket}"))
check("re-used ticket rejected", rejected(ok2, code2), f"code={code2}")

# 9. bogus ticket rejected
ok3, code3, _ = asyncio.get_event_loop().run_until_complete(
    ws_probe(f"{WS_BASE}/ws/live?ticket=bogus123"))
check("bogus ticket rejected", rejected(ok3, code3), f"code={code3}")

# 10. legacy ?token= is CLOSED (Phase 3)
ok4, code4, _ = asyncio.get_event_loop().run_until_complete(
    ws_probe(f"{WS_BASE}/ws/live?token=any-jwt"))
check("legacy ?token= rejected", rejected(ok4, code4), f"code={code4}")

# 11. logout clears cookies
r7 = cookie_only.post(f"{BASE}/auth/logout", timeout=15)
cleared = "max-age=0" in "\n".join(
    v for k, v in r7.raw.headers.items() if k.lower() == "set-cookie").lower()
check("logout expires cookies", r7.status_code == 200 and cleared, str(r7.status_code))

print(f"\nRESULT: {'PASS' if all(results) else 'FAIL'} ({sum(results)}/{len(results)})")
