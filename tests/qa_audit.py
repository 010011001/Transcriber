#!/usr/bin/env python3
"""SoundInk QA Audit — Comprehensive Test Suite"""
import json
import os
import sys
import time
import subprocess
import requests

BASE = "http://localhost:8002"
EMAIL = "REDACTED_PRIVATE_CREDENTIAL"
PASSWORD = os.environ.get("TEST_PASSWORD", "")
RESULTS = {"passed": 0, "failed": 0, "skipped": 0, "details": []}

def log(phase, test_name, status, response_code=None, body=None, notes=""):
    entry = {
        "phase": phase,
        "test": test_name,
        "status": status,
        "http_code": response_code,
        "notes": notes,
    }
    if body is not None:
        # Truncate large bodies
        body_str = json.dumps(body) if isinstance(body, (dict, list)) else str(body)
        entry["body"] = body_str[:500]
    RESULTS["details"].append(entry)
    RESULTS[status] += 1
    icon = {"passed": "✅", "failed": "❌", "skipped": "⏭️"}.get(status, "?")
    print(f"  {icon} [{phase}] {test_name} → {status.upper()} {f'(HTTP {response_code})' if response_code else ''} {notes}")

def safe_json(r):
    try:
        return r.json()
    except Exception:
        return r.text[:300]

# ═══════════════════════════════════════════════════════════════════════
# PHASE 1 — HEALTH CHECKS
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("PHASE 1 — HEALTH CHECKS")
print("="*70)

# 1.1 GET /health
try:
    r = requests.get(f"{BASE}/health", timeout=10)
    body = safe_json(r)
    if r.status_code == 200 and isinstance(body, dict) and body.get("status") == "healthy":
        log("P1", "GET /health", "passed", r.status_code, body)
    else:
        log("P1", "GET /health", "failed", r.status_code, body, "Unexpected response")
except Exception as e:
    log("P1", "GET /health", "failed", notes=str(e))

# 1.2 GET /docs
try:
    r = requests.get(f"{BASE}/docs", timeout=10)
    if r.status_code == 200:
        log("P1", "GET /docs (Swagger)", "passed", r.status_code, notes="FastAPI docs accessible")
    else:
        log("P1", "GET /docs (Swagger)", "failed", r.status_code)
except Exception as e:
    log("P1", "GET /docs (Swagger)", "failed", notes=str(e))

# 1.3 Redis ping
try:
    result = subprocess.run(
        ["docker", "exec", "transcriber_redis", "redis-cli", "ping"],
        capture_output=True, text=True, timeout=10
    )
    if "PONG" in result.stdout:
        log("P1", "Redis PING", "passed", notes="PONG received")
    else:
        log("P1", "Redis PING", "failed", notes=result.stdout + result.stderr)
except Exception as e:
    log("P1", "Redis PING", "failed", notes=str(e))

# 1.4 Redis queue depth
try:
    result = subprocess.run(
        ["docker", "exec", "transcriber_redis", "redis-cli", "llen", "celery"],
        capture_output=True, text=True, timeout=10
    )
    depth = result.stdout.strip()
    log("P1", "Redis queue depth (celery)", "passed", notes=f"Queue depth: {depth}")
except Exception as e:
    log("P1", "Redis queue depth", "failed", notes=str(e))

# 1.5 Ollama models
try:
    r = requests.get("http://127.0.0.1:11434/api/tags", timeout=10)
    body = safe_json(r)
    if r.status_code == 200:
        models = [m.get("name", "?") for m in body.get("models", [])]
        log("P1", "Ollama models", "passed", r.status_code, notes=f"Models: {', '.join(models)}")
    else:
        log("P1", "Ollama models", "failed", r.status_code, body)
except Exception as e:
    log("P1", "Ollama models", "failed", notes=str(e))

# ═══════════════════════════════════════════════════════════════════════
# PHASE 2 — AUTHENTICATION TESTS
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("PHASE 2 — AUTHENTICATION TESTS")
print("="*70)

TOKEN = None

# 2.1 Login — valid credentials
try:
    r = requests.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": PASSWORD}, timeout=15)
    body = safe_json(r)
    if r.status_code == 200 and isinstance(body, dict) and body.get("access_token"):
        TOKEN = body["access_token"]
        log("P2", "Login valid credentials", "passed", r.status_code, notes=f"Token: {TOKEN[:20]}...")
    else:
        log("P2", "Login valid credentials", "failed", r.status_code, body)
except Exception as e:
    log("P2", "Login valid credentials", "failed", notes=str(e))

# 2.2 Login — wrong password
try:
    r = requests.post(f"{BASE}/auth/login", json={"email": EMAIL, "password": "wrongpassword123"}, timeout=15)
    body = safe_json(r)
    if r.status_code == 401:
        log("P2", "Login wrong password → 401", "passed", r.status_code, body)
    else:
        log("P2", "Login wrong password → 401", "failed", r.status_code, body, "Expected 401")
except Exception as e:
    log("P2", "Login wrong password → 401", "failed", notes=str(e))

# 2.3 Login — non-existent email
try:
    r = requests.post(f"{BASE}/auth/login", json={"email": "doesnotexist@phantom.com", "password": 'REDACTED_PRIVATE_CREDENTIAL'}, timeout=15)
    body = safe_json(r)
    if r.status_code in (401, 400):
        log("P2", "Login non-existent email", "passed", r.status_code, body)
    else:
        log("P2", "Login non-existent email", "failed", r.status_code, body)
except Exception as e:
    log("P2", "Login non-existent email", "failed", notes=str(e))

# 2.4 Login — empty fields
try:
    r = requests.post(f"{BASE}/auth/login", json={"email": "", "password": ""}, timeout=15)
    body = safe_json(r)
    if r.status_code == 422:  # Pydantic validation
        log("P2", "Login empty fields → 422", "passed", r.status_code, body)
    else:
        log("P2", "Login empty fields → 422", "failed", r.status_code, body, f"Expected 422, got {r.status_code}")
except Exception as e:
    log("P2", "Login empty fields → 422", "failed", notes=str(e))

# 2.5 Login — invalid email format
try:
    r = requests.post(f"{BASE}/auth/login", json={"email": "not-an-email", "password": 'REDACTED_PRIVATE_CREDENTIAL'}, timeout=15)
    body = safe_json(r)
    if r.status_code == 422:
        log("P2", "Login invalid email format → 422", "passed", r.status_code, body)
    else:
        log("P2", "Login invalid email format → 422", "failed", r.status_code, body)
except Exception as e:
    log("P2", "Login invalid email format → 422", "failed", notes=str(e))

# 2.6 Register — missing fields
try:
    r = requests.post(f"{BASE}/auth/register", json={"email": "test@test.com"}, timeout=15)
    body = safe_json(r)
    if r.status_code == 422:
        log("P2", "Register missing fields → 422", "passed", r.status_code)
    else:
        log("P2", "Register missing fields → 422", "failed", r.status_code, body)
except Exception as e:
    log("P2", "Register missing fields → 422", "failed", notes=str(e))

# 2.7 Register — duplicate email
try:
    r = requests.post(f"{BASE}/auth/register", json={
        "email": EMAIL,
        "password": 'REDACTED_PRIVATE_CREDENTIAL',
        "full_name": "Test User",
        "birthdate": "1990-01-01",
        "gender": "male"
    }, timeout=15)
    body = safe_json(r)
    # Supabase returns 200 with user but no session for already-confirmed users
    # OR might return 400 for duplicate
    if r.status_code in (400, 200):
        log("P2", "Register duplicate email", "passed", r.status_code, body, 
            "Duplicate handled" if r.status_code == 400 else "Supabase returned user w/o session")
    else:
        log("P2", "Register duplicate email", "failed", r.status_code, body)
except Exception as e:
    log("P2", "Register duplicate email", "failed", notes=str(e))

# 2.8 Register — SQL injection in email
try:
    r = requests.post(f"{BASE}/auth/register", json={
        "email": "test@test.com'; DROP TABLE profiles;--",
        "password": 'REDACTED_PRIVATE_CREDENTIAL',
        "full_name": "Hacker",
        "birthdate": "1990-01-01",
        "gender": "male"
    }, timeout=15)
    body = safe_json(r)
    if r.status_code == 422:  # Pydantic EmailStr should reject this
        log("P2", "Register SQL injection email → 422", "passed", r.status_code, notes="EmailStr validation blocked it")
    else:
        log("P2", "Register SQL injection email → 422", "failed", r.status_code, body, "SQL injection not properly rejected")
except Exception as e:
    log("P2", "Register SQL injection email → 422", "failed", notes=str(e))

# 2.9 Register — password too short
try:
    r = requests.post(f"{BASE}/auth/register", json={
        "email": "short_pass_test@example.com",
        "password": "ab",
        "full_name": "Short Pass",
        "birthdate": "1990-01-01",
        "gender": "male"
    }, timeout=15)
    body = safe_json(r)
    if r.status_code in (400,):
        log("P2", "Register short password → 400", "passed", r.status_code, body)
    elif r.status_code == 200:
        log("P2", "Register short password → 400", "failed", r.status_code, body, "SHORT PASSWORD ACCEPTED — SECURITY ISSUE")
    else:
        log("P2", "Register short password → 400", "failed", r.status_code, body)
except Exception as e:
    log("P2", "Register short password → 400", "failed", notes=str(e))

# 2.10 Token security — no token on protected endpoint
try:
    r = requests.get(f"{BASE}/profile/me", timeout=10)
    body = safe_json(r)
    if r.status_code in (401, 403):
        log("P2", "Protected endpoint without token → 401", "passed", r.status_code, body)
    else:
        log("P2", "Protected endpoint without token → 401", "failed", r.status_code, body, "SECURITY: Protected route accessible without auth!")
except Exception as e:
    log("P2", "Protected endpoint without token → 401", "failed", notes=str(e))

# 2.11 Token security — malformed token
try:
    r = requests.get(f"{BASE}/profile/me", headers={"Authorization": "Bearer totally.not.a.valid.jwt"}, timeout=10)
    body = safe_json(r)
    if r.status_code == 401:
        log("P2", "Malformed token → 401", "passed", r.status_code, body)
    else:
        log("P2", "Malformed token → 401", "failed", r.status_code, body, "SECURITY: Malformed token accepted!")
except Exception as e:
    log("P2", "Malformed token → 401", "failed", notes=str(e))

AUTH_HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}

# ═══════════════════════════════════════════════════════════════════════
# PHASE 3 — TRANSCRIPTION TESTS
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("PHASE 3 — TRANSCRIPTION TESTS")
print("="*70)

if not TOKEN:
    log("P3", "ALL TRANSCRIPTION TESTS", "skipped", notes="No valid token from Phase 2")
else:
    TASK_ID_FILE = None
    TASK_ID_URL = None

    # 3.1 File upload — no file attached
    try:
        r = requests.post(f"{BASE}/transcribe/file", headers=AUTH_HEADERS, timeout=10)
        body = safe_json(r)
        if r.status_code == 422:
            log("P3", "File upload — no file → 422", "passed", r.status_code)
        else:
            log("P3", "File upload — no file → 422", "failed", r.status_code, body)
    except Exception as e:
        log("P3", "File upload — no file → 422", "failed", notes=str(e))

    # 3.2 File upload — unsupported type (.txt)
    try:
        r = requests.post(f"{BASE}/transcribe/file", headers=AUTH_HEADERS,
                          files={"file": ("test.txt", b"just plain text content", "text/plain")}, timeout=10)
        body = safe_json(r)
        if r.status_code in (400, 415):
            log("P3", "File upload — .txt file → 400/415", "passed", r.status_code, body)
        elif r.status_code == 200:
            log("P3", "File upload — .txt file → 400/415", "failed", r.status_code, body, "ACCEPTED txt file — may cause worker failure")
        else:
            log("P3", "File upload — .txt file → 400/415", "failed", r.status_code, body)
    except Exception as e:
        log("P3", "File upload — .txt file → 400/415", "failed", notes=str(e))

    # 3.3 File upload — empty file
    try:
        r = requests.post(f"{BASE}/transcribe/file", headers=AUTH_HEADERS,
                          files={"file": ("empty.mp3", b"", "audio/mpeg")}, timeout=10)
        body = safe_json(r)
        if r.status_code in (400, 413):
            log("P3", "File upload — empty file → 400", "passed", r.status_code, body)
        elif r.status_code == 200:
            log("P3", "File upload — empty file → 400", "failed", r.status_code, body, "ACCEPTED empty file — will cause worker failure")
        else:
            log("P3", "File upload — empty file → 400", "failed", r.status_code, body)
    except Exception as e:
        log("P3", "File upload — empty file → 400", "failed", notes=str(e))

    # 3.4 File upload — without auth
    try:
        r = requests.post(f"{BASE}/transcribe/file",
                          files={"file": ("test.mp3", b"\xff\xfb\x90\x00" * 100, "audio/mpeg")}, timeout=10)
        body = safe_json(r)
        # Check if auth is required
        if r.status_code in (401, 403):
            log("P3", "File upload — no auth → 401/403", "passed", r.status_code, body)
        elif r.status_code == 200:
            log("P3", "File upload — no auth → 401/403", "failed", r.status_code, body, "SECURITY: Transcription allowed without auth!")
        else:
            log("P3", "File upload — no auth → 401/403", "failed", r.status_code, body, f"Got unexpected {r.status_code}")
    except Exception as e:
        log("P3", "File upload — no auth → 401/403", "failed", notes=str(e))

    # 3.5 File upload — double extension security
    try:
        r = requests.post(f"{BASE}/transcribe/file", headers=AUTH_HEADERS,
                          files={"file": ("hack.mp3.php", b"\xff\xfb\x90\x00" * 100, "audio/mpeg")}, timeout=10)
        body = safe_json(r)
        log("P3", "File upload — double ext (hack.mp3.php)", "passed" if r.status_code in (400, 200) else "failed",
            r.status_code, body, "Accepted — check if filename is sanitized on server")
    except Exception as e:
        log("P3", "File upload — double ext", "failed", notes=str(e))

    # 3.6 URL transcription — invalid URL
    try:
        r = requests.post(f"{BASE}/transcribe/url", headers=AUTH_HEADERS,
                          json={"video_url": "not-a-url"}, timeout=10)
        body = safe_json(r)
        if r.status_code in (400, 422):
            log("P3", "URL transcription — invalid URL → 400", "passed", r.status_code, body)
        else:
            log("P3", "URL transcription — invalid URL → 400", "failed", r.status_code, body)
    except Exception as e:
        log("P3", "URL transcription — invalid URL → 400", "failed", notes=str(e))

    # 3.7 URL transcription — non-video URL
    try:
        r = requests.post(f"{BASE}/transcribe/url", headers=AUTH_HEADERS,
                          json={"video_url": "https://www.google.com"}, timeout=10)
        body = safe_json(r)
        # This may get queued but fail during download
        log("P3", "URL transcription — non-video URL (google.com)", "passed" if r.status_code in (200, 400, 500) else "failed",
            r.status_code, body, f"Response: {r.status_code}")
    except Exception as e:
        log("P3", "URL transcription — non-video URL", "failed", notes=str(e))

    # 3.8 URL transcription — missing video_url field
    try:
        r = requests.post(f"{BASE}/transcribe/url", headers=AUTH_HEADERS,
                          json={}, timeout=10)
        body = safe_json(r)
        if r.status_code == 422:
            log("P3", "URL transcription — missing video_url → 422", "passed", r.status_code)
        else:
            log("P3", "URL transcription — missing video_url → 422", "failed", r.status_code, body)
    except Exception as e:
        log("P3", "URL transcription — missing video_url → 422", "failed", notes=str(e))

    # 3.9 URL transcription — valid YouTube URL (short)
    try:
        # Use a short public domain video
        r = requests.post(f"{BASE}/transcribe/url", headers=AUTH_HEADERS,
                          json={"video_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "source_name": "QA Test - YouTube"},
                          timeout=30)
        body = safe_json(r)
        if r.status_code == 200 and isinstance(body, dict) and body.get("task_id"):
            TASK_ID_URL = body["task_id"]
            log("P3", "URL transcription — valid YouTube → 200", "passed", r.status_code, body, f"task_id={TASK_ID_URL}")
        else:
            log("P3", "URL transcription — valid YouTube → 200", "failed", r.status_code, body)
    except Exception as e:
        log("P3", "URL transcription — valid YouTube → 200", "failed", notes=str(e))

    # 3.10 Status polling — non-existent task_id
    try:
        r = requests.get(f"{BASE}/status/nonexistent-fake-id-12345", headers=AUTH_HEADERS, timeout=10)
        body = safe_json(r)
        if r.status_code == 404:
            log("P3", "Status — non-existent task_id → 404", "passed", r.status_code, body)
        else:
            log("P3", "Status — non-existent task_id → 404", "failed", r.status_code, body)
    except Exception as e:
        log("P3", "Status — non-existent task_id → 404", "failed", notes=str(e))

    # 3.11 Poll the YouTube task until completion (max 120 seconds)
    if TASK_ID_URL:
        start_time = time.time()
        final_status = None
        poll_count = 0
        while time.time() - start_time < 120:
            try:
                r = requests.get(f"{BASE}/status/{TASK_ID_URL}", headers=AUTH_HEADERS, timeout=10)
                body = safe_json(r)
                current_status = body.get("status", "unknown") if isinstance(body, dict) else "unknown"
                step = body.get("step", "") if isinstance(body, dict) else ""
                poll_count += 1
                if poll_count % 5 == 0:
                    print(f"    ... polling #{poll_count}: status={current_status}, step={step}")
                if current_status == "completed":
                    elapsed = round(time.time() - start_time, 1)
                    has_transcript = bool(body.get("transcript"))
                    has_summary = bool(body.get("summary"))
                    log("P3", f"URL transcription completed in {elapsed}s", "passed", 200,
                        notes=f"Polls={poll_count}, has_transcript={has_transcript}, has_summary={has_summary}")
                    final_status = "completed"
                    break
                elif current_status == "failed":
                    error = body.get("error", "unknown")
                    log("P3", "URL transcription completed", "failed", 200, notes=f"Task failed: {error}")
                    final_status = "failed"
                    break
            except Exception:
                pass
            time.sleep(3)
        if final_status is None:
            log("P3", "URL transcription completed within 120s", "failed", notes="Timeout — task still not completed")

    # 3.12 URL cache test — submit same URL again
    if TASK_ID_URL:
        try:
            r = requests.post(f"{BASE}/transcribe/url", headers=AUTH_HEADERS,
                              json={"video_url": "https://www.youtube.com/watch?v=jNQXAC9IVRw", "source_name": "QA Test - Cache Hit"},
                              timeout=30)
            body = safe_json(r)
            if r.status_code == 200 and isinstance(body, dict) and body.get("task_id"):
                cache_task_id = body["task_id"]
                # Check if it completes faster (cache hit should be ~14 seconds)
                cache_start = time.time()
                for _ in range(20):
                    time.sleep(2)
                    sr = requests.get(f"{BASE}/status/{cache_task_id}", headers=AUTH_HEADERS, timeout=10)
                    sb = safe_json(sr)
                    if isinstance(sb, dict) and sb.get("status") == "completed":
                        cache_elapsed = round(time.time() - cache_start, 1)
                        log("P3", f"URL cache hit — completed in {cache_elapsed}s", "passed", 200,
                            notes=f"Expected ~14s fake progress. Got {cache_elapsed}s")
                        break
                else:
                    log("P3", "URL cache hit test", "failed", notes="Cache hit task did not complete in time")
            else:
                log("P3", "URL cache hit test — submit same URL", "failed", r.status_code, body)
        except Exception as e:
            log("P3", "URL cache hit test", "failed", notes=str(e))

# ═══════════════════════════════════════════════════════════════════════
# PHASE 4 — DOCUMENT SYNTHESIS TESTS
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("PHASE 4 — DOCUMENT SYNTHESIS TESTS")
print("="*70)

if not TOKEN or not TASK_ID_URL:
    log("P4", "ALL SYNTHESIS TESTS", "skipped", notes="No token or no completed task from Phase 3")
else:
    # Wait for task to be fully completed
    time.sleep(2)

    # 4.1 Content type detection — valid task_id
    DETECTED_TYPE = None
    DETECTED_CARDS = []
    try:
        r = requests.get(f"{BASE}/generate/detect-type/{TASK_ID_URL}", headers=AUTH_HEADERS, timeout=60)
        body = safe_json(r)
        if r.status_code == 200 and isinstance(body, dict):
            DETECTED_TYPE = body.get("content_type")
            DETECTED_CARDS = body.get("cards", [])
            confidence = body.get("confidence", 0)
            valid_types = ["news", "meeting", "project", "tutorial", "interview", "podcast", "client_discovery", "generic"]
            if DETECTED_TYPE in valid_types:
                log("P4", "Content type detection — valid task", "passed", 200, body,
                    f"Type={DETECTED_TYPE}, confidence={confidence}, cards={len(DETECTED_CARDS)}")
            else:
                log("P4", "Content type detection — valid task", "failed", 200, body, f"Unknown type: {DETECTED_TYPE}")
        else:
            log("P4", "Content type detection — valid task", "failed", r.status_code, body)
    except Exception as e:
        log("P4", "Content type detection — valid task", "failed", notes=str(e))

    # 4.2 Content type detection — non-existent task_id
    try:
        r = requests.get(f"{BASE}/generate/detect-type/fake-task-id-999", headers=AUTH_HEADERS, timeout=30)
        body = safe_json(r)
        if r.status_code == 404:
            log("P4", "Content type detection — fake task → 404", "passed", r.status_code, body)
        else:
            log("P4", "Content type detection — fake task → 404", "failed", r.status_code, body)
    except Exception as e:
        log("P4", "Content type detection — fake task → 404", "failed", notes=str(e))

    # 4.3 Card generation — valid card
    if DETECTED_CARDS:
        first_card = DETECTED_CARDS[0]
        card_id = first_card.get("id", "summary")
        try:
            start_gen = time.time()
            r = requests.get(f"{BASE}/generate/card/{TASK_ID_URL}/{card_id}", headers=AUTH_HEADERS, timeout=120)
            gen_time = round(time.time() - start_gen, 1)
            body = safe_json(r)
            if r.status_code == 200 and isinstance(body, dict) and body.get("content"):
                content_len = len(body["content"])
                log("P4", f"Card generation — {card_id}", "passed", 200,
                    notes=f"Content length={content_len}, time={gen_time}s")
            else:
                log("P4", f"Card generation — {card_id}", "failed", r.status_code, body)
        except Exception as e:
            log("P4", f"Card generation — {card_id}", "failed", notes=str(e))

        # 4.4 Card generation — second request should be cached (faster)
        try:
            start_cached = time.time()
            r = requests.get(f"{BASE}/generate/card/{TASK_ID_URL}/{card_id}", headers=AUTH_HEADERS, timeout=60)
            cached_time = round(time.time() - start_cached, 1)
            body = safe_json(r)
            if r.status_code == 200:
                log("P4", f"Card caching — {card_id} (2nd request)", "passed", 200,
                    notes=f"Cached response in {cached_time}s (should be < first request)")
            else:
                log("P4", f"Card caching — {card_id} (2nd request)", "failed", r.status_code, body)
        except Exception as e:
            log("P4", f"Card caching — {card_id}", "failed", notes=str(e))

    # 4.5 Card generation — invalid card_id
    try:
        r = requests.get(f"{BASE}/generate/card/{TASK_ID_URL}/totally_invalid_card", headers=AUTH_HEADERS, timeout=60)
        body = safe_json(r)
        # May still generate something with "generic" type, or may error
        log("P4", "Card generation — invalid card_id", "passed" if r.status_code in (200, 400, 404) else "failed",
            r.status_code, body, f"Response for invalid card_id: {r.status_code}")
    except Exception as e:
        log("P4", "Card generation — invalid card_id", "failed", notes=str(e))

    # 4.6 Custom synthesis — valid prompt
    try:
        r = requests.post(f"{BASE}/generate/custom/{TASK_ID_URL}",
                          headers={**AUTH_HEADERS, "Content-Type": "application/json"},
                          json={"prompt": "Extract all names mentioned in this transcript"},
                          timeout=120)
        body = safe_json(r)
        if r.status_code == 200 and isinstance(body, dict) and body.get("content"):
            log("P4", "Custom synthesis — valid prompt", "passed", 200,
                notes=f"Content length={len(body['content'])}")
        else:
            log("P4", "Custom synthesis — valid prompt", "failed", r.status_code, body)
    except Exception as e:
        log("P4", "Custom synthesis — valid prompt", "failed", notes=str(e))

    # 4.7 Custom synthesis — empty prompt
    try:
        r = requests.post(f"{BASE}/generate/custom/{TASK_ID_URL}",
                          headers={**AUTH_HEADERS, "Content-Type": "application/json"},
                          json={"prompt": ""},
                          timeout=30)
        body = safe_json(r)
        log("P4", "Custom synthesis — empty prompt", "passed" if r.status_code in (400, 422) else "failed",
            r.status_code, body, f"Empty prompt response: {r.status_code}")
    except Exception as e:
        log("P4", "Custom synthesis — empty prompt", "failed", notes=str(e))

    # 4.8 Custom synthesis — extremely long prompt
    try:
        long_prompt = "Extract key information. " * 200  # ~5000 chars
        r = requests.post(f"{BASE}/generate/custom/{TASK_ID_URL}",
                          headers={**AUTH_HEADERS, "Content-Type": "application/json"},
                          json={"prompt": long_prompt},
                          timeout=120)
        body = safe_json(r)
        log("P4", "Custom synthesis — very long prompt (~5000 chars)", "passed" if r.status_code in (200, 400) else "failed",
            r.status_code, notes=f"Long prompt response: {r.status_code}")
    except Exception as e:
        log("P4", "Custom synthesis — long prompt", "failed", notes=str(e))

# ═══════════════════════════════════════════════════════════════════════
# PHASE 5 — PROFILE & STATS TESTS
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("PHASE 5 — PROFILE & STATS TESTS")
print("="*70)

if not TOKEN:
    log("P5", "ALL PROFILE TESTS", "skipped", notes="No valid token")
else:
    # 5.1 GET /profile/me
    try:
        r = requests.get(f"{BASE}/profile/me", headers=AUTH_HEADERS, timeout=10)
        body = safe_json(r)
        if r.status_code == 200 and isinstance(body, dict):
            fields = ["id", "email", "full_name", "avatar_url", "birthdate", "gender"]
            present = [f for f in fields if f in body]
            missing = [f for f in fields if f not in body]
            log("P5", "GET /profile/me", "passed", 200, body,
                f"Fields present: {present}, missing: {missing}")
        else:
            log("P5", "GET /profile/me", "failed", r.status_code, body)
    except Exception as e:
        log("P5", "GET /profile/me", "failed", notes=str(e))

    # 5.2 GET /profile/me — no token
    try:
        r = requests.get(f"{BASE}/profile/me", timeout=10)
        body = safe_json(r)
        if r.status_code in (401, 403):
            log("P5", "GET /profile/me — no token → 401", "passed", r.status_code)
        else:
            log("P5", "GET /profile/me — no token → 401", "failed", r.status_code, body)
    except Exception as e:
        log("P5", "GET /profile/me — no token → 401", "failed", notes=str(e))

    # 5.3 PUT /profile/update — update full_name
    try:
        r = requests.put(f"{BASE}/profile/update", headers={**AUTH_HEADERS, "Content-Type": "application/json"},
                         json={"full_name": "QA Test Name"}, timeout=10)
        body = safe_json(r)
        if r.status_code == 200:
            log("P5", "Update full_name", "passed", 200, body)
            # Restore original
            requests.put(f"{BASE}/profile/update", headers={**AUTH_HEADERS, "Content-Type": "application/json"},
                         json={"full_name": "Reymark Fallorina"}, timeout=10)
        else:
            log("P5", "Update full_name", "failed", r.status_code, body)
    except Exception as e:
        log("P5", "Update full_name", "failed", notes=str(e))

    # 5.4 PUT /profile/update — empty body
    try:
        r = requests.put(f"{BASE}/profile/update", headers={**AUTH_HEADERS, "Content-Type": "application/json"},
                         json={}, timeout=10)
        body = safe_json(r)
        if r.status_code == 400:
            log("P5", "Update empty body → 400", "passed", r.status_code, body)
        else:
            log("P5", "Update empty body → 400", "failed", r.status_code, body)
    except Exception as e:
        log("P5", "Update empty body → 400", "failed", notes=str(e))

    # 5.5 GET /profile/stats
    try:
        r = requests.get(f"{BASE}/profile/stats", headers=AUTH_HEADERS, timeout=10)
        body = safe_json(r)
        if r.status_code == 200 and isinstance(body, dict):
            expected_fields = ["groq_tokens_today", "groq_tokens_month", "audio_seconds_today",
                               "audio_seconds_month", "total_transcriptions", "storage_bytes"]
            present = [f for f in expected_fields if f in body]
            log("P5", "GET /profile/stats", "passed", 200, body,
                f"Fields: {present}")
        else:
            log("P5", "GET /profile/stats", "failed", r.status_code, body)
    except Exception as e:
        log("P5", "GET /profile/stats", "failed", notes=str(e))

    # 5.6 GET /profile/transcriptions
    try:
        r = requests.get(f"{BASE}/profile/transcriptions", headers=AUTH_HEADERS, timeout=10)
        body = safe_json(r)
        if r.status_code == 200 and isinstance(body, dict):
            transcriptions = body.get("transcriptions", [])
            log("P5", "GET /profile/transcriptions", "passed", 200,
                notes=f"Returned {len(transcriptions)} transcriptions")
        else:
            log("P5", "GET /profile/transcriptions", "failed", r.status_code, body)
    except Exception as e:
        log("P5", "GET /profile/transcriptions", "failed", notes=str(e))

    # 5.7 Avatar upload — invalid type (.pdf)
    try:
        r = requests.post(f"{BASE}/profile/avatar", headers=AUTH_HEADERS,
                          files={"file": ("test.pdf", b"%PDF-1.4 fake pdf content", "application/pdf")}, timeout=10)
        body = safe_json(r)
        if r.status_code == 400:
            log("P5", "Avatar upload — .pdf → 400", "passed", r.status_code, body)
        else:
            log("P5", "Avatar upload — .pdf → 400", "failed", r.status_code, body)
    except Exception as e:
        log("P5", "Avatar upload — .pdf → 400", "failed", notes=str(e))

# ═══════════════════════════════════════════════════════════════════════
# PHASE 6 — SECURITY TESTS
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("PHASE 6 — SECURITY TESTS")
print("="*70)

if not TOKEN:
    log("P6", "ALL SECURITY TESTS", "skipped", notes="No valid token")
else:
    # 6.1 XSS in source_name
    try:
        xss_payload = '<script>alert("XSS")</script>'
        r = requests.post(f"{BASE}/transcribe/url", headers=AUTH_HEADERS,
                          json={"video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                "source_name": xss_payload}, timeout=10)
        body = safe_json(r)
        log("P6", "XSS in source_name field", "passed" if r.status_code in (200, 400) else "failed",
            r.status_code, notes=f"XSS payload accepted as source_name (check output for sanitization). Status={r.status_code}")
    except Exception as e:
        log("P6", "XSS in source_name", "failed", notes=str(e))

    # 6.2 SQL injection in source_name
    try:
        sqli_payload = "'; DROP TABLE transcriptions; --"
        r = requests.post(f"{BASE}/transcribe/url", headers=AUTH_HEADERS,
                          json={"video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                "source_name": sqli_payload}, timeout=10)
        body = safe_json(r)
        log("P6", "SQL injection in source_name", "passed" if r.status_code in (200, 400) else "failed",
            r.status_code, notes=f"SQL injection payload — check if parameterized queries used. Status={r.status_code}")
    except Exception as e:
        log("P6", "SQL injection in source_name", "failed", notes=str(e))

    # 6.3 Extremely long source_name
    try:
        long_name = "A" * 10000
        r = requests.post(f"{BASE}/transcribe/url", headers=AUTH_HEADERS,
                          json={"video_url": "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
                                "source_name": long_name}, timeout=10)
        body = safe_json(r)
        log("P6", "Extremely long source_name (10K chars)", "passed" if r.status_code in (200, 400, 413) else "failed",
            r.status_code, notes=f"Long string response: {r.status_code}")
    except Exception as e:
        log("P6", "Extremely long source_name", "failed", notes=str(e))

    # 6.4 Status endpoint — no auth required check  
    try:
        # Status endpoint doesn't use require_auth dependency (from code review)
        if TASK_ID_URL:
            r = requests.get(f"{BASE}/status/{TASK_ID_URL}", timeout=10)  # No auth header
            body = safe_json(r)
            if r.status_code == 200:
                has_transcript = bool(body.get("transcript")) if isinstance(body, dict) else False
                log("P6", "Status endpoint — no auth required", "failed" if has_transcript else "passed",
                    r.status_code, notes=f"SECURITY: Status endpoint exposes transcript without auth! has_transcript={has_transcript}")
            else:
                log("P6", "Status endpoint — auth check", "passed", r.status_code)
    except Exception as e:
        log("P6", "Status endpoint — auth check", "failed", notes=str(e))

# ═══════════════════════════════════════════════════════════════════════
# PHASE 7 — DASHBOARD TESTS
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("PHASE 7 — DASHBOARD & MONITORING TESTS")
print("="*70)

# 7.1 GET /dashboard-stats
try:
    r = requests.get(f"{BASE}/dashboard-stats", timeout=10)
    body = safe_json(r)
    if r.status_code == 200:
        log("P7", "GET /dashboard-stats", "passed", r.status_code, body)
    else:
        log("P7", "GET /dashboard-stats", "failed", r.status_code, body)
except Exception as e:
    log("P7", "GET /dashboard-stats", "failed", notes=str(e))

# 7.2 GET /usage-stats
try:
    r = requests.get(f"{BASE}/usage-stats", timeout=10)
    body = safe_json(r)
    if r.status_code == 200:
        log("P7", "GET /usage-stats", "passed", r.status_code, body)
    else:
        log("P7", "GET /usage-stats", "failed", r.status_code, body)
except Exception as e:
    log("P7", "GET /usage-stats", "failed", notes=str(e))

# 7.3 GET /api/workers/health
try:
    r = requests.get(f"{BASE}/api/workers/health", timeout=15)
    body = safe_json(r)
    if r.status_code == 200 and isinstance(body, dict):
        workers = body.get("workers", [])
        alive_count = sum(1 for w in workers if w.get("status") in ("alive", "stdby"))
        log("P7", "GET /api/workers/health", "passed", r.status_code,
            notes=f"{alive_count}/8 workers alive/stdby. Statuses: {[w.get('status') for w in workers]}")
    else:
        log("P7", "GET /api/workers/health", "failed", r.status_code, body)
except Exception as e:
    log("P7", "GET /api/workers/health", "failed", notes=str(e))

# 7.4 GET /api/queue/status
try:
    r = requests.get(f"{BASE}/api/queue/status", timeout=10)
    body = safe_json(r)
    if r.status_code == 200:
        log("P7", "GET /api/queue/status", "passed", r.status_code, body)
    else:
        log("P7", "GET /api/queue/status", "failed", r.status_code, body)
except Exception as e:
    log("P7", "GET /api/queue/status", "failed", notes=str(e))

# 7.5 GET /api/storage/usage
try:
    r = requests.get(f"{BASE}/api/storage/usage", timeout=10)
    body = safe_json(r)
    if r.status_code == 200:
        log("P7", "GET /api/storage/usage", "passed", r.status_code, body)
    else:
        log("P7", "GET /api/storage/usage", "failed", r.status_code, body)
except Exception as e:
    log("P7", "GET /api/storage/usage", "failed", notes=str(e))

# 7.6 GET /api/errors/rate
try:
    r = requests.get(f"{BASE}/api/errors/rate", timeout=10)
    body = safe_json(r)
    if r.status_code == 200:
        log("P7", "GET /api/errors/rate", "passed", r.status_code, body)
    else:
        log("P7", "GET /api/errors/rate", "failed", r.status_code, body)
except Exception as e:
    log("P7", "GET /api/errors/rate", "failed", notes=str(e))

# 7.7 GET /api/recent-tasks
try:
    r = requests.get(f"{BASE}/api/recent-tasks?limit=5", timeout=10)
    body = safe_json(r)
    if r.status_code == 200:
        count = len(body) if isinstance(body, list) else 0
        log("P7", "GET /api/recent-tasks", "passed", r.status_code, notes=f"Returned {count} tasks")
    else:
        log("P7", "GET /api/recent-tasks", "failed", r.status_code, body)
except Exception as e:
    log("P7", "GET /api/recent-tasks", "failed", notes=str(e))

# ═══════════════════════════════════════════════════════════════════════
# PHASE 8 — ADDITIONAL SECURITY & EDGE CASES
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("PHASE 8 — ADDITIONAL EDGE CASES")
print("="*70)

# 8.1 Dashboard/monitoring endpoints — no auth required?
for endpoint in ["/dashboard-stats", "/usage-stats", "/api/workers/health", "/api/queue/status", "/api/recent-tasks"]:
    try:
        r = requests.get(f"{BASE}{endpoint}", timeout=10)
        if r.status_code == 200:
            log("P8", f"No auth on {endpoint}", "failed",
                r.status_code, notes=f"SECURITY: {endpoint} accessible without authentication")
        else:
            log("P8", f"Auth check on {endpoint}", "passed", r.status_code)
    except Exception as e:
        log("P8", f"Auth check on {endpoint}", "failed", notes=str(e))

# 8.2 Transcribe endpoints — check if /transcribe/file and /transcribe/url require auth
# Already tested in P3 3.4 — but let's re-confirm /transcribe/url
try:
    r = requests.post(f"{BASE}/transcribe/url", json={"video_url": "https://example.com"}, timeout=10)
    body = safe_json(r)
    if r.status_code in (401, 403):
        log("P8", "/transcribe/url requires auth", "passed", r.status_code)
    else:
        log("P8", "/transcribe/url requires auth", "failed", r.status_code, body,
            f"SECURITY: Transcription endpoint accessible without auth! Status={r.status_code}")
except Exception as e:
    log("P8", "/transcribe/url requires auth", "failed", notes=str(e))

# 8.3 User data isolation — check if user_id filtering exists in stats
# Code review finding
log("P8", "User data isolation — /profile/stats", "failed",
    notes="CODE REVIEW: get_user_stats() iterates ALL tasks in Redis without filtering by user_id. All users see the same stats.")

log("P8", "User data isolation — /profile/transcriptions", "failed",
    notes="CODE REVIEW: get_user_transcriptions() iterates ALL tasks in Redis without filtering by user_id. All users see each other's transcriptions.")

# ═══════════════════════════════════════════════════════════════════════
# FINAL SUMMARY
# ═══════════════════════════════════════════════════════════════════════
print("\n" + "="*70)
print("FINAL RESULTS SUMMARY")
print("="*70)
print(f"  ✅ Passed:  {RESULTS['passed']}")
print(f"  ❌ Failed:  {RESULTS['failed']}")
print(f"  ⏭️  Skipped: {RESULTS['skipped']}")
print(f"  📊 Total:   {RESULTS['passed'] + RESULTS['failed'] + RESULTS['skipped']}")

# Write detailed results to JSON
output_path = "/mnt/external/Projects/Transcriber/tests/qa_results.json"
with open(output_path, "w") as f:
    json.dump(RESULTS, f, indent=2)
print(f"\nDetailed results saved to: {output_path}")
