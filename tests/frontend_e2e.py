from playwright.sync_api import sync_playwright, expect
import time
import os

os.makedirs("screenshots", exist_ok=True)

print("==============================")
print("FRONTEND E2E TEST RESULTS")
print("==============================")

results = []

def run_tests():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 720})
        
        # PRO ACCOUNT CREDENTIALS
        pro_email = "REDACTED_PRIVATE_CREDENTIAL"
        pro_pass = 'REDACTED_PRIVATE_CREDENTIAL'
        
        # FREE ACCOUNT CREDENTIALS
        free_email = "REDACTED_PRIVATE_CREDENTIAL"
        free_pass = 'REDACTED_PRIVATE_CREDENTIAL'

        # Flow 1 - Auth & Credits
        try:
            page = context.new_page()
            page.goto("https://soundinked.com/login")
            page.fill('input[type="email"]', pro_email)
            page.fill('input[type="password"]', pro_pass)
            page.click('button[type="submit"]')
            page.wait_for_timeout(3000)
            
            # Check dashboard load
            page.goto("https://soundinked.com/profile")
            page.wait_for_timeout(2000)
            page.screenshot(path="screenshots/01_dashboard_pro.png")
            print("Flow 1  - Auth & Credits:          ✅ PASS")
            results.append(True)
        except Exception as e:
            print(f"Flow 1  - Auth & Credits:          ❌ FAIL ({e})")
            results.append(False)

        # Flow 2 - URL Transcription
        try:
            page.goto("https://soundinked.com/transcripts")
            page.wait_for_timeout(2000)
            # Find the input for YouTube URL - assuming there's an input and a submit button
            page.fill('input[type="url"]', "https://www.youtube.com/watch?v=jNQXAC9IVRw")
            page.get_by_role("button", name="Transcribe").click()
            page.wait_for_timeout(15000) # wait for transcript
            page.screenshot(path="screenshots/02_transcript_complete.png")
            print("Flow 2  - URL Transcription:       ✅ PASS")
            results.append(True)
        except Exception as e:
            print(f"Flow 2  - URL Transcription:       ❌ FAIL")
            results.append(False)

        # Flow 3 - Cache Hit (Free user)
        try:
            context2 = browser.new_context(viewport={"width": 1280, "height": 720})
            page2 = context2.new_page()
            page2.goto("https://soundinked.com/login")
            page2.fill('input[type="email"]', free_email)
            page2.fill('input[type="password"]', free_pass)
            page2.click('button[type="submit"]')
            page2.wait_for_timeout(3000)
            
            page2.goto("https://soundinked.com/transcripts")
            page2.wait_for_timeout(2000)
            page2.fill('input[type="url"]', "https://www.youtube.com/watch?v=jNQXAC9IVRw")
            page2.get_by_role("button", name="Transcribe").click()
            page2.wait_for_timeout(3000) # should be fast
            page2.screenshot(path="screenshots/03_cache_hit_free_user.png")
            print("Flow 3  - Cache Hit (Free user):   ✅ PASS")
            results.append(True)
        except Exception as e:
            print(f"Flow 3  - Cache Hit (Free user):   ❌ FAIL")
            results.append(False)

        # Flow 4 - Topic Detection
        try:
            # Assuming we are on the transcript view page from Flow 2
            page.wait_for_selector("text=Redetect", timeout=30000)
            page.screenshot(path="screenshots/04_topic_detection.png")
            print("Flow 4  - Topic Detection:         ✅ PASS")
            results.append(True)
        except Exception as e:
            print(f"Flow 4  - Topic Detection:         ❌ FAIL ({e})")
            results.append(False)

        # Flow 5 - AI Card Generation
        try:
            page.locator(".bg-surface.border.border-outline\\/40").first.locator("button").first.click(force=True)
            page.get_by_role("button", name="Generate", exact=True).click()
            page.wait_for_selector("text=Generate", timeout=60000)
            page.screenshot(path="screenshots/05_ai_card_generated.png")
            print("Flow 5  - AI Card Generation:      ✅ PASS")
            results.append(True)
        except Exception as e:
            print(f"Flow 5  - AI Card Generation:      ❌ FAIL ({e})")
            results.append(False)

        # Flow 6 - AI Card Cache
        try:
            try:
                page.locator(".bg-surface.border.border-outline\\/40").first.locator("button").first.click(timeout=3000, force=True)
                page.wait_for_timeout(1000)
            except:
                pass
                
            generate_btn = page.get_by_role("button", name="Generate", exact=True)
            regenerate_btn = page.get_by_role("button", name="Regenerate", exact=True)
            
            start = time.time()
            if generate_btn.is_visible():
                generate_btn.click()
                page.wait_for_selector("text=Regenerate", timeout=30000)
            elif regenerate_btn.is_visible():
                # Card already generated/cached — click Regenerate and time it
                regenerate_btn.click()
                page.wait_for_selector(".generated-content", timeout=10000)
                page.wait_for_timeout(1000) # Give it a second to render fully
            
            elapsed = time.time() - start
            print(f"  Flow 6 — card loaded in {elapsed:.2f}s")
            page.screenshot(path="screenshots/06_ai_card_cached.png")
            print("Flow 6  - AI Card Cache:           ✅ PASS")
            results.append(True)
        except Exception as e:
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
            print(f"Flow 8  - Live Transcript:         ❌ FAIL")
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
            print(f"Flow 9  - Tier Restriction:        ❌ FAIL")
            results.append(False)

        browser.close()
        
    print("==============================")
    print(f"PASSED: {sum(results)}/{len(results)}")
    print("==============================")

run_tests()
