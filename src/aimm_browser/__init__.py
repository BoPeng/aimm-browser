"""A browser for the marketplaces of AI Marketplace Monitor that need one.

aimm's core has no browser. A marketplace plugin that reads its pages in a browser depends on
aimm-browser and subclasses ``BrowserMarketplace``: it then shares one Chromium
(``SharedBrowser``) with the other marketplaces of the run and the configure chat, and gets
pages, paced navigation, saved login sessions and the web UI's browser view.

aimm-browser runs the browser itself: it registers ``SharedBrowser`` as a resource that the
engine starts with aimm (entry point group ``aimm_core.resources``), so Chromium is up whenever
the package is installed, whether or not a marketplace is configured. It serves no config
section. What the browser is used for is for others to say: a marketplace gets it from the pool
of the run (``Provider.resources``, ``Provider.web_pages``), and the configure chat connects to
it over CDP.
"""

from .marketplace import BrowserMarketplace
from .pages import WebPage
from .resource import SharedBrowser
from .shared_browser import (
    BrowserBusyError,
    launch_shared_chromium,
    navigation_slot,
    search_slot,
    shared_endpoint,
)
from .view import BrowserView, browser_view

__all__ = [
    "BrowserBusyError",
    "BrowserMarketplace",
    "BrowserView",
    "SharedBrowser",
    "WebPage",
    "browser_view",
    "launch_shared_chromium",
    "navigation_slot",
    "search_slot",
    "shared_endpoint",
]
