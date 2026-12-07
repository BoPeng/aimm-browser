"""The shared Chromium as a plugin resource, started by aimm when a marketplace needs it.

``BrowserMarketplace`` declares ``SharedBrowser`` as a resource (``Provider.resources``), so
the pool of the run (``ai_marketplace_monitor.plugins.ResourcePool``) makes one for all the
marketplaces of the run, and stops it at shutdown. Starting it costs nothing: Chromium is
launched when the first page is needed (``context``), with that marketplace's proxy.

Playwright's sync API objects belong to the thread that made them, but the engine calls a
marketplace in whichever worker thread is free. So the browser lives on a thread of its own:
``run`` calls a function there (``BrowserMarketplace.in_browser``), and Chromium is launched
and closed there too. Others (the configure chat) connect to it over CDP
(``shared_browser.shared_endpoint``).
"""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any, Callable, ClassVar, TypeVar

from .shared_browser import forget_shared_chromium, launch_shared_chromium

if TYPE_CHECKING:
    from playwright.sync_api import BrowserContext, Playwright, ProxySettings

T = TypeVar("T")


class SharedBrowser:
    """aimm's one Chromium, shared by the marketplaces of a run and the configure chat."""

    name: ClassVar[str] = "aimm-browser.chromium"
    # the window is shown: the user may need to complete a login check in it
    headless: ClassVar[bool] = False

    def __init__(self: "SharedBrowser") -> None:
        self._playwright: Playwright | None = None
        self._context: BrowserContext | None = None
        self._lock = threading.Lock()
        # the browser's own thread, and its id
        self._thread: int | None = None
        self._executor = ThreadPoolExecutor(
            max_workers=1, thread_name_prefix="aimm-browser", initializer=self._mark
        )
        # set when the run stops, so that a wait (e.g. for a login) ends
        self.stopping = threading.Event()

    def _mark(self: "SharedBrowser") -> None:
        self._thread = threading.get_ident()

    def run(self: "SharedBrowser", fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Call ``fn`` on the browser's thread, and return what it returns."""
        if threading.get_ident() == self._thread:
            return fn(*args, **kwargs)
        return self._executor.submit(fn, *args, **kwargs).result()

    def start(self: "SharedBrowser") -> None:
        """Nothing yet: Chromium is launched when the first page is needed (``context``)."""

    @property
    def running(self: "SharedBrowser") -> bool:
        """Whether Chromium has been launched (and not stopped)."""
        return self._context is not None

    def context(self: "SharedBrowser", proxy: "ProxySettings | None" = None) -> "BrowserContext":
        """The browser's context, launching Chromium the first time.

        ``proxy`` is used only by the call that launches it: the shared browser has one proxy.
        It runs on the browser's thread, as everything that uses the context must.
        """
        return self.run(self._open, proxy)

    def _open(self: "SharedBrowser", proxy: "ProxySettings | None") -> "BrowserContext":
        with self._lock:
            if self._context is None:
                playwright = self._start_playwright()
                try:
                    self._context = launch_shared_chromium(playwright, proxy, self.headless)
                except Exception:
                    playwright.stop()
                    raise
                self._playwright = playwright
            return self._context

    def _start_playwright(self: "SharedBrowser") -> "Playwright":
        # imported here: Playwright adds hundreds of modules and seconds to a start
        from playwright.sync_api import sync_playwright

        return sync_playwright().start()

    def stop(self: "SharedBrowser") -> None:
        """Close Chromium and Playwright, if they were started, on their thread; end it."""
        self.stopping.set()
        try:
            self.run(self._close)
        finally:
            self._executor.shutdown(wait=False)

    def _close(self: "SharedBrowser") -> None:
        with self._lock:
            context, playwright = self._context, self._playwright
            self._context = self._playwright = None
        if context is None:
            return
        forget_shared_chromium()
        try:
            context.close()
        finally:
            if playwright is not None:
                playwright.stop()
