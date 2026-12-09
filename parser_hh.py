from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page()
    page.goto("https://hh.ru/search/vacancy?text=Python&area=1", wait_until="domcontentloaded")
    page.wait_for_timeout(3000)

    html = page.content()
    with open("debug.html", "w", encoding="utf-8") as f:
        f.write(html)

    print("Размер HTML:", len(html))
    print("Заголовок страницы:", page.title())

    browser.close()