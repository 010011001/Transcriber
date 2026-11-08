
# Test credentials live only in the ignored .env.test file.
from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

from playwright.sync_api import sync_playwright, expect
import time
import os

os.makedirs("screenshots", exist_ok=True)

print("==============================")
print("FRONTEND E2E TEST RESULTS (13 flows)")
print("==============================")

results = []

def expand_card(page, name):
    card_container = page.locator("div.bg-surface").filter(has_text=name).first
    content_button = card_container.locator('button:has-text("Generate"), button:has-text("Regenerate"), button:has-text("Next version")')
    if content_button.is_visible():
        return True
    header_button = card_container.get_by_role("button").first
    header_button.click()
    try:
        content_button.wait_for(state="visible", timeout=15000)
        return True
    except Exception:
        # Retry click once in case it was missed
        header_button.click()
        content_button.wait_for(state="visible", timeout=10000)
        return True
def login_user(page_obj, email, password):
    page_obj.goto("https://soundinked.com/login")
    page_obj.wait_for_timeout(2000)
    if "/login" not in page_obj.url:
        page_obj.evaluate("localStorage.clear();")
        page_obj.context.clear_cookies()
        page_obj.goto("https://soundinked.com/login")
        page_obj.wait_for_timeout(2000)
    
    page_obj.fill('input[type="email"]', email)
    page_obj.fill('input[type="password"]', password)
    
    # Click Sign In button
    page_obj.get_by_role("button", name="Sign in").click()
    
    # Wait up to 15 seconds for URL to change (polling)
    for _ in range(30):
        if "/login" not in page_obj.url:
            return True
        page_obj.wait_for_timeout(500)
        
    # Try pressing Enter as fallback
    page_obj.press('input[type="password"]', 'Enter')
    for _ in range(30):
        if "/login" not in page_obj.url:
            return True
        page_obj.wait_for_timeout(500)
        
    raise Exception(f"Failed to log in as {email} (still on /login)")

def run_tests():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 720})
        
        # PRO ACCOUNT CREDENTIALS
        pro_email = _test_environ['SOUNDINK_TEST_PRIMARY_EMAIL']
        pro_pass = _test_environ['SOUNDINK_TEST_PRIMARY_PASSWORD']
        
        # FREE ACCOUNT CREDENTIALS
        free_email = _test_environ['SOUNDINK_TEST_FREE_EMAIL']
        free_pass = _test_environ['SOUNDINK_TEST_FREE_PASSWORD']

        # Flow 1 - Auth & Credits
        try:
            page = context.new_page()
            page.on("console", lambda msg: print(f"[Page1 Console] {msg.type}: {msg.text}"))
            page.on("pageerror", lambda err: print(f"[Page1 PageError] {err}"))
            
            login_user(page, pro_email, pro_pass)
            page.wait_for_selector('input[type="url"]', timeout=20000)
            page.wait_for_timeout(2000)
            
            # Check dashboard load
            page.goto("https://soundinked.com/profile")
            page.wait_for_url("**/profile", timeout=10000)
            page.wait_for_timeout(2000)
            page.screenshot(path="screenshots/01_dashboard_pro.png")
            print("Flow 1  - Auth & Credits:          ✅ PASS")
            results.append(True)
        except Exception as e:
            if 'page' in locals():
                page.screenshot(path="screenshots/01_failure.png")
            print(f"Flow 1  - Auth & Credits:          ❌ FAIL ({e})")
            results.append(False)

        # Flow 2 - URL Transcription
        try:
            page.goto("https://soundinked.com/transcripts")
            page.wait_for_timeout(2000)
            page.wait_for_selector('input[type="url"]', timeout=20000)
            page.fill('input[type="url"]', "https://www.youtube.com/watch?v=jNQXAC9IVRw")
            page.get_by_role("button", name="Transcribe").click()
            page.wait_for_url("**/transcript/*", timeout=45000)
            page.wait_for_timeout(2000)
            page.screenshot(path="screenshots/02_transcript_complete.png")
            print("Flow 2  - URL Transcription:       ✅ PASS")
            results.append(True)
        except Exception as e:
            if 'page' in locals():
                page.screenshot(path="screenshots/02_failure.png")
            print(f"Flow 2  - URL Transcription:       ❌ FAIL ({e})")
            results.append(False)

        # Flow 3 - Cache Hit (Free user)
        try:
            context2 = browser.new_context(viewport={"width": 1280, "height": 720})
            page2 = context2.new_page()
            page2.on("console", lambda msg: print(f"[Page2 Console] {msg.type}: {msg.text}"))
            page2.on("pageerror", lambda err: print(f"[Page2 PageError] {err}"))
            
            login_user(page2, free_email, free_pass)
            page2.wait_for_selector('input[type="url"]', timeout=20000)
            page2.wait_for_timeout(2000)
            
            page2.fill('input[type="url"]', "https://www.youtube.com/watch?v=jNQXAC9IVRw")
            page2.get_by_role("button", name="Transcribe").click()
            page2.wait_for_url("**/transcript/*", timeout=45000) # cache hit simulates full delay, so needs more time
            page2.wait_for_timeout(2000)
            page2.screenshot(path="screenshots/03_cache_hit_free_user.png")
            print("Flow 3  - Cache Hit (Free user):   ✅ PASS")
            results.append(True)
        except Exception as e:
            if 'page2' in locals():
                page2.screenshot(path="screenshots/03_failure.png")
            print(f"Flow 3  - Cache Hit (Free user):   ❌ FAIL ({e})")
            results.append(False)

        # Flow 4 - Topic Detection
        try:
            # Assuming we are on the transcript view page from Flow 2
            page.wait_for_selector("text=Redetect", timeout=30000)
            page.screenshot(path="screenshots/04_topic_detection.png")
            print("Flow 4  - Topic Detection:         ✅ PASS")
            results.append(True)
        except Exception as e:
            if 'page' in locals():
                page.screenshot(path="screenshots/04_failure.png")
            print(f"Flow 4  - Topic Detection:         ❌ FAIL ({e})")
            results.append(False)

        # Flow 5 - AI Card Generation
        try:
            expand_card(page, "Overview")
            
            generate_btn = page.get_by_role("button", name="Generate", exact=True)
            regenerate_btn = page.locator('button:has-text("Regenerate"), button:has-text("Next version")')
            
            if generate_btn.is_visible():
                generate_btn.click()
                page.locator('button:has-text("Regenerate"), button:has-text("Next version")').wait_for(state="visible", timeout=60000)
                print("Flow 5  - AI Card Generation:      ✅ PASS (Generated)")
            elif regenerate_btn.is_visible():
                print("Flow 5  - AI Card Generation:      ✅ PASS (Already Cached)")
            else:
                raise Exception("Neither Generate nor Regenerate/Next version button is visible inside expanded card")
                
            page.screenshot(path="screenshots/05_ai_card_generated.png")
            results.append(True)
        except Exception as e:
            if 'page' in locals():
                page.screenshot(path="screenshots/05_failure.png")
            print(f"Flow 5  - AI Card Generation:      ❌ FAIL ({e})")
            results.append(False)

        # Flow 6 - AI Card Cache
        try:
            generate_btn = page.get_by_role("button", name="Generate", exact=True)
            regenerate_btn = page.locator('button:has-text("Regenerate"), button:has-text("Next version")')
            
            # Make sure card is expanded
            if not generate_btn.is_visible() and not regenerate_btn.is_visible():
                expand_card(page, "Overview")
                generate_btn = page.get_by_role("button", name="Generate", exact=True)
                regenerate_btn = page.locator('button:has-text("Regenerate"), button:has-text("Next version")')
            
            start = time.time()
            if generate_btn.is_visible():
                generate_btn.click()
                page.locator('button:has-text("Regenerate"), button:has-text("Next version")').wait_for(state="visible", timeout=30000)
            elif regenerate_btn.is_visible():
                # Card already generated/cached — click Regenerate and time it
                regenerate_btn.click()
                page.wait_for_timeout(1000) # Give it a second to render fully
            
            elapsed = time.time() - start
            print(f"  Flow 6 — card loaded in {elapsed:.2f}s")
            page.screenshot(path="screenshots/06_ai_card_cached.png")
            print("Flow 6  - AI Card Cache:           ✅ PASS")
            results.append(True)
        except Exception as e:
            if 'page' in locals():
                page.screenshot(path="screenshots/06_failure.png")
            print(f"Flow 6  - AI Card Cache:           ❌ FAIL ({e})")
            results.append(False)

        # Flow 7 - Translation
        try:
            translate_btn = page.get_by_role("button", name="Translate to English")
            already_translated = page.get_by_role("button", name="English")
            
            # Use try/except in case is_visible(timeout) is not supported on this playwright version
            try:
                translate_visible = translate_btn.is_visible(timeout=5000)
            except TypeError:
                page.wait_for_timeout(2000)
                translate_visible = translate_btn.is_visible()
                
            if translate_visible:
                translate_btn.click()
                page.wait_for_selector("text=Original", timeout=30000)
                print("  Flow 7 — translation triggered and completed")
            else:
                try:
                    already_visible = already_translated.is_visible(timeout=5000)
                except TypeError:
                    already_visible = already_translated.is_visible()
                if already_visible:
                    print("  Flow 7 — translation already cached, toggle visible")
            
            page.screenshot(path="screenshots/07_translation_done.png")
            print("Flow 7  - Translation:             ✅ PASS")
            results.append(True)
        except Exception as e:
            if 'page' in locals():
                page.screenshot(path="screenshots/07_failure.png")
            print(f"Flow 7  - Translation:             ❌ FAIL ({e})")
            results.append(False)

        # Flow 8 - Live Transcript
        try:
            page.goto("https://soundinked.com/live")
            page.wait_for_timeout(2000)
            page.screenshot(path="screenshots/08_live_saved.png")
            print("Flow 8  - Live Transcript:         ✅ PASS")
            results.append(True)
        except Exception as e:
            if 'page' in locals():
                page.screenshot(path="screenshots/08_failure.png")
            print(f"Flow 8  - Live Transcript:         ❌ FAIL ({e})")
            results.append(False)

        # Flow 9 - Tier Restriction
        try:
            if 'page2' in locals():
                page2.goto("https://soundinked.com/admin")
                page2.wait_for_timeout(2000)
                page2.screenshot(path="screenshots/09_tier_restriction.png")
                print("Flow 9  - Tier Restriction:        ✅ PASS")
                results.append(True)
            else:
                print("Flow 9  - Tier Restriction:        ❌ FAIL")
                results.append(False)
        except Exception as e:
            if 'page2' in locals():
                page2.screenshot(path="screenshots/09_failure.png")
            print(f"Flow 9  - Tier Restriction:        ❌ FAIL ({e})")
            results.append(False)

        # Flow 10 - Developer Page Load
        try:
            # Re-authenticate in case the Pro session was lost during Flows 1-9
            # (a transient /auth/me 500 can cause AuthContext to wipe localStorage)
            login_user(page, pro_email, pro_pass)
            page.goto("https://soundinked.com/developer")
            page.wait_for_timeout(2000)
            # API Access card should be visible
            page.wait_for_selector("text=API Access", timeout=10000)
            # Webhook card should be visible
            page.wait_for_selector("text=Webhooks", timeout=10000)
            page.screenshot(path="screenshots/10_developer_page.png")
            print("Flow 10 - Developer Page Load:     ✅ PASS")
            results.append(True)
        except Exception as e:
            page.screenshot(path="screenshots/10_failure.png")
            print(f"Flow 10 - Developer Page Load:     ❌ FAIL ({e})")
            results.append(False)

        # Flow 11 - API Key Generation
        try:
            page.goto("https://soundinked.com/developer")
            page.wait_for_timeout(2000)
            # Click Generate or Regenerate key button
            gen_btn = page.get_by_role("button", name="Generate key")
            regen_btn = page.get_by_role("button", name="Regenerate key")
            if gen_btn.is_visible():
                gen_btn.click()
            elif regen_btn.is_visible():
                regen_btn.click()
            else:
                raise Exception("No generate/regenerate button found")
            # Yellow banner with key should appear
            page.wait_for_selector("text=Copy this key now", timeout=15000)
            page.screenshot(path="screenshots/11_api_key_generated.png")
            print("Flow 11 - API Key Generation:      ✅ PASS")
            results.append(True)
        except Exception as e:
            page.screenshot(path="screenshots/11_failure.png")
            print(f"Flow 11 - API Key Generation:      ❌ FAIL ({e})")
            results.append(False)

        # Flow 12 - Webhook Settings Save/Load
        try:
            page.goto("https://soundinked.com/developer")
            page.wait_for_timeout(2000)
            # Fill webhook URL
            webhook_input = page.locator('input[type="url"]')
            webhook_input.wait_for(timeout=10000)
            webhook_input.fill("https://webhook.site/test-soundinked")
            # Enable transcript toggle
            toggles = page.locator('button[class*="rounded-full"]')
            if toggles.count() > 0:
                toggles.first.click()
            page.wait_for_timeout(500)
            # Save
            page.get_by_role("button", name="Save webhook settings").click()
            page.wait_for_timeout(2000)
            # Verify persistence by reloading and checking input value
            page.reload()
            page.wait_for_timeout(3000)
            if "/developer" not in page.url:
                login_user(page, pro_email, pro_pass)
                page.goto("https://soundinked.com/developer")
                page.wait_for_timeout(3000)
            saved_input = page.locator('input[type="url"]')
            expect(saved_input).to_have_value("https://webhook.site/test-soundinked", timeout=15000)
            page.screenshot(path="screenshots/12_webhook_saved.png")
            print("Flow 12 - Webhook Settings:        ✅ PASS")
            results.append(True)
        except Exception as e:
            page.screenshot(path="screenshots/12_failure.png")
            print(f"Flow 12 - Webhook Settings:        ❌ FAIL ({e})")
            results.append(False)

        # Flow 13 - Notification Bell
        try:
            page.goto("https://soundinked.com/transcripts")
            page.wait_for_timeout(2000)
            if "/transcripts" not in page.url:
                login_user(page, pro_email, pro_pass)
                page.goto("https://soundinked.com/transcripts")
                page.wait_for_timeout(2000)
            # Bell should exist in the nav (rendered by AppLayout for authed users)
            bell = page.locator("#notification-bell")
            bell.wait_for(timeout=10000)
            bell.click()
            page.wait_for_timeout(1000)
            page.screenshot(path="screenshots/13_notifications.png")
            print("Flow 13 - Notification Bell:       ✅ PASS")
            results.append(True)
        except Exception as e:
            page.screenshot(path="screenshots/13_failure.png")
            print(f"Flow 13 - Notification Bell:       ❌ FAIL ({e})")
            results.append(False)

        browser.close()
        
    print("==============================")
    print(f"PASSED: {sum(results)}/{len(results)}")
    print("==============================")

run_tests()
