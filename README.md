# aimm-browser

A browser for the marketplaces of [AI Marketplace Monitor](https://github.com/BoPeng/aimm-core) (aimm) that need one.

aimm's core has no browser, so that it stays light where no marketplace needs one, e.g. one
searched through a web API. aimm-browser brings the browser for the marketplaces that do:

- **`BrowserMarketplace`**, the base class of a marketplace read in a browser. It adds pages
  (`create_page`), navigation that retries and takes turns with the other users of the browser
  (`goto_url`), saved login sessions (`saved_session`, `discard_session`, `has_login_cookie`),
  `needs_browser` and `listing_needs_browser`.
- **One Chromium** (`SharedBrowser`) for all the marketplaces of a run. It is launched when
  the first page is needed, and the configure chat connects to it over CDP, so the chat is
  logged in to a marketplace whenever the monitor is, and never logs in itself
  (`shared_endpoint`, `navigation_slot`, `search_slot`).
- **`WebPage`**, helpers for a marketplace's page classes.
- **The browser view**, a web UI page that shows the browser, e.g. to finish a login. It is
  declared for aimm-webui (`browser_view`), which will serve it.

aimm-browser runs the browser itself. It registers its resource (`SharedBrowser`) in the entry
point group `aimm_core.resources`, which the engine starts when it opens: Chromium is up whenever
the package is installed, with or without a marketplace that needs it, and it serves no config
section. It is launched in the background; if it cannot be (no display, for instance) aimm says
so and goes on, and the browser is launched again when a page is first asked for. What it is used
for is left to the marketplaces and the configure chat. Chromium has one proxy, chosen when it
is launched: the one launched at start has none, so the first marketplace with a proxy has it
launched again with that proxy.

## Documentation

Setup and options: **[aimm-browser on the AI Marketplace Monitor documentation](https://ai-marketplace-monitor.readthedocs.io/en/latest/modular/aimm-browser/index.html)**.

## Develop

```bash
uv run --group dev pytest
```

Tests that need a real Chromium are skipped where it cannot be launched.

## License

AGPL-3.0-or-later, as aimm itself: this code comes from aimm's core.
