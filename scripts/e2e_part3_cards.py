"""Part 3: Studio AI card tests."""
import json, sys, time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.append("/app")

BASE = "http://localhost:8002"

with open("/app/scripts/e2e_tokens.json") as f:
    tokens = json.load(f)
with open("/app/scripts/e2e_results.json") as f:
    results = json.load(f)

TASK_ID = results["task_id_21"]

def http(method, path, body=None, headers=None, timeout=60):
    url = f"{BASE}{path}"
    data = json.dumps(body).encode() if body else None
    hdrs = {"Content-Type": "application/json"}
    if headers:
        hdrs.update(headers)
    req = Request(url, data=data, headers=hdrs, method=method)
    try:
        resp = urlopen(req, timeout=timeout)
        return resp.status, json.loads(resp.read())
    except HTTPError as e:
        try:
            return e.code, json.loads(e.read())
        except:
            return e.code, {"error": str(e)}

def auth(email):
    return {"Authorization": f"Bearer {tokens[email]}"}

print(f"Using task_id from Test 2.1: {TASK_ID}")

# ── Test 3.1: Free Trial can access detect-type ──
print("\n" + "=" * 60)
print("TEST 3.1: Free Trial — detect-type")
print("=" * 60)
code, data = http("GET", f"/generate/detect-type/{TASK_ID}", headers=auth("test_freetrial@test.com"), timeout=120)
print(f"  GET /generate/detect-type/{TASK_ID} -> {code}")
if code == 200:
    print(f"  content_type: {data.get('content_type')}")
    print(f"  confidence: {data.get('confidence')}")
    cards = data.get('cards', [])
    print(f"  cards count: {len(cards)}")
    print(f"  cards: {[c.get('card_id') for c in cards][:5]}")
else:
    print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 3.2: Free (expired trial) cannot access card ──
print("\n" + "=" * 60)
print("TEST 3.2: Free (expired trial) — card/summary (should be blocked)")
print("=" * 60)
code, data = http("GET", f"/generate/card/{TASK_ID}/summary", headers=auth("test_free@test.com"), timeout=120)
print(f"  GET /generate/card/{TASK_ID}/summary -> {code}")
print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 403 else '❌ FAIL'}")

# ── Test 3.3: Basic user generates a card ──
print("\n" + "=" * 60)
print("TEST 3.3: Basic user — card/summary (should generate)")
print("=" * 60)
code, data = http("GET", f"/generate/card/{TASK_ID}/summary", headers=auth("test_basic@test.com"), timeout=120)
print(f"  GET /generate/card/{TASK_ID}/summary -> {code}")
if code == 200:
    nvg = data.get("new_version_generated")
    vers = data.get("versions", [])
    print(f"  new_version_generated: {nvg}")
    print(f"  versions count: {len(vers)}")
    if vers:
        print(f"  content preview: {vers[0].get('content','')[:100]}")
else:
    print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 3.4: Free Trial gets cached card ──
print("\n" + "=" * 60)
print("TEST 3.4: Free Trial — card/summary (should be cached)")
print("=" * 60)
code, data = http("GET", f"/generate/card/{TASK_ID}/summary", headers=auth("test_freetrial@test.com"), timeout=120)
print(f"  GET /generate/card/{TASK_ID}/summary -> {code}")
if code == 200:
    nvg = data.get("new_version_generated")
    print(f"  new_version_generated: {nvg}")
    print(f"  Result: {'✅ PASS' if nvg == False else '❌ FAIL (expected cached)'}")
else:
    print(f"  Response: {str(data)[:200]}")
    print(f"  Result: ❌ FAIL")

# ── Test 3.5: Pro user also gets cached ──
print("\n" + "=" * 60)
print("TEST 3.5: Pro user — card/summary (should be cached)")
print("=" * 60)
code, data = http("GET", f"/generate/card/{TASK_ID}/summary", headers=auth("test_pro@test.com"), timeout=120)
print(f"  GET /generate/card/{TASK_ID}/summary -> {code}")
if code == 200:
    nvg = data.get("new_version_generated")
    print(f"  new_version_generated: {nvg}")
    print(f"  Result: {'✅ PASS' if nvg == False else '❌ FAIL (expected cached)'}")
else:
    print(f"  Response: {str(data)[:200]}")
    print(f"  Result: ❌ FAIL")

# ── Test 3.6: Card version preference ──
print("\n" + "=" * 60)
print("TEST 3.6: Card version preference")
print("=" * 60)
code, data = http("POST", f"/generate/card-preference/{TASK_ID}/summary",
    body={"version": 1}, headers=auth("test_basic@test.com"))
print(f"  POST card-preference -> {code}: {str(data)[:100]}")

code, data = http("GET", f"/generate/card-versions/{TASK_ID}/summary", headers=auth("test_basic@test.com"))
print(f"  GET card-versions -> {code}")
if code == 200:
    ulv = data.get("user_last_version")
    print(f"  user_last_version: {ulv}")
    print(f"  Result: {'✅ PASS' if ulv == 1 else '❌ FAIL'}")
else:
    print(f"  Response: {str(data)[:200]}")
    print(f"  Result: ❌ FAIL")

# Verify DB
print("\n  Checking generated_outputs DB...")
from app.services.supabase_client import get_supabase_client
client = get_supabase_client()
r = client.from_("generated_outputs").select("transcription_id, card_id, version").eq("card_id", "summary").order("created_at", desc=True).limit(5).execute()
for row in (r.data or []):
    print(f"    card_id={row['card_id']} version={row['version']} tid={row['transcription_id'][:12]}...")

r2 = client.from_("user_card_preferences").select("card_id, last_version, updated_at").order("updated_at", desc=True).limit(5).execute()
for row in (r2.data or []):
    print(f"    pref: card={row['card_id']} ver={row['last_version']} at={row['updated_at']}")

print("\nPART 3 COMPLETE")
