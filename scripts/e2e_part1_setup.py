"""Part 1: Register 4 test accounts, set tiers/credits, get JWT tokens."""
import json, sys, os
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.append("/app")

BASE = "http://localhost:8002"

def http(method, path, body=None, headers=None):
    url = f"{BASE}{path}"
    data = json.dumps(body).encode() if body else None
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = Request(url, data=data, headers=hdrs, method=method)
    try:
        resp = urlopen(req, timeout=15)
        return resp.status, json.loads(resp.read())
    except HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except:
            return e.code, {"error": str(e)}

ACCOUNTS = [
    {"email": "test_freetrial@test.com", "full_name": "Test FreeTrial"},
    {"email": "test_free@test.com", "full_name": "Test Free"},
    {"email": "test_basic@test.com", "full_name": "Test Basic"},
    {"email": "test_pro@test.com", "full_name": "Test Pro"},
]

print("=" * 60)
print("STEP 1: REGISTERING ACCOUNTS")
print("=" * 60)
for acc in ACCOUNTS:
    code, data = http("POST", "/auth/register", {
        "email": acc["email"], "password": 'REDACTED_PRIVATE_CREDENTIAL',
        "full_name": acc["full_name"], "birthdate": "1990-01-01", "gender": "other"
    })
    uid = data.get("user", {}).get("id", "N/A") if isinstance(data, dict) else "N/A"
    print(f"  {'✅' if code==200 else '⚠️ '} {acc['email']} -> {code}, user_id: {uid}")

print("\n" + "=" * 60)
print("STEP 2: SETTING TIERS & CREDITS")
print("=" * 60)
from app.services.supabase_client import get_supabase_client
client = get_supabase_client()
from datetime import datetime, timezone, timedelta

configs = {
    "test_freetrial@test.com": {"subscription_tier": "free", "free_credits": 20.0, "basic_credits": 0.0, "pro_credits": 0.0,
                                 "trial_ends_at": (datetime.now(timezone.utc) + timedelta(days=7)).isoformat()},
    "test_free@test.com": {"subscription_tier": "free", "free_credits": 20.0, "basic_credits": 0.0, "pro_credits": 0.0,
                            "trial_ends_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()},
    "test_basic@test.com": {"subscription_tier": "basic", "free_credits": 0.0, "basic_credits": 20.0, "pro_credits": 0.0,
                             "trial_ends_at": None},
    "test_pro@test.com": {"subscription_tier": "pro", "free_credits": 0.0, "basic_credits": 0.0, "pro_credits": 20.0,
                           "trial_ends_at": None},
}
for email, cfg in configs.items():
    try:
        client.from_("profiles").update(cfg).eq("email", email).execute()
        print(f"  ✅ {email} -> tier={cfg['subscription_tier']}")
    except Exception as e:
        print(f"  ❌ {email} -> {e}")

print("\n" + "=" * 60)
print("STEP 3: VERIFY SETUP")
print("=" * 60)
res = client.from_("profiles").select(
    "email, subscription_tier, free_credits, basic_credits, pro_credits, trial_ends_at"
).in_("email", list(configs.keys())).order("email").execute()
for row in (res.data or []):
    t = row.get("trial_ends_at")
    trial = "active" if t and datetime.fromisoformat(str(t).replace("Z","+00:00")) > datetime.now(timezone.utc) else "expired/none"
    print(f"  {row['email']:30} tier={row['subscription_tier']:6} free={row['free_credits']} basic={row['basic_credits']} pro={row['pro_credits']} trial={trial}")

print("\n" + "=" * 60)
print("STEP 4: LOGIN & GET JWT TOKENS")
print("=" * 60)
tokens = {}
for acc in ACCOUNTS:
    code, data = http("POST", "/auth/login", {"email": acc["email"], "password": 'REDACTED_PRIVATE_CREDENTIAL'})
    if code == 200:
        token = data.get("access_token", "")
        tokens[acc["email"]] = token
        print(f"  ✅ {acc['email']} -> token OK (len={len(token)})")
    else:
        print(f"  ❌ {acc['email']} -> {code}: {str(data)[:100]}")

with open("/app/scripts/e2e_tokens.json", "w") as f:
    json.dump(tokens, f)
print(f"\n  Saved {len(tokens)} tokens to e2e_tokens.json")
print("\nPART 1 COMPLETE ✅")
