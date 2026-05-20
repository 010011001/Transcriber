from playwright.sync_api import sync_playwright
import json

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1280, "height": 720})
    page = context.new_page()
    
    # Login first
    accounts = json.load(open('tests/accounts.json'))
    pro = accounts[3]
    page.goto("https://soundinked.com/login")
    page.fill('input[type="email"]', pro['email'])
    page.fill('input[type="password"]', "REDACTED_PRIVATE_CREDENTIAL")
    page.click('button[type="submit"]')
    page.wait_for_url("**/transcripts", timeout=15000)
    
    # Go to developer page
    page.goto("https://soundinked.com/developer")
    page.wait_for_timeout(3000)
    page.screenshot(path="screenshots/dev_page.png")
    
    # Print all visible text
    print("PAGE TEXT:", page.inner_text("body")[:2000])
    
    # Check for buttons
    buttons = page.locator("button").all()
    print(f"\nBUTTONS ({len(buttons)}):")
    for b in buttons[:20]:
        print(" -", b.inner_text()[:50])
    
    browser.close()
