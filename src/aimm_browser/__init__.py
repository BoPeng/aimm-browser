"""A browser for the marketplaces of AI Marketplace Monitor that need one.

aimm's core has no browser. A marketplace plugin that reads its pages in a browser depends on
aimm-browser and subclasses ``BrowserMarketplace``: it then shares one Chromium
(``SharedBrowser``) with the other marketplaces of the run and the configure chat, and gets
pages, paced navigation, saved login sessions and the web UI's browser view.

aimm-browser is a library, not a plugin: it serves no config section, so it registers no entry
point. aimm finds its resource and its page through the marketplaces that subclass
``BrowserMarketplace`` (``Provider.resources``, ``Provider.web_pages``).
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
