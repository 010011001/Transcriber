"""Part 4 retest: API key tests 4.5-4.9 after container restart."""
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

# Generate fresh keys for basic and pro
print("Generating fresh API keys...")
code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_basic@test.com"))
basic_key = data.get("key", "")
print(f"  Basic: {basic_key[:16]}... (code={code})")

code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_pro@test.com"))
pro_key = data.get("key", "")
print(f"  Pro: {pro_key[:16]}... (code={code})")

code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_freetrial@test.com"))
freetrial_key = data.get("key", "")
print(f"  FreeTrial: {freetrial_key[:16]}... (code={code})")

# ── Test 4.5: API transcription via Basic key ──
print("\n" + "=" * 60)
print("TEST 4.5: API transcription via Basic key")
print("=" * 60)
from app.services.supabase_client import get_supabase_client
client = get_supabase_client()
cr = client.from_("profiles").select("basic_credits").eq("email", "test_basic@test.com").execute()
print(f"  Credits before: {cr.data[0] if cr.data else 'N/A'}")

code, data = http("POST", "/api/v1/transcribe/url",
    body={"url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ"},
    headers=api_hdr(basic_key), timeout=300)
print(f"  POST /api/v1/transcribe/url -> {code}")
if code == 200:
    print(f"  transcript length: {len(data.get('transcript',''))}")
    print(f"  duration_seconds: {data.get('duration_seconds')}")
    print(f"  source_name: {data.get('source_name')}")
else:
    print(f"  Response: {str(data)[:300]}")

cr = client.from_("profiles").select("basic_credits").eq("email", "test_basic@test.com").execute()
print(f"  Credits after: {cr.data[0] if cr.data else 'N/A'}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 4.6: Rate limit ──
print("\n" + "=" * 60)
print("TEST 4.6: Rate limit test (basic = 5 RPM)")
print("=" * 60)
from app.services.redis_service import get_redis_client
redis = get_redis_client()
for k in redis.keys("api_rate:*"):
    redis.delete(k)

codes = []
for i in range(7):
    code, _ = http("GET", "/api/v1/transcribe/history", headers=api_hdr(basic_key))
    codes.append(code)
    print(f"  Request {i+1}: {code}")
ok_count = sum(1 for c in codes if c == 200)
blocked = sum(1 for c in codes if c == 429)
print(f"  200s: {ok_count}, 429s: {blocked}")
print(f"  Result: {'✅ PASS' if blocked >= 1 else '❌ FAIL'}")

# ── Test 4.7: History endpoint ──
print("\n" + "=" * 60)
print("TEST 4.7: API history endpoint")
print("=" * 60)
for k in redis.keys("api_rate:*"):
    redis.delete(k)
code, data = http("GET", "/api/v1/transcribe/history", headers=api_hdr(basic_key))
print(f"  GET /api/v1/transcribe/history -> {code}")
if code == 200:
    print(f"  count: {data.get('count')}")
    for t in data.get("titles", [])[:3]:
        print(f"    - {t.get('source_name')}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")

# ── Test 4.8: Invalid API key ──
print("\n" + "=" * 60)
print("TEST 4.8: Invalid API key rejected")
print("=" * 60)
code, data = http("GET", "/api/v1/transcribe/history", headers=api_hdr("sk_live_invalidkey123"))
print(f"  -> {code}: {str(data)[:100]}")
print(f"  Result: {'✅ PASS' if code == 401 else '❌ FAIL'}")

# ── Test 4.9: Regenerate invalidates old key ──
print("\n" + "=" * 60)
print("TEST 4.9: Regenerate invalidates old key")
print("=" * 60)
old_key = basic_key
for k in redis.keys("api_rate:*"):
    redis.delete(k)

code, data = http("POST", "/auth/api-keys/generate", headers=auth("test_basic@test.com"))
new_key = data.get("key", "") if code == 200 else ""
print(f"  Regenerated: {new_key[:16]}...")

# Try old key
for k in redis.keys("api_rate:*"):
    redis.delete(k)
code, data = http("GET", "/api/v1/transcribe/history", headers=api_hdr(old_key))
print(f"  Old key -> {code}")
print(f"  Result: {'✅ PASS' if code == 401 else '❌ FAIL'}")

# Try new key
code, data = http("GET", "/api/v1/transcribe/history", headers=api_hdr(new_key))
print(f"  New key -> {code}")
print(f"  New key works: {'✅ YES' if code == 200 else '❌ NO'}")

print("\nPART 4 RETEST COMPLETE")
