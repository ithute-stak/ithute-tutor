"""Offline browser checks for the shell before Flutter's first frame."""

import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

WEB = Path(__file__).resolve().parents[1] / "web"
ROOT = "https://ithute.test/research/"


def run(browser):
    page = browser.new_page()
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    failed = False

    def serve(route):
        url = route.request.url
        if not url.startswith(ROOT):
            return route.abort()
        asset = url.removeprefix(ROOT).split("?")[0]
        if not asset:
            html = (WEB / "index.html").read_text().replace("$FLUTTER_BASE_HREF", "/research/")
            return route.fulfill(content_type="text/html", body=html)
        if asset == "flutter_bootstrap.js":
            if failed:
                return route.abort()
            return route.fulfill(content_type="application/javascript", body="// Simulate a slow start")
        route.fulfill(path=WEB / asset)

    page.route("**/*", serve)
    for view, message, width, height in [
        ("admin", "dashboard", 1920, 1080),
        ("admin", "dashboard", 390, 844),
        ("registration", "registration", 320, 568),
        ("", "survey", 800, 360),
    ]:
        page.set_viewport_size({"width": width, "height": height})
        page.goto(ROOT + ("?view=" + view if view else ""))
        page.evaluate("document.fonts.ready")
        expect(page.get_by_role("heading", name="Ithute Tutor")).to_be_visible()
        expect(page.get_by_role("status")).to_contain_text(message)
        assert page.evaluate("document.querySelector('.tutor-brand img').naturalWidth > 0")
        assert page.evaluate("document.querySelector('#startup').scrollWidth <= innerWidth")
        assert page.evaluate("document.querySelector('#startup').scrollHeight <= innerHeight")
        if folder := os.environ.get("SCREENSHOT_DIR"):
            page.screenshot(path=Path(folder) / f"startup-{width}.jpg", type="jpeg", quality=84)
        page.evaluate("window.dispatchEvent(new Event('flutter-first-frame'))")
        expect(page.locator("#startup")).to_have_count(0)

    failed = True
    page.emulate_media(reduced_motion="reduce")
    page.goto(ROOT + "?view=admin")
    expect(page.get_by_role("button", name="Try again")).to_be_visible()
    assert page.evaluate("getComputedStyle(document.querySelector('.track'), '::after').animationName") == "none"
    failed = False
    with page.expect_navigation():
        page.get_by_role("button", name="Try again").click()
    expect(page.get_by_role("status")).to_contain_text("dashboard")
    expect(page.get_by_role("button", name="Try again")).to_be_hidden()
    assert not errors, errors
    print("Route messages, logo, first frame, reduced motion, failed bootstrap and retry passed.")


if __name__ == "__main__":
    with sync_playwright() as playwright:
        run(playwright.chromium.launch())
