"""Fixtures for all tests, and a small browser marketplace they use."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, Type
from unittest.mock import MagicMock

import pytest
from ai_marketplace_monitor.marketplaces.base import ItemConfig, MarketplaceConfig

from aimm_browser import BrowserMarketplace, shared_browser


class DemoBrowserMarketplace(BrowserMarketplace[MarketplaceConfig, ItemConfig]):
    """A marketplace read in a browser; it reads no pages of its own."""

    market_type = "demo"
    display_name = "Demo"
    config_class = MarketplaceConfig
    item_config_class = ItemConfig

    @classmethod
    def get_config(cls: Type[DemoBrowserMarketplace], **kwargs: Any) -> MarketplaceConfig:
        return MarketplaceConfig(**kwargs)


class FakeChromium:
    """Playwright's chromium: writes the port it chose to the profile, as Chromium does.

    Its context is the shared browser's: it has no ``new_context``.
    """

    def __init__(self, port: str | None) -> None:
        self.port = port
        self.launched: Dict[str, Any] = {}
        self.context = MagicMock(spec=["pages", "add_cookies", "new_page", "close"])
        self.context.pages = []

    def launch_persistent_context(self, profile: str, **kwargs: Any) -> Any:
        self.launched = {"profile": profile, **kwargs}
        if self.port is not None:
            Path(profile, shared_browser.DEVTOOLS_PORT_FILE).write_text(f"{self.port}\n/x\n")
        return self.context


@pytest.fixture(autouse=True)
def browser_endpoint_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Tests never read or replace the endpoint of the user's running monitor."""
    path = tmp_path / "browser-endpoint.json"
    monkeypatch.setattr(shared_browser, "ENDPOINT_FILE", path)
    monkeypatch.setattr(shared_browser, "_endpoint", None)
    return path
