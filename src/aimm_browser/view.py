"""The browser view: a web UI page that shows aimm's browser, e.g. to finish a login.

Declared through the web page hook (``Provider.web_pages``) of every ``BrowserMarketplace``.
A placeholder for now: aimm-webui will define what a page is, and serve this one; until then
it only names the page.
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class BrowserView:
    """A page of the web UI, by its path and its title in the menu."""

    path: str = "browser"
    title: str = "Browser"


browser_view = BrowserView()
