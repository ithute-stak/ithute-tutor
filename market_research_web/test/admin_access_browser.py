"""Exercise the standalone admin page with Playwright and an in-memory API.

Run from market_research_web with python test/admin_access_browser.py.
Requires playwright and its Chromium browser. Set SCREENSHOT_DIR for previews.
"""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

WEB = Path(__file__).resolve().parents[1] / "web"
ORIGIN = "https://ithute.test"
LOGIN = ORIGIN + "/research/admin.html?utm_source=chatgpt.com"
DASHBOARD = ORIGIN + "/research/?view=admin"
API = ORIGIN + "/api/market-research/admin/"


class Stub:
    def __init__(self):
        self.session = None
        self.login_status = 200
        self.must_change = False
        self.posts = []

    def serve(self, route):
        req = route.request
        if req.url.startswith(API):
            action = req.url.removeprefix(API)
            if action == "session":
                assert req.method == "GET"
                return route.fulfill(status=200 if self.session else 401, json=self.session or {})
            assert req.method == "POST"
            self.posts.append((action, req.post_data_json))
            if action == "login":
                return route.fulfill(status=self.login_status, json={"must_change_password": self.must_change})
            if action == "password":
                return route.fulfill(json={"must_change_password": False})
            if action == "logout":
                return route.fulfill(json={"status": "logged_out"})
        if req.url == DASHBOARD:
            return route.fulfill(content_type="text/html", body="Dashboard")
        if req.url.startswith(ORIGIN + "/research/"):
            return route.fulfill(path=WEB / req.url.split("/research/")[1].split("?")[0])
        route.abort()


def check_layout(page, mode, width, height):
    page.set_viewport_size({"width": width, "height": height})
    page.goto(LOGIN)
    expect(page.locator("#" + mode)).to_be_visible()
    page.evaluate("document.fonts.ready")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), (mode, width)
    assert page.evaluate("document.querySelector('.tutor-brand img').naturalWidth > 0")
    assert page.evaluate("Array.from(document.fonts).every(f => f.status === 'loaded')")
    if mode == "login" and height >= 640:
        rect = page.locator("#login button[type=submit]").bounding_box()
        assert rect["y"] + rect["height"] <= height, (width, height, rect)
    if folder := os.environ.get("SCREENSHOT_DIR"):
        page.screenshot(path=Path(folder) / f"{mode}-{width}.jpg", type="jpeg", quality=78, full_page=True)


def run(browser):
    mock = Stub()
    page = browser.new_page()
    page.set_default_timeout(15000)
    page.route("**/*", mock.serve)
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    for size in [(320, 568), (360, 640), (390, 844), (768, 1024), (820, 1180),
                 (1024, 600), (1366, 768), (1440, 900), (1920, 1080)]:
        check_layout(page, "login", *size)
    expect(page.get_by_role("link", name="Return to survey")).to_have_attribute("href", "/research/")
    page.locator("#email").fill("admin@example.test")
    password = page.locator("#password")
    password.fill("sample-password")
    page.get_by_role("button", name="Show password", exact=True).click()
    expect(password).to_have_attribute("type", "text")
    page.get_by_role("button", name="Hide password").click()
    expect(password).to_have_attribute("type", "password")
    for status, hint in [(401, "Check your email"), (429, "Too many attempts")]:
        mock.login_status = status
        password.press("Enter")
        expect(page.get_by_role("status")).to_contain_text(hint)
        expect(page.locator("#login button[type=submit]")).to_be_enabled()
    mock.login_status = 200
    mock.must_change = True
    password.press("Enter")
    expect(page.locator("#change")).to_be_visible()
    assert mock.posts[-1] == ("login", {"email": "admin@example.test", "password": "sample-password"})
    assert password.input_value() == ""
    page.locator("#current").fill("sample-password")
    page.locator("#new").fill("replacement-password")
    page.locator("#confirm").fill("mismatch")
    page.locator("#confirm").press("Enter")
    expect(page.get_by_role("status")).to_contain_text("do not match")
    assert len(mock.posts) == 3
    page.locator("#confirm").fill("replacement-password")
    page.locator("#confirm").press("Enter")
    page.wait_for_url(DASHBOARD)
    assert mock.posts[-1] == ("password", {"current_password": "sample-password",
                                           "new_password": "replacement-password"})
    mock.session = {"must_change_password": True}
    for size in [(320, 568), (390, 844), (820, 1024), (1440, 900)]:
        check_layout(page, "change", *size)
    mock.session = {"must_change_password": False}
    check_layout(page, "active", 1366, 768)
    expect(page.get_by_role("link", name="Open dashboard")).to_have_attribute("href", "/research/?view=admin")
    page.get_by_role("button", name="Sign out").click()
    expect(page.locator("#login")).to_be_visible()
    assert mock.posts[-1] == ("logout", {})
    mock.must_change = False
    page.locator("#email").fill("admin@example.test")
    password.fill("sample-password")
    page.get_by_role("button", name="Sign in", exact=True).click()
    page.wait_for_url(DASHBOARD)
    assert not errors, errors
    print("Admin layouts, reveal, login, errors, password change, session, sign-out and redirects passed.")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        run(playwright.chromium.launch())
