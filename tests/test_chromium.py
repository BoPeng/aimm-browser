"""With a real Chromium: skipped where Playwright's Chromium is not installed.

One Playwright at a time: its sync API cannot be started twice in a thread.
"""

from __future__ import annotations

import atexit
from pathlib import Path
from typing import Any, Iterator

import pytest

from aimm_browser import SharedBrowser, WebPage
from aimm_browser import shared_browser as shared


@pytest.fixture
def chromium_page() -> Iterator[Any]:
    """A page of a headless Chromium, or a skip if none can be launched."""
    from playwright.sync_api import sync_playwright

    playwright = sync_playwright().start()
    try:
        browser = playwright.chromium.launch(headless=True)
    except Exception as e:
        playwright.stop()
        pytest.skip(f"Chromium cannot be launched: {e}")
    try:
        yield browser.new_page()
    finally:
        browser.close()
        playwright.stop()


HTML = """
<div id="card">
  <div><h2>Price</h2><span>$100</span></div>
  <div><p id="seller">Sold by</p><span>Jane</span></div>
</div>
"""


def test_the_page_helpers_find_parents_and_children(chromium_page: Any) -> None:
    chromium_page.set_content(HTML)
    page = WebPage(chromium_page)
    heading = chromium_page.locator("h2")
    # the parent whose first child is the heading: its second child
    assert page._parent_with_cond(heading, lambda c: len(c) == 2, 1) == "$100"
    card = chromium_page.locator("#card")
    assert page._children_with_cond(card, lambda c: len(c) == 2, 0).strip().startswith("Price")
    assert page._parent_with_cond(None, lambda c: True, 0) == ""
    with pytest.raises(ValueError, match="Could not find parent"):
        page._parent_with_cond(heading, lambda c: False, 0)


class _Headless(SharedBrowser):
    headless = True


def test_the_shared_chromium_answers_over_cdp(browser_endpoint_file: Path) -> None:
    resource = _Headless()
    resource.start()
    try:
        try:
            context = resource.context()
        except Exception as e:
            pytest.skip(f"Chromium cannot be launched: {e}")
        assert resource.context() is context  # launched once
        endpoint = shared.shared_endpoint()
        assert endpoint is not None and shared._answers(endpoint)
        page = context.new_page()
        page.set_content("<p>hello</p>")
        assert page.text_content("p") == "hello"
    finally:
        resource.stop()
        atexit.unregister(shared._unpublish)
    assert not resource.running and not browser_endpoint_file.exists()
