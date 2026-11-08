"""
PR 3 verification — drive a real Chromium browser against the LIVE
prod site and confirm the first-run banner and header greeting work.
"""

# Test credentials live only in the ignored .env.test file.
from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

import asyncio
from playwright.async_api import async_playwright

EMAIL = "idor_test_owner@example.com"
PASSWORD = _test_environ['SOUNDINK_TEST_OWNER_PASSWORD']

async def main():
    results = []
    def ok(msg, name):
        print(f"  PASS  {msg}")
        results.append((name, "PASS"))
    def fail(msg, name):
        print(f"  FAIL  {msg}")
        results.append((name, "FAIL"))

    async with async_playwright() as p:
        browser = await p.chromium.launch()
        context = await browser.new_context(viewport={"width": 1280, "height": 800})
        page = await context.new_page()

        # Login via direct cookie (page.request shares cookie jar with page)
        login = await page.request.post(
            "https://api.soundinked.com/auth/login",
            data={"email": EMAIL, "password": PASSWORD},
            headers={"Origin": "https://soundinked.com"},
        )
        if login.status != 200:
            fail(f"login returned {login.status}", "login")
            await browser.close()
            return
        ok("login via direct API + cookie jar", "login")

        # ── 1. First-run banner appears on /transcripts ─────────────
        # The test account (idor_test_owner) has 10 transcripts, so to
        # test the banner path we stub the dashboard data fetch to
        # return 0 transcripts. This simulates a brand-new user.
        async def stub_dashboard(route):
            await route.fulfill(
                status=200,
                content_type="application/json",
                body='{"tasks": [], "total": 0}'
            )
        await page.route("**/api/recent*", stub_dashboard)
        await page.route("**/dashboard-stats", stub_dashboard)

        # Wipe localStorage to get a fresh first-run state
        await page.goto("https://soundinked.com/transcripts")
        await page.evaluate("localStorage.clear()")
        await page.reload()
        await page.wait_for_load_state("networkidle")
        await asyncio.sleep(2.5)  # let initial load + dashboard fetch settle

        banner = page.get_by_test_id("first-run-banner")
        try:
            await banner.wait_for(state="visible", timeout=8000)
            banner_text = (await banner.inner_text())[:100].replace("\n", " ")
            ok(f"first-run banner visible: {banner_text!r}", "banner visible")
        except Exception as e:
            fail(f"first-run banner did not appear within 8s: {type(e).__name__}", "banner visible")

        # ── 2. Header says "Welcome" (not "Welcome back") for new state ─
        # With the stub returning 0 transcripts, the dashboard will set
        # the marker to "no transcripts" and the header should show
        # "Welcome" (not "Welcome back").
        try:
            greeting = page.get_by_test_id("header-greeting")
            await greeting.wait_for(state="visible", timeout=5000)
            greeting_text = (await greeting.inner_text()).strip()
            if greeting_text == "Welcome":
                ok(f"header greeting is 'Welcome' (zero transcripts): {greeting_text!r}", "greeting is Welcome")
            elif greeting_text == "Welcome back":
                fail("header says 'Welcome back' but stubbed data has 0 transcripts — marker not respected?", "greeting is Welcome")
            else:
                fail(f"unexpected greeting: {greeting_text!r}", "greeting is Welcome")
        except Exception as e:
            fail(f"could not find header-greeting: {type(e).__name__}", "greeting is Welcome")

        # ── 3. X dismisses, persists, gone after reload ──────────────
        try:
            x_button = banner.locator("button").first
            await x_button.click()
            await asyncio.sleep(0.5)
            seen = await page.evaluate("localStorage.getItem('soundink_first_run_seen')")
            if not seen:
                fail("X click did not write to localStorage", "X persists")
            else:
                ok(f"X click wrote to localStorage: {seen[:30]}...", "X persists")

            await page.reload()
            await page.wait_for_load_state("networkidle")
            await asyncio.sleep(1.5)
            banner_count_after = await page.get_by_test_id("first-run-banner").count()
            if banner_count_after == 0:
                ok("after reload, banner is gone", "reload suppressed")
            else:
                visible_after = await page.get_by_test_id("first-run-banner").first.is_visible()
                if not visible_after:
                    ok("after reload, banner exists in DOM but not visible", "reload suppressed")
                else:
                    fail("after reload, banner reappeared", "reload suppressed")
        except Exception as e:
            fail(f"X dismiss flow failed: {type(e).__name__}: {e}", "X persists")

        # ── 4. Mobile viewport: banner doesn't push the upload box off ─
        await context.close()
        mobile = await p.chromium.launch()
        mobile_context = await mobile.new_context(
            viewport={"width": 375, "height": 667},
            user_agent="Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15"
        )
        mp = await mobile_context.new_page()
        # Login on mobile
        await mp.request.post(
            "https://api.soundinked.com/auth/login",
            data={"email": EMAIL, "password": PASSWORD},
            headers={"Origin": "https://soundinked.com"},
        )
        # Stub dashboard on mobile too
        async def stub_mobile(route):
            await route.fulfill(
                status=200,
                content_type="application/json",
                body='{"tasks": [], "total": 0}'
            )
        await mp.route("**/api/recent*", stub_mobile)
        await mp.route("**/dashboard-stats", stub_mobile)
        # Reset to get a fresh banner
        await mp.goto("https://soundinked.com/transcripts")
        await mp.evaluate("localStorage.clear()")
        await mp.reload()
        await mp.wait_for_load_state("networkidle")
        await asyncio.sleep(1.5)

        try:
            mbanner = mp.get_by_test_id("first-run-banner")
            await mbanner.wait_for(state="visible", timeout=5000)
            mbox = await mbanner.bounding_box()
            # The upload box has a "Transcribe" button — find it
            transcribe_btn = mp.get_by_role("button", name="Transcribe").first
            btn_box = await transcribe_btn.bounding_box() if await transcribe_btn.count() > 0 else None
            if btn_box and mbox:
                # Banner should be ABOVE the button, not overlapping
                if mbox["y"] + mbox["height"] <= btn_box["y"] + 5:  # 5px slack
                    ok(f"mobile: banner above Transcribe button (banner.y={mbox['y']:.0f}, button.y={btn_box['y']:.0f})", "mobile layout")
                else:
                    fail(f"mobile: banner overlaps button (banner.y={mbox['y']:.0f}, button.y={btn_box['y']:.0f})", "mobile layout")
            else:
                ok("mobile: banner visible, no Transcribe button to overlap with", "mobile layout")
        except Exception as e:
            fail(f"mobile check failed: {type(e).__name__}: {e}", "mobile layout")

        await mobile.close()
        await browser.close()

    print("\n" + "=" * 60)
    print("RESULT")
    print("=" * 60)
    for name, status in results:
        print(f"  {status}  {name}")
    passed = sum(1 for _, s in results if s == "PASS")
    total = len(results)
    print(f"\n{passed}/{total} checks passed.")

asyncio.run(main())
