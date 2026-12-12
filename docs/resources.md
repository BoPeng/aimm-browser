# Shared resource: aimm-browser

## Use it in a marketplace plugin

Depend on it:

```toml
[project]
dependencies = ["aimm-core>=1.0.0,<2", "aimm-browser>=0.1"]

[project.entry-points."aimm_core.marketplaces"]
mymarket = "aimm_mymarket:MyMarketplace"
```

Subclass `BrowserMarketplace` instead of aimm's `Marketplace`, and read pages in its browser:

```python
from aimm_browser import BrowserMarketplace, WebPage


class MyMarketplace(BrowserMarketplace[MyMarketplaceConfig, MyItemConfig]):
    market_type = "mymarket"

    def read_search_page(self, search):
        self.page = self.create_page()
        self.goto_url(search.url)
        return MySearchResultPage(self.page, self.logger).get_listings()
```

The constructor is `BrowserMarketplace(name, browser=None, keyboard_monitor=None, logger=None)`.
Without a `browser`, the marketplace takes the shared Chromium from the pool of resources aimm
hands it (`use_resources`) when it first opens a page. It is the one aimm started. Override `saved_session`,
`discard_session` and `has_login_cookie` to keep a login between runs.

Playwright's Chromium must be installed where aimm runs:

```bash
playwright install chromium
```
