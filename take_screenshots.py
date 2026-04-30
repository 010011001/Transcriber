from playwright.sync_api import sync_playwright
import time
import os
import urllib.request
import json

os.makedirs("artifacts", exist_ok=True)

# Helper to wait for vite
def wait_for_vite():
    for _ in range(30):
        try:
            res = urllib.request.urlopen("http://localhost:5174/")
            if res.getcode() == 200:
                print("Vite is up!")
                return
        except:
            pass
        time.sleep(1)
    print("Vite didn't start in time")

wait_for_vite()

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()

    # 1. /pricing - logged out
    print("Capturing /pricing logged out...")
    page.goto("http://localhost:5174/pricing")
    time.sleep(2)
    page.screenshot(path="artifacts/pricing_logged_out.png", full_page=True)
    
    # Register instead of login
    print("Registering...")
    page.goto("http://localhost:5174/register")
    page.fill('input[type="text"]', "Playwright Test")
    page.fill('input[type="email"]', "playwright_test_" + str(int(time.time())) + "@test.com")
    page.fill('input[type="password"]', "Test1234!")
    
    # Confirm password field index might be 1, or use placeholder
    page.locator('input[placeholder="••••••••"]').nth(1).fill("Test1234!")
    page.fill('input[type="date"]', "1990-01-01")
    page.select_option('select', "other")
    
    page.click('button[type="submit"]')
    
    try:
        page.wait_for_url("http://localhost:5174/transcripts", timeout=5000)
    except:
        print("Timeout waiting for /transcripts after register.")
    
    time.sleep(2)
    
    # 2. /transcripts - logged in
    print("Capturing /transcripts logged in...")
    page.screenshot(path="artifacts/transcripts_logged_in.png", full_page=True)
    
    # 3. Sidebar credit widget
    print("Capturing Sidebar...")
    # we just need the sidebar area, but a full page screenshot is fine
    page.screenshot(path="artifacts/sidebar_widget.png", full_page=True)
    
    # 4. /pricing - logged in
    print("Capturing /pricing logged in...")
    page.goto("http://localhost:5174/pricing")
    time.sleep(2)
    page.screenshot(path="artifacts/pricing_logged_in.png", full_page=True)
    
    # 5. /profile - confirm change plan
    print("Capturing /profile...")
    page.goto("http://localhost:5174/profile")
    time.sleep(2)
    page.screenshot(path="artifacts/profile_change_plan.png", full_page=True)

    browser.close()
    print("Done")
