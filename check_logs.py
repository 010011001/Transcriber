from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    
    def on_console(msg):
        if "[LangDetect]" in msg.text:
            print(f"BROWSER CONSOLE: {msg.text}")
            
    page.on("console", on_console)
    
    try:
        page.goto("http://localhost:5173/login")
        page.fill('input[type="email"]', 'test@example.com')
        page.fill('input[type="password"]', 'password123') # assuming
        page.click('button[type="submit"]')
        page.wait_for_timeout(2000)
        
        page.goto("http://localhost:5173/transcripts")
        page.wait_for_timeout(2000)
        
        # Click first transcript
        page.click("a[href^='/transcripts/']")
        page.wait_for_timeout(5000)
    except Exception as e:
        print("Error running playwright:", e)
        
    browser.close()
