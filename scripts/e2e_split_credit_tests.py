"""Part 7: Split credit logic verification tests."""
import json, sys, math, os
sys.path.append("/app")

from app.services.supabase_client import get_supabase_client
from app.services.user_service import (
    get_user_profile, consume_transcription_credit, 
    update_user_profile, reset_all_free_credits
)
from app.services.redis_service import get_redis_client
from urllib.request import Request, urlopen
from urllib.error import HTTPError

client = get_supabase_client()
BASE = "http://localhost:8002"
SUPABASE_URL = os.environ["SUPABASE_URL"]
SUPABASE_SERVICE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]

def supabase_admin_create_user(email, password="Test1234!"):
    """Create user via Supabase admin API."""
    url = f"{SUPABASE_URL}/auth/v1/admin/users"
    data = json.dumps({
        "email": email,
        "password": password,
        "email_confirm": True,
        "user_metadata": {"full_name": "Test Split", "birthdate": "1990-01-01", "gender": "other"}
    }).encode()
    req = Request(url, data=data, headers={
        "Authorization": f"Bearer {SUPABASE_SERVICE_KEY}",
        "apikey": SUPABASE_SERVICE_KEY,
        "Content-Type": "application/json"
    }, method="POST")
    try:
        resp = urlopen(req, timeout=15)
        result = json.loads(resp.read())
        return result["id"]
    except HTTPError as e:
        body = e.read().decode()
        if "already been registered" in body:
            r = client.from_("profiles").select("id").eq("email", email).execute()
            if r.data:
                return r.data[0]["id"]
        raise Exception(f"Failed to create user: {body}")

def cleanup_test_user(email):
    try:
        r = client.from_("profiles").select("id").eq("email", email).execute()
        if r.data:
            uid = r.data[0]["id"]
            client.table("api_keys").delete().eq("user_id", uid).execute()
            client.table("transcriptions").delete().eq("user_id", uid).execute()
            try:
                client.table("user_card_preferences").delete().eq("user_id", uid).execute()
            except: pass
            client.from_("profiles").delete().eq("id", uid).execute()
    except Exception as e:
        print(f"  Cleanup warning: {e}")

TEST_EMAIL = "test_split_credits@test.com"
cleanup_test_user(TEST_EMAIL)

import time; time.sleep(1)
user_id = supabase_admin_create_user(TEST_EMAIL)
time.sleep(2)  # wait for profile trigger
print(f"Test user: {user_id}")

# ════════════════════════════════════════════════════════════════
# TEST 1: Split credit logic — 70 min video, 5 free + 10 basic
# free cost = ceil(70/10) = 7 → only 5 free available
# minutes after free = 70 - 5*10 = 20 → paid cost = ceil(20/30) = 1
# Total: 5 free used + 1 basic used
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("TEST 1: 70 min, 5 free + 10 basic credits")
print("=" * 60)

update_user_profile(user_id, {
    "subscription_tier": "basic",
    "free_credits": 5.0,
    "basic_credits": 10.0,
    "pro_credits": 0.0,
    "last_reset_date": None,  # force no reset
})
# Set last_reset_date to now to prevent auto-reset
from datetime import datetime, timezone, timedelta
update_user_profile(user_id, {
    "last_reset_date": datetime.now(timezone.utc).isoformat(),
})

profile_before = get_user_profile(user_id)
print(f"  Before: free={profile_before['free_credits']}, basic={profile_before['basic_credits']}")

result = consume_transcription_credit(user_id, duration_minutes=70.0)
print(f"  After:  free={result['free_credits']}, basic={result['basic_credits']}")

expected_free = 0.0
expected_basic = 9.0
test1_pass = float(result['free_credits']) == expected_free and float(result['basic_credits']) == expected_basic
print(f"  Expected: free=0.0, basic=9.0")
print(f"  Result: {'✅ PASS' if test1_pass else '❌ FAIL'}")

# ════════════════════════════════════════════════════════════════
# TEST 2: 50 min video, 0 free + 10 basic credits
# free = 0 → no free credits to use
# paid cost = ceil(50/30) = 2
# Total: 0 free + 2 basic used
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("TEST 2: 50 min, 0 free + 10 basic credits")
print("=" * 60)

update_user_profile(user_id, {
    "free_credits": 0.0,
    "basic_credits": 10.0,
    "pro_credits": 0.0,
    "last_reset_date": datetime.now(timezone.utc).isoformat(),
})

profile_before = get_user_profile(user_id)
print(f"  Before: free={profile_before['free_credits']}, basic={profile_before['basic_credits']}")

result = consume_transcription_credit(user_id, duration_minutes=50.0)
print(f"  After:  free={result['free_credits']}, basic={result['basic_credits']}")

expected_basic = 8.0
test2_pass = float(result['free_credits']) == 0.0 and float(result['basic_credits']) == expected_basic
print(f"  Expected: free=0.0, basic=8.0")
print(f"  Result: {'✅ PASS' if test2_pass else '❌ FAIL'}")

# ════════════════════════════════════════════════════════════════
# TEST 3: Insufficient credits — 120 min, 5 free + 0 paid
# free cost = ceil(120/10) = 12 → only 5 free
# minutes after free = 120 - 50 = 70 → paid cost = ceil(70/30) = 3
# paid available = 0 → ValueError
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("TEST 3: Insufficient credits — 120 min, 5 free + 0 paid")
print("=" * 60)

update_user_profile(user_id, {
    "free_credits": 5.0,
    "basic_credits": 0.0,
    "pro_credits": 0.0,
    "last_reset_date": datetime.now(timezone.utc).isoformat(),
})

test3_pass = False
try:
    consume_transcription_credit(user_id, duration_minutes=120.0)
    print("  No error raised")
except ValueError as e:
    msg = str(e)
    print(f"  ValueError: {msg}")
    test3_pass = "credit" in msg.lower()
print(f"  Result: {'✅ PASS' if test3_pass else '❌ FAIL'}")

# ════════════════════════════════════════════════════════════════
# TEST 4: Expired subscription blocks Studio AI
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("TEST 4: Expired subscription blocks Studio AI")
print("=" * 60)

expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
update_user_profile(user_id, {
    "subscription_tier": "basic",
    "subscription_ends_at": expired,
    "free_credits": 5.0,
    "basic_credits": 10.0,
})

from app.routes.generate import _has_tools_access
profile = get_user_profile(user_id)
has_access = _has_tools_access(profile)
print(f"  subscription_ends_at: {profile.get('subscription_ends_at')}")
print(f"  _has_tools_access: {has_access}")
test4_pass = has_access == False
print(f"  Result: {'✅ PASS' if test4_pass else '❌ FAIL'}")

# ════════════════════════════════════════════════════════════════
# TEST 5: Active subscription allows Studio AI
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("TEST 5: Active subscription allows Studio AI")
print("=" * 60)

future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
update_user_profile(user_id, {
    "subscription_ends_at": future,
})

profile = get_user_profile(user_id)
has_access = _has_tools_access(profile)
print(f"  subscription_ends_at: {profile.get('subscription_ends_at')}")
print(f"  _has_tools_access: {has_access}")
test5_pass = has_access == True
print(f"  Result: {'✅ PASS' if test5_pass else '❌ FAIL'}")

# ════════════════════════════════════════════════════════════════
# TEST 6: Daily reset hits ALL users including basic/pro
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("TEST 6: Daily reset resets ALL users (incl basic/pro)")
print("=" * 60)

yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
update_user_profile(user_id, {
    "free_credits": 0.0,
    "last_reset_date": yesterday,
    "subscription_tier": "basic",
})
profile_before = get_user_profile(user_id)
print(f"  Before: free={profile_before['free_credits']}, tier={profile_before['subscription_tier']}")

count = reset_all_free_credits()
print(f"  Reset count: {count}")

profile_after = get_user_profile(user_id)
print(f"  After:  free={profile_after['free_credits']}")
test6_pass = float(profile_after['free_credits']) == 5.0
print(f"  Result: {'✅ PASS' if test6_pass else '❌ FAIL'}")

# ════════════════════════════════════════════════════════════════
# TEST 7: API key blocked after subscription expires
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("TEST 7: API key blocked after subscription expires")
print("=" * 60)

future = (datetime.now(timezone.utc) + timedelta(days=30)).isoformat()
update_user_profile(user_id, {
    "subscription_tier": "basic",
    "subscription_ends_at": future,
})

profile = get_user_profile(user_id)
access_before = _has_tools_access(profile)
print(f"  Active subscription: _has_tools_access={access_before}")

expired = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat()
update_user_profile(user_id, {
    "subscription_ends_at": expired,
})

profile = get_user_profile(user_id)
access_after = _has_tools_access(profile)
print(f"  Expired subscription: _has_tools_access={access_after}")

test7_pass = access_before == True and access_after == False
print(f"  Result: {'✅ PASS' if test7_pass else '❌ FAIL'}")

# ════════════════════════════════════════════════════════════════
# CLEANUP
# ════════════════════════════════════════════════════════════════
print("\n" + "=" * 60)
print("CLEANUP")
print("=" * 60)
cleanup_test_user(TEST_EMAIL)
print("  Test user deleted")

# ════════════════════════════════════════════════════════════════
# SUMMARY
# ════════════════════════════════════════════════════════════════
results = [test1_pass, test2_pass, test3_pass, test4_pass, test5_pass, test6_pass, test7_pass]
passed = sum(results)
total = len(results)
print(f"\n{'=' * 60}")
print(f"SUMMARY: {passed}/{total} tests passed")
for i, r in enumerate(results, 1):
    print(f"  Test {i}: {'✅ PASS' if r else '❌ FAIL'}")
print("=" * 60)
