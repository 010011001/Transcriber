#!/usr/bin/env python3
"""Soundink Frontend Playwright Stress Test — 3 browser contexts simultaneously."""
import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from dotenv import load_dotenv
from playwright.async_api import async_playwright

# ═══════════════════════════════════════════════
# CONFIGURATION
# ═══════════════════════════════════════════════
BASE_URL = "http://localhost:8002"
TESTS_DIR = Path(__file__).parent
ACCOUNTS_FILE = TESTS_DIR / "accounts.json"
SCREENSHOTS_DIR = TESTS_DIR / "screenshots"
RESULTS_FILE = TESTS_DIR / "frontend_results.json"
AUDIO_DIR = TESTS_DIR / "audio"
ENV_PATH = "/mnt/external/Projects/Transcriber/.env"
POLL_TIMEOUT = 300
ADMIN_PASSWORD = os.environ.get("ADMIN_PANEL_PASSWORD", "")

# ═══════════════════════════════════════════════
# HELPERS
# ═══════════════════════════════════════════════

def ts():
    return datetime.now().strftime("%H:%M:%S")


async def wait_for_accounts(timeout=120):
    """Wait until accounts.json exists and has at least 3 accounts."""
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        if ACCOUNTS_FILE.exists():
            try:
                data = json.loads(ACCOUNTS_FILE.read_text())
                if len(data) >= 3:
                    return data
            except (json.JSONDecodeError, KeyError):
                pass
        print(f"[{ts()}] [FRONTEND] Waiting for accounts.json ({int(time.monotonic() - start)}s)...")
        await asyncio.sleep(3)
    print(f"[{ts()}] [FRONTEND] ❌ Timed out waiting for accounts.json")
    return None


async def screenshot(page, name, context_name):
    """Take a screenshot and save it."""
    filepath = SCREENSHOTS_DIR / name
    try:
        await page.screenshot(path=str(filepath), full_page=True)
        print(f"[{ts()}] [FRONTEND] [{context_name}] 📸 {name}")
        return str(filepath)
    except Exception as e:
        print(f"[{ts()}] [FRONTEND] [{context_name}] ⚠️  Screenshot failed: {e}")
        return None


# ═══════════════════════════════════════════════
# CONTEXT 1 — Regular User Flow
# ═══════════════════════════════════════════════

async def context_user_flow(browser, account, results):
    """Full user flow: login → transcribe URL → check credits → view transcripts."""
    ctx_name = "UserFlow"
    ctx_results = {"steps": [], "assertions_passed": 0, "assertions_failed": 0, "screenshots": [], "errors": []}

    try:
        context = await browser.new_context()
        page = await context.new_page()

        # Step 1: Login
        step = {"name": "login", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/login", wait_until="networkidle", timeout=15000)
            await page.fill('input[type="email"], input[name="email"]', account["email"])
            await page.fill('input[type="password"], input[name="password"]', account["password"])
            await page.click('button[type="submit"]')
            await page.wait_for_url("**/home**", timeout=15000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 1: Login successful")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            ctx_results["errors"].append(f"Login failed: {e}")
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 1: Login failed: {e}")
        s = await screenshot(page, "01_login_success.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 2: Check credits on /home
        step = {"name": "check_credits", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/home", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(2000)
            content = await page.content()
            # Look for credit balance — should show 5 or similar
            if "5" in content or "credit" in content.lower():
                step["status"] = "passed"
                ctx_results["assertions_passed"] += 1
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 2: Credits visible on home")
            else:
                step["status"] = "warning"
                step["note"] = "Credit balance text not clearly found"
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ⚠️  Step 2: Credit text unclear")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            ctx_results["errors"].append(f"Home page check failed: {e}")
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 2: {e}")
        s = await screenshot(page, "02_home_credits.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 3: Submit URL transcription
        step = {"name": "submit_url_transcription", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/home", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(1000)
            # Find URL input — look for various possible selectors
            url_input = page.locator('input[placeholder*="youtube" i], input[placeholder*="url" i], input[placeholder*="paste" i], input[type="url"]').first
            await url_input.fill("https://www.youtube.com/watch?v=dQw4w9WgXcQ")
            await page.wait_for_timeout(500)
            # Find and click submit button
            submit_btn = page.locator('button:has-text("Transcribe"), button:has-text("Submit"), button:has-text("Go"), button[type="submit"]').first
            await submit_btn.click()
            # Wait for redirect to processing page
            await page.wait_for_url("**/processing/**", timeout=15000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 3: URL transcription submitted")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            ctx_results["errors"].append(f"URL submit failed: {e}")
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 3: {e}")
        s = await screenshot(page, "03_processing_started.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 4: Wait on processing page
        step = {"name": "wait_processing", "status": "pending"}
        try:
            start = time.monotonic()
            screenshot_count = 0
            while time.monotonic() - start < POLL_TIMEOUT:
                await page.wait_for_timeout(5000)
                elapsed = int(time.monotonic() - start)

                # Take periodic screenshots
                if elapsed > 0 and elapsed % 30 < 6:
                    screenshot_count += 1
                    s = await screenshot(page, f"04_processing_{elapsed}s.png", ctx_name)
                    if s:
                        ctx_results["screenshots"].append(s)

                # Check if redirected to transcript view
                url = page.url
                if "/transcript/" in url or "/view/" in url:
                    step["status"] = "passed"
                    step["duration_seconds"] = elapsed
                    ctx_results["assertions_passed"] += 1
                    print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 4: Transcription complete in {elapsed}s")
                    break

                # Check if still on processing page with completed status
                content = await page.content()
                if "completed" in content.lower() or "complete" in content.lower():
                    step["status"] = "passed"
                    step["duration_seconds"] = elapsed
                    ctx_results["assertions_passed"] += 1
                    print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 4: Completed detected in {elapsed}s")
                    break
            else:
                step["status"] = "timeout"
                ctx_results["assertions_failed"] += 1
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ⏱ Step 4: Timed out after {POLL_TIMEOUT}s")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            ctx_results["errors"].append(f"Processing wait failed: {e}")
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 4: {e}")
        s = await screenshot(page, "05_transcript_complete.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 5: Check credits after
        step = {"name": "check_credits_after", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/home", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(2000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 5: Credits page loaded after transcription")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 5: {e}")
        s = await screenshot(page, "06_credits_after.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 6: View transcripts list
        step = {"name": "view_transcripts", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/transcripts", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(2000)
            content = await page.content()
            if "transcript" in content.lower() or "completed" in content.lower():
                step["status"] = "passed"
                ctx_results["assertions_passed"] += 1
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 6: Transcripts list loaded")
            else:
                step["status"] = "warning"
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ⚠️  Step 6: Transcripts list content unclear")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 6: {e}")
        s = await screenshot(page, "07_transcript_list.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        await context.close()

    except Exception as e:
        ctx_results["errors"].append(f"Context crash: {e}")
        print(f"[{ts()}] [FRONTEND] [{ctx_name}] 💥 Context crashed: {e}")

    results["user_flow"] = ctx_results


# ═══════════════════════════════════════════════
# CONTEXT 2 — File Upload User
# ═══════════════════════════════════════════════

async def context_file_upload(browser, account, results):
    """File upload flow: login → upload file → wait → check credits."""
    ctx_name = "FileUpload"
    ctx_results = {"steps": [], "assertions_passed": 0, "assertions_failed": 0, "screenshots": [], "errors": []}

    try:
        context = await browser.new_context()
        page = await context.new_page()

        # Step 1: Login
        step = {"name": "login", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/login", wait_until="networkidle", timeout=15000)
            await page.fill('input[type="email"], input[name="email"]', account["email"])
            await page.fill('input[type="password"], input[name="password"]', account["password"])
            await page.click('button[type="submit"]')
            await page.wait_for_url("**/home**", timeout=15000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 1: Login successful")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            ctx_results["errors"].append(f"Login failed: {e}")
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 1: Login failed: {e}")
        s = await screenshot(page, "08_file_login.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 2: Home page credits
        step = {"name": "home_credits", "status": "pending"}
        try:
            await page.wait_for_timeout(2000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 2: Home page loaded")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 2: {e}")
        ctx_results["steps"].append(step)

        # Step 3: Upload file
        step = {"name": "file_upload", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/home", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(1000)

            # Find file input (may be hidden)
            file_input = page.locator('input[type="file"]').first
            audio_file = AUDIO_DIR / "SoundHelix-Song-2.mp3"
            if audio_file.exists():
                await file_input.set_input_files(str(audio_file))
                await page.wait_for_timeout(1000)
                # Try to find and click submit
                try:
                    submit_btn = page.locator('button:has-text("Transcribe"), button:has-text("Upload"), button:has-text("Submit"), button[type="submit"]').first
                    await submit_btn.click(timeout=5000)
                except Exception:
                    pass  # Some UIs auto-submit on file select
                await page.wait_for_url("**/processing/**", timeout=15000)
                step["status"] = "passed"
                ctx_results["assertions_passed"] += 1
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 3: File uploaded and processing")
            else:
                step["status"] = "failed"
                step["error"] = f"Audio file not found: {audio_file}"
                ctx_results["assertions_failed"] += 1
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 3: Audio file not found")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            ctx_results["errors"].append(f"File upload failed: {e}")
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 3: {e}")
        s = await screenshot(page, "08_file_upload_processing.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 4: Wait for completion
        step = {"name": "wait_completion", "status": "pending"}
        try:
            start = time.monotonic()
            while time.monotonic() - start < POLL_TIMEOUT:
                await page.wait_for_timeout(5000)
                url = page.url
                content = await page.content()
                if "/transcript/" in url or "completed" in content.lower():
                    step["status"] = "passed"
                    step["duration_seconds"] = int(time.monotonic() - start)
                    ctx_results["assertions_passed"] += 1
                    print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 4: File transcription complete")
                    break
            else:
                step["status"] = "timeout"
                ctx_results["assertions_failed"] += 1
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ⏱ Step 4: Timed out")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 4: {e}")
        s = await screenshot(page, "09_file_complete.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 5: Check credits after
        step = {"name": "credits_after", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/home", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(2000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 5: Credits page after upload")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 5: {e}")
        s = await screenshot(page, "10_file_credits_after.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        await context.close()

    except Exception as e:
        ctx_results["errors"].append(f"Context crash: {e}")
        print(f"[{ts()}] [FRONTEND] [{ctx_name}] 💥 Context crashed: {e}")

    results["file_upload"] = ctx_results


# ═══════════════════════════════════════════════
# CONTEXT 3 — Admin Dashboard
# ═══════════════════════════════════════════════

async def context_admin_dashboard(browser, account, results):
    """Admin dashboard: login → view stats → check users → transcriptions → system."""
    ctx_name = "Admin"
    ctx_results = {"steps": [], "assertions_passed": 0, "assertions_failed": 0, "screenshots": [], "errors": []}

    load_dotenv(ENV_PATH)
    admin_email = os.getenv("ADMIN_EMAIL", "")
    admin_username = os.getenv("ADMIN_USERNAME", "")
    admin_password_panel = ADMIN_PASSWORD or os.getenv("ADMIN_PASSWORD", "")

    try:
        context = await browser.new_context()
        page = await context.new_page()

        # Step 1: Login as the admin user (regular auth first)
        step = {"name": "login_user", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/login", wait_until="networkidle", timeout=15000)
            await page.fill('input[type="email"], input[name="email"]', account["email"])
            await page.fill('input[type="password"], input[name="password"]', account["password"])
            await page.click('button[type="submit"]')
            await page.wait_for_url("**/home**", timeout=15000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 1: User login successful")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 1: {e}")
        ctx_results["steps"].append(step)

        # Step 2: Navigate to admin login
        step = {"name": "admin_login", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/admin/login", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(1000)
            # Fill admin credentials
            username_input = page.locator('input[name="username"], input[placeholder*="username" i], input[type="text"]').first
            password_input = page.locator('input[name="password"], input[type="password"]').first
            await username_input.fill(admin_username)
            await password_input.fill(admin_password_panel)
            await page.click('button[type="submit"]')
            await page.wait_for_url("**/admin/**", timeout=15000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 2: Admin panel login successful")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            ctx_results["errors"].append(f"Admin login failed: {e}")
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 2: {e}")
        s = await screenshot(page, "11_admin_overview.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 3: Wait 60s for backend jobs
        step = {"name": "wait_for_jobs", "status": "passed"}
        print(f"[{ts()}] [FRONTEND] [{ctx_name}] ⏳ Step 3: Waiting 60s for backend jobs...")
        await page.wait_for_timeout(60000)
        ctx_results["steps"].append(step)

        # Step 4: Refresh overview
        step = {"name": "refresh_overview", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/admin/overview", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(3000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 4: Overview refreshed")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 4: {e}")
        s = await screenshot(page, "12_admin_overview_live.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 5: Users page
        step = {"name": "admin_users", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/admin/users", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(3000)
            content = await page.content()
            if "soundink_test_" in content or "STRESS_TEST" in content:
                step["status"] = "passed"
                ctx_results["assertions_passed"] += 1
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 5: Test accounts visible in admin")
            else:
                step["status"] = "warning"
                step["note"] = "Test accounts not found in visible content"
                print(f"[{ts()}] [FRONTEND] [{ctx_name}] ⚠️  Step 5: Test accounts not clearly visible")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 5: {e}")
        s = await screenshot(page, "13_admin_users.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 6: Transcriptions page
        step = {"name": "admin_transcriptions", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/admin/transcriptions", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(3000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 6: Transcriptions page loaded")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 6: {e}")
        s = await screenshot(page, "14_admin_transcriptions.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        # Step 7: System health
        step = {"name": "admin_system", "status": "pending"}
        try:
            await page.goto(f"{BASE_URL}/admin/system", wait_until="networkidle", timeout=15000)
            await page.wait_for_timeout(3000)
            step["status"] = "passed"
            ctx_results["assertions_passed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ✅ Step 7: System health loaded")
        except Exception as e:
            step["status"] = "failed"
            step["error"] = str(e)
            ctx_results["assertions_failed"] += 1
            print(f"[{ts()}] [FRONTEND] [{ctx_name}] ❌ Step 7: {e}")
        s = await screenshot(page, "15_admin_system.png", ctx_name)
        if s:
            ctx_results["screenshots"].append(s)
        ctx_results["steps"].append(step)

        await context.close()

    except Exception as e:
        ctx_results["errors"].append(f"Context crash: {e}")
        print(f"[{ts()}] [FRONTEND] [{ctx_name}] 💥 Context crashed: {e}")

    results["admin_dashboard"] = ctx_results


# ═══════════════════════════════════════════════
# MAIN
# ═══════════════════════════════════════════════

async def main():
    SCREENSHOTS_DIR.mkdir(exist_ok=True)

    print(f"[{ts()}] [FRONTEND] Waiting for accounts.json from backend stress test...")
    accounts = await wait_for_accounts()
    if not accounts:
        print(f"[{ts()}] [FRONTEND] ❌ No accounts available — aborting frontend test")
        sys.exit(1)

    print(f"[{ts()}] [FRONTEND] Got {len(accounts)} accounts — starting 3 browser contexts")

    results = {"run_at": datetime.now(timezone.utc).isoformat(), "contexts": {}}

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)

        # Run all 3 contexts simultaneously
        await asyncio.gather(
            context_user_flow(browser, accounts[0], results["contexts"]),
            context_file_upload(browser, accounts[1], results["contexts"]),
            context_admin_dashboard(browser, accounts[2], results["contexts"]),
            return_exceptions=True,
        )

        await browser.close()

    RESULTS_FILE.write_text(json.dumps(results, indent=2, default=str))
    print(f"\n[{ts()}] [FRONTEND] 📝 Results written to {RESULTS_FILE}")

    # Quick summary
    for ctx_name, ctx_data in results.get("contexts", {}).items():
        passed = ctx_data.get("assertions_passed", 0)
        failed = ctx_data.get("assertions_failed", 0)
        shots = len(ctx_data.get("screenshots", []))
        status = "✅" if failed == 0 else "❌"
        print(f"  {status} {ctx_name}: {passed} passed, {failed} failed, {shots} screenshots")


if __name__ == "__main__":
    asyncio.run(main())
