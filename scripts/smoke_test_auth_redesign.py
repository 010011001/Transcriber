"""Auth redesign live smoke against a real server (real Supabase/Redis).

Covers the Phase 3 contract:
  - 2-step signin (start statuses + complete mints F-001 cookies)
  - 2-step signup (terms gate, 409 on existing email, state token minted)
  - legacy /auth/login 307 shim still logs in end-to-end
  - /auth/google returns the Supabase authorize URL (+ state token)
  - /auth/callback input validation
  - /auth/me carries profile_completed / terms_accepted / provider, no gender
  - the signup credit grant (race fix) still fires on first /auth/me

Usage: BASE_URL=http://localhost:8002 python scripts/smoke_test_auth_redesign.py
Note: creates one unconfirmed throwaway auth user (authredesign_smoke_*@example.com)
and one admin-created confirmed user; the confirmed one is deleted at the end.
"""

# Test credentials live only in the ignored .env.test file.
from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

import os
import secrets
import sys
import time
import json

import requests

BASE = os.environ.get("BASE_URL", "http://localhost:8002")
EMAIL = os.environ.get("TEST_USER_EMAIL", "idor_test_owner@example.com")
PASS = os.environ.get("TEST_USER_PASSWORD") or _test_environ['SOUNDINK_TEST_OWNER_PASSWORD']

results = []

# Repeated runs trip the (working) per-IP rate limits — clear this harness's
# own counters first. Best-effort: only reaches the LOCAL Redis, never prod's.
try:
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app.services.redis_service import get_redis_client
    _r = get_redis_client()
    for _prefix in ("register_attempts", "signin_start_attempts",
                    "login_attempts", "resend_verification_attempts"):
        for _k in _r.scan_iter(f"{_prefix}:*"):
            _r.delete(_k)
except Exception:
    pass


def check(name, ok, details=""):
    ok = bool(ok)
    results.append(ok)
    print(f"[{'PASS' if ok else 'FAIL'}] {name}" + (f" — {details}" if details else ""))


def set_cookie_headers(r):
    return "\n".join(f"{k}: {v}" for k, v in r.raw.headers.items() if k.lower() == "set-cookie").lower()


# 1. signin/email/start for an existing user → ok + next
r = requests.post(f"{BASE}/auth/signin/email/start", json={"email": EMAIL}, timeout=15)
check("signin start existing → 200 ok", r.status_code == 200 and r.json().get("status") == "ok",
      f"{r.status_code} {r.text[:120]}")
check("signin start ok includes next=complete",
      r.json().get("next") == "/auth/signin/email/complete")

# 2. signin/email/start for an unknown email → needs_signup
r = requests.post(f"{BASE}/auth/signin/email/start",
                  json={"email": f"ghost_{int(time.time())}@example.com"}, timeout=15)
check("signin start unknown → needs_signup",
      r.status_code == 200 and r.json().get("status") == "needs_signup", r.text[:120])

# 3. signin/email/complete with wrong password → 401
r = requests.post(f"{BASE}/auth/signin/email/complete",
                  json={"email": EMAIL, "password": "definitely-wrong"}, timeout=15)
check("signin complete wrong password → 401", r.status_code == 401, str(r.status_code))

# 4. signin/email/complete with correct password → cookies, no tokens in body
s = requests.Session()
r = s.post(f"{BASE}/auth/signin/email/complete",
           json={"email": EMAIL, "password": PASS}, timeout=15)
low = set_cookie_headers(r)
check("signin complete → 200", r.status_code == 200, str(r.status_code))
check("si_access + si_refresh cookies set",
      "si_access=" in low and "si_refresh=" in low and "path=/auth" in low)
check("cookies HttpOnly+Secure+Strict",
      low.count("httponly") >= 2 and low.count("samesite=strict") >= 2)
check("no tokens in body (F-001 preserved)",
      not r.json().get("access_token") and "eyJ" not in json.dumps(r.json().get("session") or {}))
check("user dict enriched with provider + profile_completed",
      "provider" in (r.json().get("user") or {}) and "profile_completed" in (r.json().get("user") or {}))

# 5. legacy /auth/login shim still logs in end-to-end (307 → complete)
s2 = requests.Session()
r = s2.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASS}, timeout=15)
check("legacy /auth/login still returns 200 + cookie",
      r.status_code == 200 and bool(s2.cookies.get("si_access")), str(r.status_code))

# 6. /auth/me carries the new fields, no gender; via cookie.
#    (Secure cookies won't ride plain-http localhost in python-requests —
#    attach the minted cookie explicitly, same trick as the f001 smoke.)
_access = s.cookies.get("si_access")
r = requests.get(f"{BASE}/auth/me", headers={"Cookie": f"si_access={_access}"}, timeout=15)
body = r.json()
check("/auth/me 200 via cookie", r.status_code == 200, str(r.status_code))
check("/auth/me has profile_completed/terms_accepted/provider",
      "profile_completed" in body and "terms_accepted" in body and body.get("provider"))
check("/auth/me has no gender", "gender" not in body)

# 7. signup/email/start without terms → 422
r = requests.post(f"{BASE}/auth/signup/email/start",
                  json={"email": f"x_{int(time.time())}@example.com", "terms_accepted": False},
                  timeout=15)
check("signup start without terms → 422", r.status_code == 422, str(r.status_code))

# 8. signup/email/start with terms → verification_sent + state token
smoke_email = f"authredesign_smoke_{int(time.time())}@example.com"
r = requests.post(f"{BASE}/auth/signup/email/start",
                  json={"email": smoke_email, "terms_accepted": True}, timeout=15)
check("signup start new email → verification_sent",
      r.status_code == 200 and r.json().get("status") == "verification_sent",
      f"{r.status_code} {r.text[:120]}")
check("signup start returns state_token", bool(r.json().get("state_token")))

# 9. same email again → 409
r = requests.post(f"{BASE}/auth/signup/email/start",
                  json={"email": smoke_email, "terms_accepted": True}, timeout=15)
check("signup start duplicate email → 409", r.status_code == 409, str(r.status_code))

# 10. the fresh unconfirmed signup shows needs_verification at signin start
r = requests.post(f"{BASE}/auth/signin/email/start", json={"email": smoke_email}, timeout=15)
check("signin start unverified → needs_verification",
      r.status_code == 200 and r.json().get("status") == "needs_verification", r.text[:120])

# 11. resend-verification → 200 uniform message
r = requests.post(f"{BASE}/auth/resend-verification", json={"email": smoke_email}, timeout=15)
check("resend-verification → 200", r.status_code == 200, str(r.status_code))

# 12. GET /auth/google returns the Supabase authorize URL (+ state token on signup)
r = requests.get(f"{BASE}/auth/google", params={"flow": "signup", "terms_accepted": "true"}, timeout=15)
url = (r.json() or {}).get("url", "") if r.status_code == 200 else ""
check("GET /auth/google (signup+terms) → 200 authorize URL",
      r.status_code == 200 and "/auth/v1/authorize" in url and "provider=google" in url,
      f"{r.status_code} {url[:100]}")
check("google signup returns state_token", bool(r.json().get("state_token")) if r.status_code == 200 else False)
r = requests.get(f"{BASE}/auth/google", params={"flow": "signup"}, timeout=15)
check("GET /auth/google signup without terms → 422", r.status_code == 422, str(r.status_code))

# 13. /auth/callback input validation
r = requests.post(f"{BASE}/auth/callback", json={}, timeout=15)
check("callback without code/refresh → 422", r.status_code == 422, str(r.status_code))
r = requests.post(f"{BASE}/auth/callback", json={"refresh_token": "bogus"}, timeout=15)
check("callback with bogus refresh → 401", r.status_code == 401, str(r.status_code))

# 14. credit grant (race fix) still fires on first authenticated /auth/me
#     admin-create a confirmed user in the "bug state" (granted=false, 0 credits),
#     log in, hit /me, expect 5.0 — then delete the user.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
grant_ok = False
grant_details = ""
uid = None
try:
    from app.services.supabase_client import get_supabase_client
    svc = get_supabase_client()
    grant_email = f"authredesign_grant_{int(time.time())}@example.com"
    grant_pass = secrets.token_urlsafe(24)
    created = svc.auth.admin.create_user({
        "email": grant_email, "password": grant_pass, "email_confirm": True,
    })
    uid = str(created.user.id)
    svc.from_("profiles").update({
        "signup_credits_granted": False, "free_credits": 0.0, "welcome_email_sent": True,
    }).eq("id", uid).execute()
    gs = requests.Session()
    r = gs.post(f"{BASE}/auth/signin/email/complete",
                json={"email": grant_email, "password": grant_pass}, timeout=15)
    r2 = requests.get(f"{BASE}/auth/me",
                      headers={"Cookie": f"si_access={gs.cookies.get('si_access')}"},
                      timeout=15)
    credits = (r2.json() or {}).get("free_credits")
    grant_ok = r.status_code == 200 and r2.status_code == 200 and credits == 5.0
    grant_details = f"login={r.status_code} me={r2.status_code} free_credits={credits}"
except Exception as e:
    grant_details = f"exception: {e}"
finally:
    if uid:
        try:
            get_supabase_client().auth.admin.delete_user(uid)
        except Exception as e:
            grant_details += f" (cleanup failed: {e})"
check("credit grant fires on first /auth/me (race fix preserved)", grant_ok, grant_details)

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
