"""Optional real-browser acceptance tests against an isolated HTTP server.

Install .[browser-test] and Chromium, then run this file explicitly.
Set KEEPSTACK_TEST_CHROME to a Chrome executable to use an existing installation.
"""
import csv
import io
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

playwright = pytest.importorskip("playwright.sync_api")


@pytest.fixture
def browser_page(tmp_path_factory):
    root = Path(__file__).resolve().parents[1]
    data = tmp_path_factory.mktemp("browser-catalog")
    env = {**os.environ, "KEEPSTACK_DATA_DIR": str(data), "KEEPSTACK_AI_ENABLED": "false",
           "KEEPSTACK_OCR_ENABLED": "false"}
    subprocess.run([sys.executable, "-m", "tests.catalog_data"], cwd=root, env=env, check=True,
                   capture_output=True)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    with (data / "server.log").open("w") as log:
        server = subprocess.Popen([sys.executable, "-m", "uvicorn", "keepstack.app:app",
                                   "--host", "127.0.0.1", "--port", str(port)],
                                  cwd=root, env=env, stdout=log, stderr=log)
        try:
            for _ in range(100):
                try:
                    urllib.request.urlopen(url + "/api/version", timeout=1).close()
                    break
                except OSError:
                    if server.poll() is not None:
                        pytest.fail((data / "server.log").read_text())
                    time.sleep(.1)
            else:
                pytest.fail("Test HTTP server did not start")
            with playwright.sync_playwright() as pw:
                opts = {"headless": True}
                if os.environ.get("KEEPSTACK_TEST_CHROME"):
                    opts["executable_path"] = os.environ["KEEPSTACK_TEST_CHROME"]
                browser = pw.chromium.launch(**opts)
                page = browser.new_page(viewport={"width": 1440, "height": 1100})
                page.set_default_timeout(10000)
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(url)
                page.get_by_role("button", name="Sign in", exact=True).click()
                playwright.expect(page.locator("#app")).to_be_visible()
                playwright.expect(page.locator("#page-info")).to_have_text("1–24 of 42 matches")
                yield page, data
                assert errors == []
                browser.close()
        finally:
            server.terminate()
            server.wait(timeout=10)


def combined(page):
    page.locator("#search").fill("harbor")
    page.locator("#filter-collection").select_option(label="Harbor campaign")
    page.locator("#filter-media").select_option("image")
    page.locator("#include-tags").fill("approved\ncampaign")
    page.locator("#exclude-tags").fill("internal")
    playwright.expect(page.locator("#page-info")).to_have_text("1–24 of 37 matches")


def test_browser_filters_paging_csv_edits_and_mobile(browser_page):
    page, data = browser_page
    combined(page)
    page.locator("#sort").select_option("oldest")
    playwright.expect(page.locator("#grid .title").first).to_contain_text("素材 0")
    page.get_by_role("button", name="Next", exact=True).click()
    playwright.expect(page.locator("#page-info")).to_have_text("25–37 of 37 matches")
    with page.expect_download() as downloaded:
        page.locator("#btn-export").click()
    rows = list(csv.DictReader(io.StringIO(Path(downloaded.value.path()).read_text(encoding="utf-8-sig"))))
    assert len(rows) == 37 and rows[0]["title"].endswith("素材 0")
    # Sorting and changing filters must reset the second page.
    page.locator("#sort").select_option("newest")
    playwright.expect(page.locator("#page-info")).to_have_text("1–24 of 37 matches")
    page.locator("#grid .card").first.click()
    page.locator("#e-title").fill("Beacon 新标题")
    page.locator("#e-description").fill('灯塔, "更新"\nsecond line')
    page.locator("#d-save").click()
    playwright.expect(page.locator("#page-info")).to_have_text("1–24 of 36 matches")
    page.locator("#drawer-close").click()
    page.locator("#search").fill("beacon")
    playwright.expect(page.locator("#page-info")).to_have_text("1–1 of 1 matches")
    page.locator("#grid .card").first.click()
    page.locator("#tag-add").fill("internal")
    page.locator("#tag-add").press("Enter")
    playwright.expect(page.locator("#page-info")).to_have_text("0 matches")
    page.locator("#tag-row .rm[data-tag='internal']").click()
    playwright.expect(page.locator("#page-info")).to_have_text("1–1 of 1 matches")
    page.locator("#drawer-close").click()
    page.set_viewport_size({"width": 390, "height": 844})
    playwright.expect(page.locator("#filter-media")).to_be_visible()
    playwright.expect(page.locator("#include-tags")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    if os.environ.get("KEEPSTACK_CAPTURE_SCREENSHOTS"):
        output = Path(__file__).resolve().parents[1] / "docs" / "screenshots"
        output.mkdir(exist_ok=True)
        page.screenshot(path=str(output / "search-mobile.png"), full_page=True)
        page.set_viewport_size({"width": 1440, "height": 1100})
        page.locator("#search").fill("harbor")
        playwright.expect(page.locator("#page-info")).to_have_text("1–24 of 36 matches")
        page.screenshot(path=str(output / "search-desktop.png"), full_page=True)


def test_latest_request_wins_and_failure_recovery(browser_page):
    page, _ = browser_page
    page.set_viewport_size({"width": 1440, "height": 1100})
    page.locator("#clear-filters").click()
    playwright.expect(page.locator("#page-info")).to_have_text("1–24 of 42 matches")
    # Deliberately ignore AbortSignal for an old fetch, then deliver it during
    # the next input's debounce gap. Only the request-generation guard can
    # prevent this obsolete result from rendering.
    page.evaluate("""() => {
      window.originalFetch = window.fetch;
      window.fetch = (url, opts) => String(url).includes('q=stale')
        ? new Promise(resolve => { window.releaseStale = () => resolve(new Response(
          JSON.stringify({total:999,items:[],facets:{}}), {headers:{'content-type':'application/json'}})); })
        : window.originalFetch(url, opts);
      state.q = 'stale'; void loadLibrary();
    }""")
    page.locator("#search").fill("mountain")
    page.evaluate("window.releaseStale()")
    playwright.expect(page.locator("#page-info")).not_to_contain_text("999")
    playwright.expect(page.locator("#page-info")).to_have_text("1–1 of 1 matches")
    page.evaluate("window.fetch = window.originalFetch")
    page.route("**/api/assets?**", lambda route: route.abort())
    page.locator("#search").fill("harbor")
    playwright.expect(page.locator("#search-status")).to_contain_text("Could not load")
    playwright.expect(page.locator("#grid .card")).to_have_count(0)
    page.unroute("**/api/assets?**")
    page.locator("#retry-search").click()
    playwright.expect(page.locator("#page-info")).to_have_text("1–24 of 41 matches")
    page.route("**/api/assets/export.csv?**", lambda route: route.fulfill(status=500, body="failure"))
    page.locator("#btn-export").click()
    playwright.expect(page.locator("#toast")).to_have_text("CSV download failed. Please retry.")
    page.unroute("**/api/assets/export.csv?**")
    page.locator("#search").fill('"() : * ,?!')
    playwright.expect(page.locator("#page-info")).to_have_text("0 matches")
    with page.expect_download() as downloaded:
        page.locator("#btn-export").click()
    assert list(csv.DictReader(io.StringIO(Path(downloaded.value.path()).read_text(encoding="utf-8-sig")))) == []
