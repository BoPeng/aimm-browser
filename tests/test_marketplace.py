"""BrowserMarketplace: pages, sessions and navigation, and the shared browser as a resource."""

from __future__ import annotations

import atexit
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any, ClassVar, Dict, List
from unittest.mock import MagicMock

import pytest
from aimm_core.marketplaces.base import Marketplace, MarketplaceConfig
from aimm_core.plugins import ResourcePool
from aimm_core.utils import MonitorConfig

from aimm_browser import BrowserMarketplace, SharedBrowser, browser_view, marketplace
from aimm_browser import shared_browser as shared
from tests.conftest import DemoBrowserMarketplace, FakeChromium

# what BrowserMarketplace adds to aimm's Marketplace
BROWSER_ATTRIBUTES = (
    "needs_browser",
    "listing_needs_browser",
    "browser",
    "page",
    "navigation_timeout_ms",
    "navigation_retries",
    "navigation_wait",
    "passive",
    "resource_pool",
    "set_browser",
    "create_page",
    "shared_context",
    "_shared_page",
    "has_login_cookie",
    "saved_session",
    "discard_session",
    "goto_url",
)


def test_the_browser_is_added_to_a_marketplace_without_one() -> None:
    plain, browsing = Marketplace("plain"), DemoBrowserMarketplace("demo")
    for name in BROWSER_ATTRIBUTES:
        assert not hasattr(plain, name), name
        assert hasattr(browsing, name), name
    assert issubclass(BrowserMarketplace, Marketplace)


def test_the_constructor_keeps_its_arguments() -> None:
    browser, logger = MagicMock(), MagicMock()
    m = DemoBrowserMarketplace("home", logger, browser)
    assert (m.name, m.browser, m.logger) == ("home", browser, logger)
    assert m.page is None and m.resource_pool is None and not m.passive
    assert (m.navigation_timeout_ms, m.navigation_retries, m.navigation_wait) == (0, 10, None)


def test_the_hooks() -> None:
    assert DemoBrowserMarketplace.needs_browser
    assert DemoBrowserMarketplace.listing_needs_browser("https://demo.example/item/1")
    assert DemoBrowserMarketplace.resources() == (SharedBrowser,)
    assert DemoBrowserMarketplace.web_pages() == (browser_view,)
    m = DemoBrowserMarketplace("demo")
    assert m.saved_session() is None and not m.has_login_cookie(MagicMock())
    m.discard_session()


# ------------------------------------------------------------------------- the resource


def test_a_marketplace_gets_its_page_from_the_shared_browser_of_the_pool(
    browser_endpoint_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chromium = FakeChromium("4323")
    playwright = MagicMock(chromium=chromium)
    monkeypatch.setattr(SharedBrowser, "_start_playwright", lambda self: playwright)
    pool = ResourcePool()
    m = DemoBrowserMarketplace("demo")
    m.configure(
        MarketplaceConfig(
            name="demo",
            monitor_config=MonitorConfig(name="monitor", proxy_server=["http://proxy.example"]),
        )
    )
    pool.provide(m)
    # declared, and launched at start with nobody's proxy
    assert SharedBrowser.name in pool
    resource = pool.get(SharedBrowser)  # the one started, not another
    assert isinstance(resource, SharedBrowser)
    resource.run(lambda: None)  # wait for the launch on the browser's thread
    assert resource.running and m.resource_pool is pool and chromium.launched["proxy"] is None
    try:
        page = m.create_page()
        # the first marketplace's proxy has it launched again with that proxy
        assert m.browser is chromium.context and m.shared_context
        assert page is chromium.context.new_page.return_value
        assert chromium.launched["proxy"] == {"server": "http://proxy.example"}
        assert (
            playwright.chromium.launched is chromium.launched
            and chromium.context.close.call_count == 1
        )
        assert shared.shared_endpoint() == "http://127.0.0.1:4323"
        # another marketplace of the run shares it, and does not launch it again
        other = DemoBrowserMarketplace("other")
        pool.provide(other)
        other.create_page()
        assert other.browser is chromium.context and chromium.context.close.call_count == 1
        pool.stop_all()
        assert chromium.context.close.call_count == 2
        assert playwright.stop.call_count == 2
        assert not resource.running and not browser_endpoint_file.exists()
    finally:
        atexit.unregister(shared._unpublish)


def test_a_chromium_that_fails_to_launch_stops_playwright(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shared, "PORT_WAIT_SECONDS", 0.2)
    playwright = MagicMock(chromium=FakeChromium(None))
    monkeypatch.setattr(SharedBrowser, "_start_playwright", lambda self: playwright)
    resource = SharedBrowser()
    with pytest.raises(RuntimeError, match="did not report its DevTools port"):
        resource.context()
    playwright.stop.assert_called_once()
    assert not resource.running
    resource.stop()  # never launched: nothing to do


def test_the_browser_starts_by_itself_and_others_use_it(
    browser_endpoint_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chromium = FakeChromium("4324")
    playwright = MagicMock(chromium=chromium)
    monkeypatch.setattr(SharedBrowser, "_start_playwright", lambda self: playwright)
    pool = ResourcePool()
    resource = pool.get(SharedBrowser)  # what the engine does for an installed resource
    try:
        resource.run(lambda: None)
        assert resource.running and shared.shared_endpoint() == "http://127.0.0.1:4324"
        assert resource.context() is chromium.context  # used as it is: no second launch
        assert resource.context({"server": "http://later"}) is chromium.context
        playwright.stop.assert_not_called()
    finally:
        pool.stop_all()
        atexit.unregister(shared._unpublish)
    assert not resource.running


def test_a_proxy_is_chosen_once(monkeypatch: pytest.MonkeyPatch) -> None:
    chromium = FakeChromium("4325")
    monkeypatch.setattr(
        SharedBrowser, "_start_playwright", lambda self: MagicMock(chromium=chromium)
    )
    resource = SharedBrowser()
    try:
        resource.context({"server": "http://first"})  # launched here, with its proxy
        resource.context({"server": "http://second"})  # the first choice stands
        assert chromium.launched["proxy"] == {"server": "http://first"}
        assert chromium.context.close.call_count == 0
    finally:
        resource.stop()
        atexit.unregister(shared._unpublish)


def test_a_marketplace_without_a_proxy_keeps_the_browser_launched_at_start(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    chromium = FakeChromium("4326")
    monkeypatch.setattr(
        SharedBrowser, "_start_playwright", lambda self: MagicMock(chromium=chromium)
    )
    resource = SharedBrowser()
    try:
        resource.start()
        resource.run(lambda: None)
        resource.context(None)
        assert chromium.launched["proxy"] is None and chromium.context.close.call_count == 0
    finally:
        resource.stop()
        atexit.unregister(shared._unpublish)


def test_a_browser_that_cannot_start_is_reported_and_tried_again(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    chromium = FakeChromium("4327")
    attempts: List[int] = []

    def start_playwright(self: SharedBrowser) -> Any:
        attempts.append(1)
        if len(attempts) == 1:
            raise RuntimeError("no display")
        return MagicMock(chromium=chromium)

    monkeypatch.setattr(SharedBrowser, "_start_playwright", start_playwright)
    resource = SharedBrowser()
    try:
        with caplog.at_level("WARNING", logger="aimm"):
            resource.start()  # does not raise: aimm goes on without the browser
            resource.run(lambda: None)
        assert not resource.running and "no display" in caplog.text
        assert resource.context() is chromium.context  # the first page asks again
    finally:
        resource.stop()
        atexit.unregister(shared._unpublish)


def test_the_package_registers_its_resource_for_the_engine() -> None:
    entries = {e.name: e.value for e in entry_points(group="aimm_core.resources")}
    assert entries.get("browser") == "aimm_browser:SharedBrowser"


def test_without_a_browser_or_a_pool_there_is_no_page() -> None:
    with pytest.raises(RuntimeError, match="has no browser"):
        DemoBrowserMarketplace("demo").create_page()


# ------------------------------------------------------------------------- pages


class _SessionMarketplace(DemoBrowserMarketplace):
    """A marketplace with a saved login session."""

    session: ClassVar[Dict[str, Any]] = {
        "cookies": [{"name": "login", "value": "1"}],
        "origins": [],
    }
    discarded = False

    def saved_session(self) -> Any:
        return self.session

    def discard_session(self) -> None:
        self.discarded = True


def _configured(m: DemoBrowserMarketplace, **monitor: Any) -> DemoBrowserMarketplace:
    m.configure(
        MarketplaceConfig(
            name="demo",
            monitor_config=MonitorConfig(name="monitor", **monitor) if monitor else None,
        )
    )
    return m


def test_a_page_of_its_own_browser_context_uses_the_saved_session() -> None:
    browser = MagicMock()
    m = _configured(
        _SessionMarketplace("demo", browser=browser), proxy_server=["http://proxy.example"]
    )
    page = m.create_page()
    assert page is browser.new_context.return_value.new_page.return_value
    browser.new_context.assert_called_once_with(
        proxy={"server": "http://proxy.example"}, storage_state=_SessionMarketplace.session
    )
    assert not m.shared_context
    assert m.create_page() is page  # one page


def test_a_session_the_browser_refuses_is_discarded() -> None:
    browser = MagicMock()
    browser.new_context.side_effect = [ValueError("bad state"), MagicMock()]
    m = _configured(_SessionMarketplace("demo", browser=browser))
    m.logger = MagicMock()
    m.create_page()
    assert isinstance(m, _SessionMarketplace) and m.discarded
    assert "cannot be used" in str(m.logger.warning.call_args)


def test_another_proxy_is_taken_when_asked() -> None:
    browser = MagicMock()
    browser.new_context.return_value.new_page.return_value.is_closed.return_value = False
    m = _configured(
        DemoBrowserMarketplace("demo", browser=browser),
        proxy_server=["http://a.example", "http://b.example"],
    )
    first: Any = m.create_page()
    m.create_page(swap_proxy=True)
    first.close.assert_called_once()
    assert browser.new_context.call_count == 2


def test_a_page_of_the_shared_browser_uses_its_blank_page() -> None:
    context = MagicMock(spec=["pages", "add_cookies", "new_page"])
    blank = MagicMock(url="about:blank")
    context.pages = [MagicMock(url="https://demo.example"), blank]
    m = _configured(_SessionMarketplace("demo", browser=context))
    assert m.shared_context
    assert m.create_page() is blank
    # not logged in (has_login_cookie): the saved session's cookies are added
    context.add_cookies.assert_called_once_with(_SessionMarketplace.session["cookies"])
    m.stop()
    assert m.browser is None and m.page is None


def test_a_new_browser_drops_the_page() -> None:
    m = DemoBrowserMarketplace("demo", browser=MagicMock())
    m.page = MagicMock()
    m.set_browser(None)  # nothing to change
    assert m.page is not None
    m.set_browser(MagicMock())
    assert m.page is None


def test_page_loads_take_turns_and_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(marketplace.time, "sleep", lambda s: None)
    m = DemoBrowserMarketplace("demo")
    m.page = MagicMock()
    m.page.is_closed.return_value = False
    m.page.goto.side_effect = [RuntimeError("net::ERR"), None]
    m.goto_url("https://demo.example/item/1")
    assert m.page.goto.call_count == 2
    m.navigation_retries = 0
    m.page.goto.side_effect = RuntimeError("net::ERR")
    with pytest.raises(RuntimeError, match="Failed to navigate"):
        m.goto_url("https://demo.example/item/1")


def test_a_busy_browser_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    m = DemoBrowserMarketplace("demo")
    m.page = MagicMock()
    m.navigation_wait = 0.1
    with shared._navigation_lock:  # another thread is loading a page
        with pytest.raises(shared.BrowserBusyError):
            m.goto_url("https://demo.example/item/1")
    m.page.goto.assert_not_called()


def test_the_shared_browser_is_used_from_its_own_thread_only() -> None:
    import threading
    from concurrent.futures import ThreadPoolExecutor

    pool = ResourcePool()
    m = DemoBrowserMarketplace("demo")
    pool.provide(m)
    with ThreadPoolExecutor(max_workers=4) as workers:
        threads = set(workers.map(lambda _: m.in_browser(threading.get_ident), range(8)))
    # every call, from any worker, ran on the one browser thread
    assert len(threads) == 1 and threading.get_ident() not in threads
    assert not m.is_stopping()
    shared = m.shared_browser()
    pool.stop_all()
    # stopping the run ends a marketplace's waits
    assert shared is not None and shared.stopping.is_set()
    # a browser given to the marketplace is used where it is called
    own = DemoBrowserMarketplace("own", browser=MagicMock())
    assert own.in_browser(threading.get_ident) == threading.get_ident()


def test_a_navigation_that_found_the_browser_closed_continues_in_the_new_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(marketplace.time, "sleep", lambda s: None)
    m = DemoBrowserMarketplace("demo")
    dead, fresh = MagicMock(), MagicMock()
    dead.is_closed.return_value = True
    dead.goto.side_effect = RuntimeError("Target page, context or browser has been closed")
    fresh.is_closed.return_value = False
    m.page = dead
    monkeypatch.setattr(m, "create_page", lambda: setattr(m, "page", fresh) or fresh)
    m.goto_url("https://demo.example/item/1")
    fresh.goto.assert_called_once()
