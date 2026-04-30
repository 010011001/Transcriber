"""Part 4: API Key tests — generation, auth, rate limits, history."""
import json, sys, time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.append("/app")

BASE = "http://localhost:8002"

with open("/app/scripts/e2e_tokens.json") as f:
    tokens = json.load(f)

def http(method, path, body=None, headers=None, timeout=120):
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

def api_hdr(key):
    return {"X-API-Key": key}

api_keys = {}

# ── Test 4.1: Free user cannot generate API key ──
print("=" * 60)
print("TEST 4.1: Free user (expired trial) cannot generate API key")
print("=" * 60)
code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_free@test.com"))
print(f"  POST /auth/api-keys/generate -> {code}")
print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 403 else '❌ FAIL'}")

# ── Test 4.2: Free Trial can generate API key ──
print("\n" + "=" * 60)
print("TEST 4.2: Free Trial generates API key")
print("=" * 60)
code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_freetrial@test.com"))
print(f"  POST /auth/api-keys/generate -> {code}")
if code == 200:
    key = data.get("key", "")
    api_keys["freetrial"] = key
    print(f"  key prefix: {key[:12]}...")
    print(f"  starts with sk_live_: {key.startswith('sk_live_')}")
else:
    print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 4.3: Basic user generates API key ──
print("\n" + "=" * 60)
print("TEST 4.3: Basic user generates API key")
print("=" * 60)
code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_basic@test.com"))
print(f"  POST /auth/api-keys/generate -> {code}")
if code == 200:
    key = data.get("key", "")
    api_keys["basic"] = key
    print(f"  key prefix: {key[:12]}...")
else:
    print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 4.4: Pro user generates API key ──
print("\n" + "=" * 60)
print("TEST 4.4: Pro user generates API key")
print("=" * 60)
code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_pro@test.com"))
print(f"  POST /auth/api-keys/generate -> {code}")
if code == 200:
    key = data.get("key", "")
    api_keys["pro"] = key
    print(f"  key prefix: {key[:12]}...")
else:
    print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 4.5: API transcription via Basic key (cache hit) ──
print("\n" + "=" * 60)
print("TEST 4.5: API transcription via Basic key")
print("=" * 60)
from app.services.supabase_client import get_supabase_client
client = get_supabase_client()
cr_before = client.from_("profiles").select("basic_credits").eq("email", "test_basic@test.com").execute()
print(f"  Credits before: {cr_before.data[0] if cr_before.data else 'N/A'}")

code, data = http("POST", "/api/v1/transcribe/url",
    body={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    headers=api_hdr(api_keys.get("basic", "")), timeout=300)
print(f"  POST /api/v1/transcribe/url -> {code}")
if code == 200:
    print(f"  transcript length: {len(data.get('transcript',''))}")
    print(f"  duration_seconds: {data.get('duration_seconds')}")
    print(f"  source_name: {data.get('source_name')}")
else:
    print(f"  Response: {str(data)[:300]}")

cr_after = client.from_("profiles").select("basic_credits").eq("email", "test_basic@test.com").execute()
print(f"  Credits after: {cr_after.data[0] if cr_after.data else 'N/A'}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 4.6: Rate limit (5 RPM for basic) ──
print("\n" + "=" * 60)
print("TEST 4.6: Rate limit test (basic = 5 RPM)")
print("=" * 60)
# Flush rate limit keys first
from app.services.redis_service import get_redis_client
redis = get_redis_client()
for k in redis.keys("ratelimit:*"):
    redis.delete(k)

codes = []
for i in range(7):
    code, _ = http("GET", "/api/v1/transcribe/history", headers=api_hdr(api_keys.get("basic", "")))
    codes.append(code)
    print(f"  Request {i+1}: {code}")

passed_count = sum(1 for c in codes if c == 200)
blocked_count = sum(1 for c in codes if c == 429)
print(f"  200s: {passed_count}, 429s: {blocked_count}")
print(f"  Result: {'✅ PASS' if blocked_count >= 1 else '❌ FAIL (no rate limit hit)'}")

# ── Test 4.7: History endpoint ──
print("\n" + "=" * 60)
print("TEST 4.7: API history endpoint")
print("=" * 60)
# Flush rate limit so we can call again
for k in redis.keys("ratelimit:*"):
    redis.delete(k)
code, data = http("GET", "/api/v1/transcribe/history", headers=api_hdr(api_keys.get("basic", "")))
print(f"  GET /api/v1/transcribe/history -> {code}")
if code == 200:
    print(f"  count: {data.get('count')}")
    titles = data.get("titles", [])
    for t in titles[:3]:
        print(f"    - {t.get('source_name')}")
else:
    print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 4.8: Invalid API key rejected ──
print("\n" + "=" * 60)
print("TEST 4.8: Invalid API key rejected")
print("=" * 60)
code, data = http("GET", "/api/v1/transcribe/history", headers=api_hdr("sk_live_invalidkey123"))
print(f"  GET /api/v1/transcribe/history -> {code}")
print(f"  Response: {str(data)[:200]}")
print(f"  Result: {'✅ PASS' if code == 401 else '❌ FAIL'}")

# ── Test 4.9: Regenerate invalidates old key ──
print("\n" + "=" * 60)
print("TEST 4.9: Regenerate invalidates old key")
print("=" * 60)
old_key = api_keys.get("basic", "")
print(f"  Old key: {old_key[:12]}...")

# Flush rate limits
for k in redis.keys("ratelimit:*"):
    redis.delete(k)

code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_basic@test.com"))
print(f"  Regenerate -> {code}")
if code == 200:
    new_key = data.get("key", "")
    api_keys["basic"] = new_key
    print(f"  New key: {new_key[:12]}...")

# Try old key
code, data = http("GET", "/api/v1/transcribe/history", headers=api_hdr(old_key))
print(f"  Old key test -> {code}")
print(f"  Result: {'✅ PASS' if code == 401 else '❌ FAIL'}")

# Save api keys
with open("/app/scripts/e2e_apikeys.json", "w") as f:
    json.dump(api_keys, f)

print("\nPART 4 COMPLETE")
