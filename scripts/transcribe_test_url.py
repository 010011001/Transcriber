#!/usr/bin/env python3
"""One-off: transcribe URL and print status."""
import json
import sys
import time

import httpx

API = sys.argv[1] if len(sys.argv) > 1 else "https://api.soundinked.com"
EMAIL = sys.argv[2]
PASSWORD = sys.argv[3]
URL = sys.argv[4]

client = httpx.Client(timeout=120.0, follow_redirects=True)

login = client.post(f"{API}/auth/login", json={"email": EMAIL, "password": PASSWORD})
print("LOGIN", login.status_code, flush=True)
if login.status_code != 200:
    print(login.text[:800], flush=True)
    sys.exit(1)

token = login.json()["access_token"]
headers = {"Authorization": f"Bearer {token}"}

me = client.get(f"{API}/auth/me", headers=headers)
profile = me.json()
print(
    "BEFORE",
    {k: profile.get(k) for k in ["free_credits", "basic_credits", "pro_credits", "subscription_tier"]},
    flush=True,
)

r = client.post(f"{API}/transcribe/url", headers=headers, json={"video_url": URL})
print("TRANSCRIBE", r.status_code, flush=True)
try:
    body = r.json()
except Exception:
    body = {"raw": r.text[:800]}
print("BODY", json.dumps(body, indent=2)[:3000], flush=True)

if r.status_code not in (200, 201):
    sys.exit(2)

task_id = body.get("task_id")
if not task_id:
    sys.exit(3)

deadline = time.time() + 900
last = None
while time.time() < deadline:
    s = client.get(f"{API}/status/{task_id}", headers=headers)
    if s.status_code != 200:
        print("STATUS ERR", s.status_code, s.text[:300], flush=True)
        time.sleep(3)
        continue
    data = s.json()
    st = data.get("status")
    step = data.get("step")
    err = data.get("error")
    if (st, step) != last:
        print(f"  status={st} step={step} err={err}", flush=True)
        last = (st, step)
    if st == "completed":
        print("COMPLETED duration_seconds=", data.get("duration_seconds"), flush=True)
        print("updated_balance=", data.get("updated_balance"), flush=True)
        print("transcript_len=", len(data.get("transcript") or ""), flush=True)
        break
    if st == "failed":
        print("FAILED", err, flush=True)
        break
    time.sleep(3)
else:
    print("TIMEOUT", flush=True)

me2 = client.get(f"{API}/auth/me", headers=headers)
print(
    "AFTER",
    {k: me2.json().get(k) for k in ["free_credits", "basic_credits", "pro_credits", "subscription_tier"]},
    flush=True,
)
