
# Test credentials live only in the ignored .env.test file.
from os import environ as _test_environ
from pathlib import Path as _TestPath
from dotenv import load_dotenv as _load_test_env
_load_test_env(_TestPath(__file__).resolve().parents[1] / ".env.test")

from playwright.sync_api import sync_playwright
import time
import os

os.makedirs("screenshots_debug", exist_ok=True)

def run_tests():
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 720})
        page = context.new_page()
        
        # Listen to console and page errors
        page.on("console", lambda msg: print(f"[CONSOLE] {msg.type}: {msg.text}"))
        page.on("pageerror", lambda err: print(f"[PAGE ERROR] {err}"))
        
        # Listen to network requests
        def log_request(request):
            print(f"[NET REQ] {request.method} {request.url}")
        
        def log_response(response):
            print(f"[NET RES] {response.status} {response.url}")
            if response.status >= 400:
                try:
                    print(f"  -> Error Body: {response.text()}")
                except Exception:
                    pass
                    
        page.on("request", log_request)
        page.on("response", log_response)
        
        pro_email = _test_environ['SOUNDINK_TEST_PRIMARY_EMAIL']
        pro_pass = _test_environ['SOUNDINK_TEST_PRIMARY_PASSWORD']
        
        try:
            print("Logging in...")
            page.goto("https://soundinked.com/login")
            page.fill('input[type="email"]', pro_email)
            page.fill('input[type="password"]', pro_pass)
            page.click('button[type="submit"]')
            
            print("Waiting for input[type='url']...")
            page.wait_for_selector('input[type="url"]', timeout=20000)
            print("Current URL:", page.url)
            
            print("Submitting transcription...")
            page.fill('input[type="url"]', "https://www.youtube.com/watch?v=jNQXAC9IVRw")
            page.get_by_role("button", name="Transcribe").click()
            
            print("Polling screenshots...")
            for i in range(1, 11):
                page.wait_for_timeout(3000)
                print(f"Timestamp: {i*3}s, Current URL: {page.url}")
                page.screenshot(path=f"screenshots_debug/flow2_t_{i*3}s.png")
                
        except Exception as e:
            print(f"Exception: {e}")
        finally:
            browser.close()

if __name__ == "__main__":
    run_tests()
