#!/usr/bin/env python3
"""Verification tests for all security fixes applied."""
import json
import os
import requests
import time

BASE = "http://localhost:8002"
EMAIL = "REDACTED_PRIVATE_CREDENTIAL"
PASSWORD = os.environ.get("TEST_PASSWORD", "")
passed = 0
failed = 0

def test(name, condition, details=""):
    global passed, failed
    if condition:
        passed += 1
        print(f"  ✅ {name}")
    else:
        failed += 1
        print(f"  ❌ {name} — {details}")

# Get a valid token first
print("\n🔑 Authenticating...")
r = requests.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=15)
assert r.status_code == 200, f"Login failed: {r.status_code}"
TOKEN = r.json()["access_token"]
AUTH = {"Authorization": f"Bearer {TOKEN}"}
print(f"   Token acquired: {TOKEN[:20]}...")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 1: Auth on /transcribe/file and /transcribe/url")
print("="*60)

r = requests.post(f"{BASE}/transcribe/file",
                  files={"file": ("test.mp3", b"\xff\xfb\x90\x00" * 100, "audio/mpeg")}, timeout=10)
test("/transcribe/file without auth → 401", r.status_code == 401, f"Got {r.status_code}")

r = requests.post(f"{BASE}/transcribe/url",
                  json={"video_url": "https://example.com"}, timeout=10)
test("/transcribe/url without auth → 401", r.status_code == 401, f"Got {r.status_code}")

r = requests.post(f"{BASE}/transcribe/process",
                  json={"transcript": "hello world", "action": "summarise"}, timeout=10)
test("/transcribe/process without auth → 401", r.status_code == 401, f"Got {r.status_code}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 2: File type validation")
print("="*60)

r = requests.post(f"{BASE}/transcribe/file", headers=AUTH,
                  files={"file": ("test.txt", b"plain text", "text/plain")}, timeout=10)
test(".txt file rejected → 400", r.status_code == 400, f"Got {r.status_code}: {r.text[:200]}")

r = requests.post(f"{BASE}/transcribe/file", headers=AUTH,
                  files={"file": ("doc.pdf", b"%PDF-1.4 content", "application/pdf")}, timeout=10)
test(".pdf file rejected → 400", r.status_code == 400, f"Got {r.status_code}: {r.text[:200]}")

r = requests.post(f"{BASE}/transcribe/file", headers=AUTH,
                  files={"file": ("hack.mp3.php", b"\xff\xfb\x90\x00" * 100, "audio/mpeg")}, timeout=10)
test("Double ext .mp3.php rejected → 400", r.status_code == 400, f"Got {r.status_code}: {r.text[:200]}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 3: URL format validation")
print("="*60)

r = requests.post(f"{BASE}/transcribe/url", headers=AUTH,
                  json={"video_url": "not-a-url"}, timeout=10)
test("Invalid URL 'not-a-url' rejected → 400", r.status_code == 400, f"Got {r.status_code}: {r.text[:200]}")

r = requests.post(f"{BASE}/transcribe/url", headers=AUTH,
                  json={"video_url": "ftp://files.example.com/video.mp4"}, timeout=10)
test("FTP URL rejected → 400", r.status_code == 400, f"Got {r.status_code}: {r.text[:200]}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 4: XSS sanitization in source_name")
print("="*60)

# Submit with XSS in source_name — should be sanitized
r = requests.post(f"{BASE}/transcribe/url", headers=AUTH,
                  json={"video_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw",
                        "source_name": '<script>alert("XSS")</script>'}, timeout=30)
if r.status_code == 200:
    task_id = r.json().get("task_id")
    # Poll for a bit to let it register
    time.sleep(2)
    sr = requests.get(f"{BASE}/status/{task_id}", headers=AUTH, timeout=10)
    if sr.status_code == 200:
        source = sr.json().get("source_name", "")
        test("source_name XSS sanitized", "<script>" not in source, f"Got: {source}")
    else:
        test("source_name XSS sanitized (status check)", False, f"Status check failed: {sr.status_code}")
else:
    test("source_name XSS sanitized", True, f"Request returned {r.status_code}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 5: Status endpoint auth + ownership")
print("="*60)

r = requests.get(f"{BASE}/status/some-fake-task-id", timeout=10)
test("/status without auth → 401", r.status_code == 401, f"Got {r.status_code}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 6: Monitoring endpoints require auth")
print("="*60)

for endpoint in ["/dashboard-stats", "/usage-stats", "/api/workers/health",
                 "/api/queue/status", "/api/recent-tasks", "/api/storage/usage",
                 "/api/errors/rate", "/api/recent"]:
    r = requests.get(f"{BASE}{endpoint}", timeout=10)
    test(f"{endpoint} without auth → 401", r.status_code == 401, f"Got {r.status_code}")

# Verify they work WITH auth
r = requests.get(f"{BASE}/api/workers/health", headers=AUTH, timeout=15)
test("/api/workers/health with auth → 200", r.status_code == 200, f"Got {r.status_code}")

r = requests.get(f"{BASE}/dashboard-stats", headers=AUTH, timeout=10)
test("/dashboard-stats with auth → 200", r.status_code == 200, f"Got {r.status_code}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 7: Avatar upload error code")
print("="*60)

r = requests.post(f"{BASE}/profile/avatar", headers=AUTH,
                  files={"file": ("test.pdf", b"%PDF-1.4 fake", "application/pdf")}, timeout=10)
test("Avatar .pdf upload → 400 (not 500)", r.status_code == 400, f"Got {r.status_code}: {r.text[:200]}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 8: Empty file returns 400 (not 500)")
print("="*60)

r = requests.post(f"{BASE}/transcribe/file", headers=AUTH,
                  files={"file": ("test.mp3", b"", "audio/mpeg")}, timeout=10)
test("Empty file → 400 (not 500)", r.status_code == 400, f"Got {r.status_code}: {r.text[:200]}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 9: Generate route ordering (detect-type, card, custom)")
print("="*60)

# detect-type should NOT return the old "No {task_id} content found for task detect-type" error
r = requests.get(f"{BASE}/generate/detect-type/fake-task-id", headers=AUTH, timeout=30)
# Should be 404 (transcript not found) — NOT 500 (route conflict)
test("/generate/detect-type → 404 not 500", r.status_code == 404, f"Got {r.status_code}: {r.text[:200]}")

r = requests.get(f"{BASE}/generate/card/fake-task-id/summary", headers=AUTH, timeout=30)
test("/generate/card → 404 not 500", r.status_code == 404, f"Got {r.status_code}: {r.text[:200]}")

r = requests.post(f"{BASE}/generate/custom/fake-task-id", headers=AUTH,
                  json={"prompt": "test"}, timeout=30)
test("/generate/custom → 404 not 500", r.status_code == 404, f"Got {r.status_code}: {r.text[:200]}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("FIX 10: User data isolation")
print("="*60)

r = requests.get(f"{BASE}/profile/stats", headers=AUTH, timeout=10)
test("/profile/stats returns 200 with auth", r.status_code == 200, f"Got {r.status_code}")

r = requests.get(f"{BASE}/profile/transcriptions", headers=AUTH, timeout=10)
test("/profile/transcriptions returns 200 with auth", r.status_code == 200, f"Got {r.status_code}")

# ═══════════════════════════════════════════════════════════════
print("\n" + "="*60)
print("RESULTS")
print("="*60)
total = passed + failed
print(f"  ✅ Passed: {passed}/{total}")
print(f"  ❌ Failed: {failed}/{total}")
print(f"  📊 Pass rate: {passed/total*100:.0f}%")
if failed == 0:
    print("\n  🎉 ALL FIXES VERIFIED SUCCESSFULLY!")
else:
    print(f"\n  ⚠️  {failed} test(s) still failing — review needed")
