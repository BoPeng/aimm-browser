"""The base class of marketplaces that are searched in a browser.

aimm's ``Marketplace`` has no browser. A marketplace plugin that reads its pages in one
subclasses ``BrowserMarketplace`` instead, and gets pages, navigation that takes turns with the
other users of the browser, and saved login sessions. Its browser is aimm's shared Chromium
(``SharedBrowser``), a resource the run starts for it, or a browser it is given.
"""

import threading
import time
from logging import Logger
from typing import TYPE_CHECKING, Any, Callable, ClassVar, Sequence, Type, TypeVar, cast

from aimm_core.marketplaces.base import Marketplace, TItemConfig, TMarketplaceConfig
from aimm_core.plugins import Resource, ResourcePool
from aimm_core.utils import hilight

from .resource import SharedBrowser
from .shared_browser import BrowserBusyError, navigation_slot
from .view import browser_view

T = TypeVar("T")

if TYPE_CHECKING:
    from playwright.sync_api import (
        Browser,
        BrowserContext,
        Page,
        ProxySettings,
        StorageState,
    )


class BrowserMarketplace(Marketplace[TMarketplaceConfig, TItemConfig]):
    # whether searching needs the browser; the monitor starts it only if an enabled
    # marketplace does (or when the web UI's browser view is opened)
    needs_browser: ClassVar[bool] = True

    @classmethod
    def listing_needs_browser(cls: Type["BrowserMarketplace"], post_url: str) -> bool:
        """Whether checking this listing (aimm check) needs the browser."""
        return cls.needs_browser

    @classmethod
    def resources(cls: Type["BrowserMarketplace"]) -> Sequence[Type[Resource]]:
        """The shared Chromium, started for the marketplaces of a run."""
        return (*super().resources(), SharedBrowser)

    @classmethod
    def web_pages(cls: Type["BrowserMarketplace"]) -> Sequence[Any]:
        """The browser view, where the user can see the browser and finish a login."""
        return (*super().web_pages(), browser_view)

    def __init__(
        self: "BrowserMarketplace",
        name: str,
        logger: Logger | None = None,
        browser: "Browser | BrowserContext | None" = None,
    ) -> None:
        # the engine makes marketplaces as cls(name, logger); a browser is given only to use
        # it instead of the shared one (tests, the configure chat)
        super().__init__(name, logger)
        # a browser, or the shared browser's context (see shared_browser.py); without one,
        # the shared browser of the pool the run hands it (use_resources)
        self.browser = browser
        # whether the browser was given, rather than the shared one of the run
        self.own_browser = browser is not None
        # set when the engine stops the marketplace, so that a wait (a login) ends
        self.stopping = threading.Event()
        self.resource_pool: ResourcePool | None = None
        # page loads: 0 waits as long as it takes; the chat sets a limit, and fewer retries
        self.navigation_timeout_ms = 0
        self.navigation_retries = 10
        # seconds to wait for the shared browser's other user; None waits as long as it takes
        self.navigation_wait: float | None = None
        self.page: Page | None = None
        # set by the configure chat: use the browser as it is; never log in or save sessions
        self.passive = False

    def use_resources(self: "BrowserMarketplace", pool: ResourcePool) -> None:
        """Keep the pool, to take the shared browser from it when a page is first needed."""
        self.resource_pool = pool

    def set_browser(
        self: "BrowserMarketplace", browser: "Browser | BrowserContext | None" = None
    ) -> None:
        if browser is not None:
            self.browser = browser
            self.own_browser = True
            self.page = None

    def shared_browser(self: "BrowserMarketplace") -> SharedBrowser | None:
        """The shared browser of the run, unless a browser was given."""
        if self.own_browser or self.resource_pool is None:
            return None
        return self.resource_pool.get(SharedBrowser)

    def in_browser(self: "BrowserMarketplace", fn: Callable[..., T], *args: Any) -> T:
        """Call ``fn`` on the shared browser's thread (here if the browser was given).

        Every method that uses pages must run this way: the engine calls a marketplace from
        whichever worker thread is free, and Playwright works only on the browser's thread.
        """
        shared = self.shared_browser()
        return fn(*args) if shared is None else shared.run(fn, *args)

    def is_stopping(self: "BrowserMarketplace") -> bool:
        """Whether the marketplace, or the run's shared browser, is being stopped."""
        shared = self.shared_browser()
        return self.stopping.is_set() or (shared is not None and shared.stopping.is_set())

    def stop(self: "BrowserMarketplace") -> None:
        self.stopping.set()
        super().stop()
        if self.browser is not None:
            # stop closing the browser since Ctrl-C will kill playwright,
            # leaving browser in a dysfunctional status.
            # see
            #   https://github.com/microsoft/playwright-python/issues/1170
            # for details.
            # self.browser.close()
            self.browser = None
            self.page = None

    def _proxy(self: "BrowserMarketplace") -> "ProxySettings | None":
        """A proxy of the monitor section, in the form Playwright takes."""
        config = getattr(self, "config", None)
        if config is None or config.monitor_config is None:
            return None
        return cast("ProxySettings | None", config.monitor_config.get_proxy_options())

    def create_page(self: "BrowserMarketplace", swap_proxy: bool = False) -> "Page":
        if self.resource_pool is not None and not self.own_browser:
            # the shared browser may have been launched again since the last page
            context = self.resource_pool.get(SharedBrowser).context(self._proxy())
            if context is not self.browser:
                self.browser = context
                self.page = None
        if self.page is not None and self.page.is_closed():
            self.page = None
        if self.browser is None:
            raise RuntimeError(f"Marketplace {self.name} has no browser to open a page in.")

        # if there is an existing page, asked to swap_proxy, and there is an proxy_server
        # setting with multiple proxies
        if (
            self.page
            and swap_proxy
            and not self.shared_context  # its proxy was set at launch
            and self.config.monitor_config is not None
            and isinstance(self.config.monitor_config.proxy_server, list)
            and len(self.config.monitor_config.proxy_server) > 1
        ):
            self.page.close()
            self.page = None

        if self.page is None and self.shared_context:
            self.page = self._shared_page()
        if self.page is None:
            proxy = self._proxy()
            session = self.saved_session()
            browser = cast("Browser", self.browser)
            try:
                context = browser.new_context(proxy=proxy, storage_state=session)
            except Exception as e:
                if session is None:
                    raise
                # the saved session is at fault only if the browser works without it
                context = browser.new_context(proxy=proxy)
                if self.logger:
                    self.logger.warning(
                        f"""{hilight("[Login]", "fail")} The saved {self.name} session cannot be used ({e}), logging in again."""
                    )
                self.discard_session()
            self.page = context.new_page()
        return self.page

    @property
    def shared_context(self: "BrowserMarketplace") -> bool:
        """Whether ``browser`` is the shared browser's context (see shared_browser.py)."""
        return self.browser is not None and not hasattr(self.browser, "new_context")

    def _shared_page(self: "BrowserMarketplace") -> "Page":
        """A page in the shared context, with the saved session's cookies if not logged in."""
        context = cast("BrowserContext", self.browser)
        session = self.saved_session()
        if session is not None and not self.has_login_cookie(context):
            try:
                context.add_cookies(cast(Any, session.get("cookies") or []))
            except Exception as e:
                if self.logger:
                    self.logger.warning(
                        f"""{hilight("[Login]", "fail")} The saved {self.name} session cannot be used ({e}), logging in again."""
                    )
                self.discard_session()
        # the window opens with a blank page: use it rather than open another
        for page in context.pages:
            if page.url == "about:blank":
                return page
        return context.new_page()

    def has_login_cookie(self: "BrowserMarketplace", context: "BrowserContext") -> bool:
        """Whether the context holds this marketplace's login cookie."""
        return False

    def saved_session(self: "BrowserMarketplace") -> "StorageState | None":
        """The browser state (cookies, local storage) saved by a previous login, if any."""
        return None

    def discard_session(self: "BrowserMarketplace") -> None:
        """Remove the saved session, which cannot be used."""

    def goto_url(self: "BrowserMarketplace", url: str, attempt: int = 0) -> None:
        try:
            assert self.page is not None
            if self.logger:
                self.logger.debug(f"{hilight('[Retrieve]', 'info')} Navigating to {url}")
            with navigation_slot(self.navigation_wait):
                self.page.goto(url, timeout=self.navigation_timeout_ms)
                self.page.wait_for_load_state("domcontentloaded")
        except (KeyboardInterrupt, BrowserBusyError):
            raise
        except Exception as e:
            if attempt >= self.navigation_retries:
                raise RuntimeError(
                    f"Failed to navigate to {url} after {attempt} attempts. {e}"
                ) from e
            time.sleep(5)
            if self.page is not None and self.page.is_closed():
                self.create_page()  # in the browser launched again, with the saved session
            self.goto_url(url, attempt + 1)
