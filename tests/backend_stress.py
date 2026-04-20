#!/usr/bin/env python3
"""Soundink Backend Stress Test — 20 accounts, concurrent transcriptions + summarization."""
import asyncio
import aiohttp
import json
import math
import os
import random
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

# ═══════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════
BASE_URL = "http://localhost:8002"
NUM_ACCOUNTS = 20
CONCURRENT_WORKERS = 8
TEST_PREFIX = "soundink_test_"
POLL_TIMEOUT = 300
POLL_INTERVAL = 5
FILE_UPLOAD_RATIO = 0.3  # 6 file uploads, 14 URL-based

YOUTUBE_URLS = [
    "https://www.youtube.com/watch?v=dQw4w9WgXcQ",
    "https://www.youtube.com/watch?v=9bZkp7q19f0",
    "https://www.youtube.com/watch?v=JGwWNGJdvx8",
    "https://www.youtube.com/watch?v=kJQP7kiw5Fk",
    "https://www.youtube.com/watch?v=fJ9rUzIMcZQ",
    "https://www.youtube.com/watch?v=3JZ_D3ELwOQ",
    "https://www.youtube.com/watch?v=ZZ5LpwO-An4",
    "https://www.youtube.com/watch?v=hT_nvWreIhg",
    "https://www.youtube.com/watch?v=09R8_2nJtjg",
    "https://www.youtube.com/watch?v=OPf0YbXqDm0",
    "https://www.youtube.com/watch?v=e-ORhEE9VVg",
    "https://www.youtube.com/watch?v=CevxZvSJLk8",
    "https://www.youtube.com/watch?v=y6120QOlsfU",
    "https://www.youtube.com/watch?v=60ItHLz5WEA",
]

FILE_AUDIO_URLS = [
    "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-1.mp3",
    "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-2.mp3",
    "https://www.soundhelix.com/examples/mp3/SoundHelix-Song-3.mp3",
]

TESTS_DIR = Path(__file__).parent
AUDIO_DIR = TESTS_DIR / "audio"
ACCOUNTS_FILE = TESTS_DIR / "accounts.json"
RESULTS_FILE = TESTS_DIR / "stress_results.json"

# ═══════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════

def ts():
    """Current timestamp string for logging."""
    return datetime.now().strftime("%H:%M:%S")


def random_birthdate():
    year = random.randint(1980, 2000)
    month = random.randint(1, 12)
    day = random.randint(1, 28)
    return f"{year}-{month:02d}-{day:02d}"


# ═══════════════════════════════════════════════
# PHASE 0 — Download audio files
# ═══════════════════════════════════════════════

async def download_audio_files():
    """Download test audio files if not already present."""
    AUDIO_DIR.mkdir(exist_ok=True)
    async with aiohttp.ClientSession() as session:
        for i, url in enumerate(FILE_AUDIO_URLS):
            filename = f"SoundHelix-Song-{i+1}.mp3"
            filepath = AUDIO_DIR / filename
            if filepath.exists() and filepath.stat().st_size > 100_000:
                print(f"[{ts()}] Audio file already exists: {filename}")
                continue
            print(f"[{ts()}] Downloading {filename}...")
            try:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=120)) as resp:
                    if resp.status == 200:
                        data = await resp.read()
                        filepath.write_bytes(data)
                        print(f"[{ts()}] ✅ Downloaded {filename} ({len(data) / 1024 / 1024:.1f} MB)")
                    else:
                        print(f"[{ts()}] ❌ Failed to download {filename}: HTTP {resp.status}")
            except Exception as e:
                print(f"[{ts()}] ❌ Error downloading {filename}: {e}")


# ═══════════════════════════════════════════════
# PHASE 1 — Account Creation
# ═══════════════════════════════════════════════

async def create_accounts():
    """Create NUM_ACCOUNTS test accounts sequentially."""
    accounts = []
    creation_results = []

    async with aiohttp.ClientSession() as session:
        for n in range(1, NUM_ACCOUNTS + 1):
            short_id = uuid.uuid4().hex[:8]
            email = f"{TEST_PREFIX}{short_id}@stresstest.com"
            password = 'REDACTED_PRIVATE_CREDENTIAL'
            full_name = f"STRESS_TEST User {n}"
            birthdate = random_birthdate()
            gender = "male" if n % 2 == 0 else "female"

            start = time.monotonic()
            try:
                async with session.post(
                    f"{BASE_URL}/auth/register",
                    json={
                        "email": email,
                        "password": password,
                        "full_name": full_name,
                        "birthdate": birthdate,
                        "gender": gender,
                    },
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    elapsed_ms = (time.monotonic() - start) * 1000
                    body = await resp.json()

                    if resp.status == 200 and body.get("session"):
                        token = body["session"]["access_token"]
                        user_id = body["user"]["id"]
                        account = {
                            "index": n,
                            "email": email,
                            "password": password,
                            "token": token,
                            "user_id": user_id,
                        }
                        accounts.append(account)
                        creation_results.append({
                            "index": n, "email": email, "status": "success",
                            "elapsed_ms": round(elapsed_ms, 1),
                        })
                        print(f"[{ts()}] ✅ Created account {n}/{NUM_ACCOUNTS}: {email}")
                    else:
                        creation_results.append({
                            "index": n, "email": email, "status": "failed",
                            "elapsed_ms": round(elapsed_ms, 1),
                            "error": json.dumps(body),
                        })
                        print(f"[{ts()}] ❌ Failed account {n}/{NUM_ACCOUNTS}: {email} — {body}")
            except Exception as e:
                elapsed_ms = (time.monotonic() - start) * 1000
                creation_results.append({
                    "index": n, "email": email, "status": "error",
                    "elapsed_ms": round(elapsed_ms, 1), "error": str(e),
                })
                print(f"[{ts()}] ❌ Error creating account {n}/{NUM_ACCOUNTS}: {e}")

            await asyncio.sleep(0.5)

    # Write accounts.json for frontend_stress.py
    ACCOUNTS_FILE.write_text(json.dumps(accounts, indent=2))
    print(f"\n[{ts()}] 📝 Wrote {len(accounts)} accounts to {ACCOUNTS_FILE}")
    return accounts, creation_results


# ═══════════════════════════════════════════════
# PHASE 2 — Concurrent Transcription
# ═══════════════════════════════════════════════

async def submit_and_poll_url(session, account, youtube_url, job_num, total, sem):
    """Submit a URL transcription job and poll until complete."""
    async with sem:
        result = {
            "account_index": account["index"],
            "email": account["email"],
            "job_type": "url",
            "youtube_url": youtube_url,
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        }
        headers = {"Authorization": f"Bearer {account['token']}"}

        try:
            async with session.post(
                f"{BASE_URL}/transcribe/url",
                json={"video_url": youtube_url},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=60),
            ) as resp:
                body = await resp.json()
                if resp.status != 200:
                    result["status"] = "submit_failed"
                    result["error"] = json.dumps(body)
                    print(f"[{ts()}] ❌ Job {job_num}/{total} submit failed: {body}")
                    return result

                task_id = body.get("task_id")
                result["task_id"] = task_id
                print(f"[{ts()}] 🚀 Job {job_num}/{total} submitted (URL) — task: {task_id}")
        except Exception as e:
            result["status"] = "submit_error"
            result["error"] = str(e)
            print(f"[{ts()}] ❌ Job {job_num}/{total} submit error: {e}")
            return result

        # Poll
        return await poll_task(session, headers, task_id, job_num, total, result)


async def submit_and_poll_file(session, account, audio_path, job_num, total, sem):
    """Submit a file upload transcription job and poll until complete."""
    async with sem:
        result = {
            "account_index": account["index"],
            "email": account["email"],
            "job_type": "file",
            "audio_file": str(audio_path.name),
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        }
        headers = {"Authorization": f"Bearer {account['token']}"}

        try:
            data = aiohttp.FormData()
            data.add_field(
                "file",
                open(audio_path, "rb"),
                filename=audio_path.name,
                content_type="audio/mpeg",
            )
            async with session.post(
                f"{BASE_URL}/transcribe/file",
                data=data,
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=120),
            ) as resp:
                body = await resp.json()
                if resp.status != 200:
                    result["status"] = "submit_failed"
                    result["error"] = json.dumps(body)
                    print(f"[{ts()}] ❌ Job {job_num}/{total} submit failed (file): {body}")
                    return result

                task_id = body.get("task_id")
                result["task_id"] = task_id
                print(f"[{ts()}] 🚀 Job {job_num}/{total} submitted (FILE) — task: {task_id}")
        except Exception as e:
            result["status"] = "submit_error"
            result["error"] = str(e)
            print(f"[{ts()}] ❌ Job {job_num}/{total} submit error (file): {e}")
            return result

        return await poll_task(session, headers, task_id, job_num, total, result)


async def poll_task(session, headers, task_id, job_num, total, result):
    """Poll a task until completed, failed, or timeout."""
    start = time.monotonic()
    while True:
        elapsed = time.monotonic() - start
        if elapsed > POLL_TIMEOUT:
            result["status"] = "timeout"
            result["duration_seconds"] = round(elapsed, 1)
            print(f"[{ts()}] ⏱ Job {job_num}/{total} TIMED OUT after {POLL_TIMEOUT}s")
            return result

        await asyncio.sleep(POLL_INTERVAL)

        try:
            async with session.get(
                f"{BASE_URL}/status/{task_id}",
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                body = await resp.json()
                status = body.get("status", "unknown")

                if status == "completed":
                    duration = time.monotonic() - start
                    result["status"] = "completed"
                    result["duration_seconds"] = round(duration, 1)
                    result["transcript_length"] = len(body.get("transcript", "") or "")
                    result["transcript_preview"] = (body.get("transcript", "") or "")[:200]
                    result["completed_at"] = datetime.now(timezone.utc).isoformat()
                    jtype = result["job_type"].upper()
                    print(f"[{ts()}] ✅ Job {job_num}/{total} completed in {duration:.0f}s ({jtype})")
                    return result

                elif status == "failed":
                    duration = time.monotonic() - start
                    result["status"] = "failed"
                    result["duration_seconds"] = round(duration, 1)
                    result["error"] = body.get("error", "unknown error")
                    result["completed_at"] = datetime.now(timezone.utc).isoformat()
                    print(f"[{ts()}] ❌ Job {job_num}/{total} FAILED: {result['error']}")
                    return result

        except Exception as e:
            # Network error during poll — keep trying
            pass


async def run_transcriptions(accounts):
    """Submit and poll all transcription jobs concurrently."""
    sem = asyncio.Semaphore(CONCURRENT_WORKERS)
    tasks = []
    total = len(accounts)

    async with aiohttp.ClientSession() as session:
        job_num = 0
        for account in accounts:
            job_num += 1
            idx = account["index"]

            if idx <= 14:
                # URL-based
                url = YOUTUBE_URLS[(idx - 1) % len(YOUTUBE_URLS)]
                tasks.append(submit_and_poll_url(session, account, url, job_num, total, sem))
            else:
                # File upload
                file_idx = (idx - 15) % len(FILE_AUDIO_URLS)
                audio_path = AUDIO_DIR / f"SoundHelix-Song-{file_idx + 1}.mp3"
                tasks.append(submit_and_poll_file(session, account, audio_path, job_num, total, sem))

        results = await asyncio.gather(*tasks, return_exceptions=True)

    # Convert exceptions to error dicts
    final = []
    for i, r in enumerate(results):
        if isinstance(r, Exception):
            final.append({
                "account_index": accounts[i]["index"],
                "status": "exception",
                "error": str(r),
            })
        else:
            final.append(r)

    return final


# ═══════════════════════════════════════════════
# PHASE 3 — Concurrent Summarization
# ═══════════════════════════════════════════════

async def run_summarizations(accounts, transcription_results):
    """Summarize all completed transcriptions concurrently."""
    completed = [
        (accounts[r["account_index"] - 1], r)
        for r in transcription_results
        if r.get("status") == "completed" and r.get("transcript_preview")
    ]

    if not completed:
        print(f"[{ts()}] ⚠️  No completed transcriptions to summarize")
        return []

    print(f"\n[{ts()}] 📝 Starting summarization for {len(completed)} completed transcriptions")

    async def summarize_one(session, account, t_result, idx, total):
        headers = {"Authorization": f"Bearer {account['token']}"}
        start = time.monotonic()
        result = {
            "account_index": account["index"],
            "email": account["email"],
            "submitted_at": datetime.now(timezone.utc).isoformat(),
        }

        # We need the full transcript — re-fetch from status endpoint
        try:
            async with session.get(
                f"{BASE_URL}/status/{t_result['task_id']}",
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                body = await resp.json()
                transcript = body.get("transcript", "")
        except Exception as e:
            result["status"] = "fetch_error"
            result["error"] = str(e)
            return result

        if not transcript:
            result["status"] = "no_transcript"
            return result

        try:
            async with session.post(
                f"{BASE_URL}/transcribe/process",
                json={"transcript": transcript, "action": "summarise"},
                headers=headers,
                timeout=aiohttp.ClientTimeout(total=120),
            ) as resp:
                elapsed_ms = (time.monotonic() - start) * 1000
                body = await resp.json()

                if resp.status == 200:
                    result["status"] = "success"
                    result["duration_ms"] = round(elapsed_ms, 1)
                    result["summary_length"] = len(body.get("result", ""))
                    result["completed_at"] = datetime.now(timezone.utc).isoformat()
                    print(f"[{ts()}] ✅ Summary {idx}/{total} done in {elapsed_ms:.0f}ms")
                else:
                    result["status"] = "failed"
                    result["duration_ms"] = round(elapsed_ms, 1)
                    result["error"] = json.dumps(body)
                    print(f"[{ts()}] ❌ Summary {idx}/{total} failed: {body}")

        except Exception as e:
            elapsed_ms = (time.monotonic() - start) * 1000
            result["status"] = "error"
            result["duration_ms"] = round(elapsed_ms, 1)
            result["error"] = str(e)
            print(f"[{ts()}] ❌ Summary {idx}/{total} error: {e}")

        return result

    async with aiohttp.ClientSession() as session:
        tasks = []
        for i, (account, t_result) in enumerate(completed):
            tasks.append(summarize_one(session, account, t_result, i + 1, len(completed)))
        results = await asyncio.gather(*tasks, return_exceptions=True)

    final = []
    for i, r in enumerate(results):
        if isinstance(r, Exception):
            final.append({"status": "exception", "error": str(r)})
        else:
            final.append(r)
    return final


# ═══════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════

async def main():
    run_start = time.monotonic()
    run_at = datetime.now(timezone.utc).isoformat()

    print("═" * 50)
    print("  SOUNDINK BACKEND STRESS TEST")
    print(f"  Accounts: {NUM_ACCOUNTS} | Workers: {CONCURRENT_WORKERS}")
    print("═" * 50)
    print()

    # Phase 0 — Download audio files
    print("── Phase 0: Downloading audio files ──")
    await download_audio_files()
    print()

    # Phase 1 — Create accounts
    print("── Phase 1: Creating accounts ──")
    accounts, creation_results = await create_accounts()
    if not accounts:
        print("❌ No accounts created — aborting")
        sys.exit(1)
    print()

    # Phase 2 — Transcriptions
    print("── Phase 2: Concurrent transcriptions ──")
    transcription_results = await run_transcriptions(accounts)
    print()

    # Phase 3 — Summarizations
    print("── Phase 3: Concurrent summarizations ──")
    summarization_results = await run_summarizations(accounts, transcription_results)
    print()

    # Phase 4 — Write results
    total_duration = time.monotonic() - run_start
    errors = []
    for r in creation_results:
        if r.get("status") != "success":
            errors.append({"phase": "account_creation", **r})
    for r in transcription_results:
        if r.get("status") not in ("completed",):
            errors.append({"phase": "transcription", **r})
    for r in summarization_results:
        if r.get("status") != "success":
            errors.append({"phase": "summarization", **r})

    results = {
        "run_at": run_at,
        "total_duration_seconds": round(total_duration, 1),
        "phases": {
            "account_creation": creation_results,
            "transcription": transcription_results,
            "summarization": summarization_results,
        },
        "errors": errors,
    }

    RESULTS_FILE.write_text(json.dumps(results, indent=2, default=str))
    print(f"[{ts()}] 📝 Results written to {RESULTS_FILE}")

    # Quick summary
    created = sum(1 for r in creation_results if r["status"] == "success")
    t_completed = sum(1 for r in transcription_results if r.get("status") == "completed")
    t_failed = sum(1 for r in transcription_results if r.get("status") == "failed")
    t_timeout = sum(1 for r in transcription_results if r.get("status") == "timeout")
    s_success = sum(1 for r in summarization_results if r.get("status") == "success")

    print(f"\n{'═' * 50}")
    print(f"  BACKEND STRESS TEST COMPLETE — {total_duration:.0f}s total")
    print(f"  Accounts: {created}/{NUM_ACCOUNTS} created")
    print(f"  Transcriptions: {t_completed} done, {t_failed} failed, {t_timeout} timed out")
    print(f"  Summarizations: {s_success}/{len(summarization_results)} successful")
    print(f"  Errors: {len(errors)} total")
    print(f"{'═' * 50}")


if __name__ == "__main__":
    asyncio.run(main())
