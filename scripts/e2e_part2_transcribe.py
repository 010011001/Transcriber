"""Part 2: Transcription tests — URL transcription, cache hits, credit checks."""
import json, sys, time
from urllib.request import Request, urlopen
from urllib.error import HTTPError
sys.path.append("/app")

BASE = "http://localhost:8002"
TEST_URL = "https://www.youtube.com/watch?v=dQw4w9WgXcQ"

with open("/app/scripts/e2e_tokens.json") as f:
    tokens = json.load(f)

def http(method, path, body=None, headers=None, timeout=15):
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

def auth_hdr(email):
    return {"Authorization": f"Bearer {tokens[email]}"}

def get_credits(email):
    from app.services.supabase_client import get_supabase_client
    c = get_supabase_client()
    r = c.from_("profiles").select("free_credits, basic_credits, pro_credits").eq("email", email).execute()
    return r.data[0] if r.data else {}

def poll_redis(task_id, max_wait=300):
    """Poll Redis directly for task completion."""
    from app.services.redis_service import get_task
    start = time.time()
    while time.time() - start < max_wait:
        task = get_task(task_id)
        if task:
            st = task.get("status", "")
            if st == "completed":
                return task
            if st == "failed":
                return task
        time.sleep(3)
    return None

results = {}

# ── Test 2.1: Free Trial transcribes URL ──
print("=" * 60)
print("TEST 2.1: Free Trial transcribes URL")
print("=" * 60)
credits_before = get_credits("test_freetrial@test.com")
print(f"  Credits before: free={credits_before.get('free_credits')}")

code, data = http("POST", "/transcribe/url", {"video_url": TEST_URL}, headers=auth_hdr("test_freetrial@test.com"))
print(f"  POST /transcribe/url -> {code}")
task_id_21 = data.get("task_id", "")
print(f"  task_id: {task_id_21}")
results["task_id_21"] = task_id_21

if code == 200 and task_id_21:
    print(f"  Polling Redis for {task_id_21}...")
    task = poll_redis(task_id_21)
    if task:
        print(f"  Status: {task.get('status')}")
        t = task.get('transcript', '')
        print(f"  Transcript length: {len(t)}")
    else:
        print(f"  ⚠️ Task did not complete in 5 min")
else:
    print(f"  Response: {str(data)[:200]}")

credits_after = get_credits("test_freetrial@test.com")
print(f"  Credits after: free={credits_after.get('free_credits')}")
deducted = credits_before.get('free_credits',0) - credits_after.get('free_credits',0)
print(f"  Credits deducted: {deducted}")
print(f"  Result: {'✅ PASS' if code == 200 and task_id_21 else '❌ FAIL'}")

# Wait for the dedup lock to clear
time.sleep(2)

# ── Test 2.2: Free user (expired trial) transcribes same URL ──
print("\n" + "=" * 60)
print("TEST 2.2: Free user (expired trial) transcribes same URL")
print("=" * 60)
credits_before = get_credits("test_free@test.com")
print(f"  Credits before: free={credits_before.get('free_credits')}")

code, data = http("POST", "/transcribe/url", {"video_url": TEST_URL}, headers=auth_hdr("test_free@test.com"))
print(f"  POST /transcribe/url -> {code}")
task_id_22 = data.get("task_id", "")
print(f"  task_id: {task_id_22}")
print(f"  Same as 2.1? {task_id_22 == task_id_21}")

if code == 200 and task_id_22:
    task = poll_redis(task_id_22)
    print(f"  Status: {task.get('status') if task else 'timeout'}")

credits_after = get_credits("test_free@test.com")
print(f"  Credits after: free={credits_after.get('free_credits')}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")
results["task_id_22"] = task_id_22

time.sleep(2)

# ── Test 2.3: Basic user transcribes same URL ──
print("\n" + "=" * 60)
print("TEST 2.3: Basic user transcribes same URL")
print("=" * 60)
credits_before = get_credits("test_basic@test.com")
print(f"  Credits before: basic={credits_before.get('basic_credits')}")

code, data = http("POST", "/transcribe/url", {"video_url": TEST_URL}, headers=auth_hdr("test_basic@test.com"))
print(f"  POST /transcribe/url -> {code}")
task_id_23 = data.get("task_id", "")
print(f"  task_id: {task_id_23}")

if code == 200 and task_id_23:
    task = poll_redis(task_id_23)
    print(f"  Status: {task.get('status') if task else 'timeout'}")

credits_after = get_credits("test_basic@test.com")
print(f"  Credits after: basic={credits_after.get('basic_credits')}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")
results["task_id_23"] = task_id_23

time.sleep(2)

# ── Test 2.4: Pro user transcribes same URL ──
print("\n" + "=" * 60)
print("TEST 2.4: Pro user transcribes same URL")
print("=" * 60)
credits_before = get_credits("test_pro@test.com")
print(f"  Credits before: pro={credits_before.get('pro_credits')}")

code, data = http("POST", "/transcribe/url", {"video_url": TEST_URL}, headers=auth_hdr("test_pro@test.com"))
print(f"  POST /transcribe/url -> {code}")
task_id_24 = data.get("task_id", "")
print(f"  task_id: {task_id_24}")

if code == 200 and task_id_24:
    task = poll_redis(task_id_24)
    print(f"  Status: {task.get('status') if task else 'timeout'}")

credits_after = get_credits("test_pro@test.com")
print(f"  Credits after: pro={credits_after.get('pro_credits')}")
print(f"  Result: {'✅ PASS' if code == 200 else '❌ FAIL'}")
results["task_id_24"] = task_id_24

# ── Test 2.5: Insufficient credits rejection ──
print("\n" + "=" * 60)
print("TEST 2.5: Insufficient credits rejection")
print("=" * 60)
from app.services.supabase_client import get_supabase_client
client = get_supabase_client()
client.from_("profiles").update({"free_credits": 0}).eq("email", "test_freetrial@test.com").execute()
print(f"  Set free_credits=0")

code, data = http("POST", "/transcribe/url",
    {"video_url": "https://www.youtube.com/watch?v=9bZkp7q19f0"},
    headers=auth_hdr("test_freetrial@test.com"))
print(f"  POST /transcribe/url -> {code}")
print(f"  Response: {str(data)[:300]}")
print(f"  Result: {'✅ PASS' if code in (402, 400, 403) else '❌ FAIL'}")

client.from_("profiles").update({"free_credits": 20}).eq("email", "test_freetrial@test.com").execute()
print(f"  Reset free_credits=20")

with open("/app/scripts/e2e_results.json", "w") as f:
    json.dump(results, f)
print("\nPART 2 COMPLETE")
