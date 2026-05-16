from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    page.set_content("""
        <button style="display:none">Generate</button>
        <button>Generate</button>
    """)
    try:
        page.get_by_role("button", name="Generate", exact=True).click(timeout=1000)
        print("Success!")
    except Exception as e:
        print(f"Failed: {e}")
    browser.close()
