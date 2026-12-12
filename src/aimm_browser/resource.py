"""The shared Chromium as a plugin resource, started with aimm whenever aimm-browser is installed.

aimm-browser registers ``SharedBrowser`` in the entry point group ``aimm_core.resources``, so the
engine starts it when it opens, whatever marketplaces are configured, and stops it at shutdown.
``BrowserMarketplace`` also declares it (``Provider.resources``), and gets the same one from the
pool of the run. What the browser is used for is for the marketplaces and the configure chat to
say: this module only runs it and shares it.

``start`` launches Chromium on the browser's own thread and returns at once. A Chromium that
cannot be launched (no display, for instance) is reported, and launched again when a page is
first asked for (``context``). A Chromium that is closed while aimm runs (its last window
closed, or the process killed) is launched again at once, so the browser view is never blank. Playwright's sync API objects belong to the thread that made
them, but the engine calls a marketplace in whichever worker thread is free. So the browser lives
on a thread of its own: ``run`` calls a function there (``BrowserMarketplace.in_browser``), and
Chromium is launched and closed there too. Others (the configure chat) connect to it over CDP
(``shared_browser.shared_endpoint``).

Chromium has one proxy, chosen when it is launched. The Chromium launched at start has had no
marketplace to choose it, so the first marketplace that asks for a page with a proxy has it
launched again with that proxy; after that the first choice stands, as it always did.
"""

from __future__ import annotations

import logging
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
        # the proxy Chromium was launched with, and whether a marketplace has asked for it yet
        # (the Chromium launched at start has not)
        self._proxy: "ProxySettings | None" = None
        self._claimed = False

    def _mark(self: "SharedBrowser") -> None:
        self._thread = threading.get_ident()

    def run(self: "SharedBrowser", fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
        """Call ``fn`` on the browser's thread, and return what it returns."""
        if threading.get_ident() == self._thread:
            return fn(*args, **kwargs)
        return self._executor.submit(fn, *args, **kwargs).result()

    def start(self: "SharedBrowser") -> None:
        """Launch Chromium in the background, so that it is there once aimm is running."""
        self._executor.submit(self._launch_at_start)

    def _launch_at_start(self: "SharedBrowser") -> None:
        try:
            self._open(None, claim=False)
        except Exception as e:
            logging.getLogger("aimm").warning(
                f"aimm's browser could not be started ({e}); it is tried again when a page is needed."
            )

    @property
    def running(self: "SharedBrowser") -> bool:
        """Whether Chromium has been launched (and not stopped)."""
        return self._context is not None

    def context(self: "SharedBrowser", proxy: "ProxySettings | None" = None) -> "BrowserContext":
        """The browser's context, launching Chromium if it is not running.

        ``proxy`` counts only for the first call: the shared browser has one proxy. If Chromium
        was launched at start, that call launches it again to have it. It runs on the
        browser's thread, as everything that uses the context must.
        """
        return self.run(self._open, proxy)

    def _open(
        self: "SharedBrowser", proxy: "ProxySettings | None", claim: bool = True
    ) -> "BrowserContext":
        if (
            claim
            and not self._claimed
            and proxy is not None
            and self.running
            and proxy != self._proxy
        ):
            self._close()
        with self._lock:
            if self._context is None:
                self._stop_playwright()  # of a Chromium that closed: it cannot be started twice
                playwright = self._start_playwright()
                try:
                    context = launch_shared_chromium(playwright, proxy, self.headless)
                except Exception:
                    playwright.stop()
                    raise
                self._context = context
                context.on("close", lambda *_: self._closed(context))
                self._playwright = playwright
                self._proxy = proxy
            if claim:
                self._claimed = True
            return self._context

    def _closed(self: "SharedBrowser", context: "BrowserContext") -> None:
        """Chromium went away without us (its window closed, or killed): launch it again."""
        with self._lock:
            if self._context is not context:  # closed by ``_close``, or already replaced
                return
            self._context = None
        forget_shared_chromium()
        if not self.stopping.is_set():
            logging.getLogger("aimm").warning("aimm's browser was closed; starting it again.")
            # not here: this runs inside Playwright's event dispatch
            self._executor.submit(self._relaunch)

    def _relaunch(self: "SharedBrowser") -> None:
        try:
            self._open(self._proxy, claim=False)
        except Exception as e:
            logging.getLogger("aimm").warning(
                f"aimm's browser could not be started again ({e}); it is tried again when a page is needed."
            )

    def _stop_playwright(self: "SharedBrowser") -> None:
        playwright, self._playwright = self._playwright, None
        if playwright is not None:
            try:
                playwright.stop()
            except Exception as e:
                logging.getLogger("aimm").debug(f"Playwright of the closed browser: {e}")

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
