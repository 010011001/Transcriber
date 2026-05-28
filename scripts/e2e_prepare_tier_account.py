#!/usr/bin/env python3
"""Create or refresh a tier test account with 100 credits.

Run inside API container (Supabase profile update):
  docker exec -w /app -e PYTHONPATH=/app -e E2E_API_URL=https://api.soundinked.com transcriber_api python3 scripts/e2e_prepare_tier_account.py free
"""
import json
import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path

import httpx

from app.services.supabase_client import get_supabase_client

BASE = os.getenv("E2E_API_URL", "http://localhost:8002").rstrip("/")
TIER = sys.argv[1] if len(sys.argv) > 1 else "free"
RUN_ID = sys.argv[2] if len(sys.argv) > 2 else datetime.now(timezone.utc).strftime("%Y%m%d%H%M%S")

PASSWORD = 'REDACTED_PRIVATE_CREDENTIAL'
EMAIL = f"e2e_{TIER}_{RUN_ID}@soundinked-test.com"
PAST_TRIAL = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()

TIER_UPDATES = {
    "free": {
        "subscription_tier": "free",
        "free_credits": 100.0,
        "basic_credits": 0.0,
        "pro_credits": 0.0,
        "trial_ends_at": PAST_TRIAL,
    },
    "basic": {
        "subscription_tier": "basic",
        "free_credits": 0.0,
        "basic_credits": 100.0,
        "pro_credits": 0.0,
        "trial_ends_at": PAST_TRIAL,
    },
    "pro": {
        "subscription_tier": "pro",
        "free_credits": 0.0,
        "basic_credits": 0.0,
        "pro_credits": 100.0,
        "trial_ends_at": PAST_TRIAL,
    },
}

if TIER not in TIER_UPDATES:
    print(json.dumps({"error": f"Unknown tier {TIER}"}))
    sys.exit(1)

client = httpx.Client(timeout=60.0, base_url=BASE)

register_payload = {
    "email": EMAIL,
    "password": PASSWORD,
    "full_name": f"E2E {TIER.title()} User",
    "birthdate": "2000-01-01",
    "gender": "Other",
}

token = None
user_id = None

reg = client.post("/auth/register", json=register_payload)
if reg.status_code == 200:
    data = reg.json()
    token = data.get("access_token")
    user_id = data.get("user", {}).get("id")
else:
    login = client.post("/auth/login", json={"email": EMAIL, "password": PASSWORD})
    if login.status_code != 200:
        print(json.dumps({"error": "register/login failed", "register": reg.text, "login": login.text}))
        sys.exit(1)
    data = login.json()
    token = data.get("access_token")
    user_id = data.get("user", {}).get("id")

if not token or not user_id:
    print(json.dumps({"error": "missing token or user_id"}))
    sys.exit(1)

sb = get_supabase_client()
update = TIER_UPDATES[TIER]
sb.from_("profiles").update(update).eq("id", user_id).execute()

me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
profile = me.json() if me.status_code == 200 else {}

out = {
    "tier": TIER,
    "email": EMAIL,
    "password": PASSWORD,
    "user_id": user_id,
    "token": token,
    "profile": profile,
    "total_credits": (
        float(profile.get("free_credits", 0))
        + float(profile.get("basic_credits", 0))
        + float(profile.get("pro_credits", 0))
    ),
}

out_dir = Path("/app/tests/e2e_accounts")
out_dir.mkdir(parents=True, exist_ok=True)
out_path = out_dir / f"{TIER}.json"
out_path.write_text(json.dumps(out, indent=2))
print(json.dumps({k: out[k] for k in out if k != "token"}))
