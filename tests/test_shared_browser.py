"""The monitor's Chromium, shared with other users of the browser over CDP (shared_browser.py)."""

from __future__ import annotations

import atexit
import json
import os
import stat
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any, Iterator, List
from unittest.mock import MagicMock

import pytest

from aimm_browser import shared_browser
from aimm_browser.shared_browser import (
    BrowserBusyError,
    navigation_slot,
    search_slot,
    shared_endpoint,
)
from tests.conftest import FakeChromium

# ------------------------------------------------------------------------- pacing


def test_page_loads_of_another_thread_wait_for_the_gap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shared_browser, "NAVIGATION_GAP", 0.3)
    monkeypatch.setattr(shared_browser, "_last_navigation", 0.0)
    monkeypatch.setattr(shared_browser, "_last_navigator", None)
    with navigation_slot():
        pass
    started = time.monotonic()
    with navigation_slot():  # the same thread: its own pace is unchanged
        pass
    assert time.monotonic() - started < 0.2
    waited: List[float] = []

    def other() -> None:
        t = time.monotonic()
        with navigation_slot():
            waited.append(time.monotonic() - t)

    thread = threading.Thread(target=other)
    thread.start()
    thread.join()
    assert waited and waited[0] >= 0.25


def test_a_busy_browser_raises_after_the_timeout() -> None:
    entered = threading.Event()
    release = threading.Event()

    def hold() -> None:
        with navigation_slot():
            entered.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    entered.wait(5)
    try:
        with pytest.raises(BrowserBusyError):
            with navigation_slot(timeout=0.1):
                pass
    finally:
        release.set()
        thread.join()


def test_one_search_at_a_time() -> None:
    entered = threading.Event()
    release = threading.Event()

    def hold() -> None:
        with search_slot():
            entered.set()
            release.wait(5)

    thread = threading.Thread(target=hold)
    thread.start()
    entered.wait(5)
    try:
        with pytest.raises(BrowserBusyError, match="another search"):
            with search_slot(timeout=0.1):
                pass
    finally:
        release.set()
        thread.join()
    with search_slot(timeout=1):
        pass


# ------------------------------------------------------------------------- endpoint


class _DevTools(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = json.dumps({"Browser": "Chrome/1", "webSocketDebuggerUrl": "ws://x"}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args: Any) -> None:
        pass


@contextmanager
def _devtools_server() -> Iterator[int]:
    server = HTTPServer(("127.0.0.1", 0), _DevTools)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1]
    finally:
        server.shutdown()
        server.server_close()


def test_the_endpoint_file_is_private_and_removed(browser_endpoint_file: Path) -> None:
    shared_browser._publish(1234)
    assert json.loads(browser_endpoint_file.read_text())["port"] == 1234
    if os.name == "posix":
        assert stat.S_IMODE(browser_endpoint_file.stat().st_mode) == 0o600
    shared_browser._unpublish(9999)  # another browser's: kept
    assert browser_endpoint_file.exists()
    shared_browser._unpublish(1234)
    assert not browser_endpoint_file.exists()


def test_an_endpoint_counts_only_if_chromium_answers(browser_endpoint_file: Path) -> None:
    assert shared_endpoint() is None  # no file
    with _devtools_server() as port:
        shared_browser._publish(port)
        assert shared_endpoint() == f"http://127.0.0.1:{port}"
    assert shared_endpoint() is None  # the port no longer answers (e.g. a Docker container's)


def test_the_shared_chromium_publishes_its_port(
    browser_endpoint_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    chromium = FakeChromium("4321")
    playwright: Any = MagicMock(chromium=chromium)
    proxy: Any = {"server": "http://proxy.example"}
    context = shared_browser.launch_shared_chromium(playwright, proxy=proxy, headless=True)
    try:
        assert context is chromium.context
        assert chromium.launched["proxy"] == proxy and chromium.launched["headless"] is True
        assert "--remote-debugging-address=127.0.0.1" in chromium.launched["args"]
        # this process knows its browser without asking it
        assert shared_endpoint() == "http://127.0.0.1:4321"
        assert json.loads(browser_endpoint_file.read_text())["port"] == 4321
    finally:
        shared_browser._unpublish(4321)
        atexit.unregister(shared_browser._unpublish)  # the fake browser's port is not ours
    assert not browser_endpoint_file.exists() and shared_endpoint() is None


def test_a_chromium_that_reports_no_port_is_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(shared_browser, "PORT_WAIT_SECONDS", 0.3)
    chromium = FakeChromium(None)
    with pytest.raises(RuntimeError, match="did not report its DevTools port"):
        shared_browser.launch_shared_chromium(MagicMock(chromium=chromium))
    chromium.context.close.assert_called_once()


def test_a_closed_chromium_is_forgotten(browser_endpoint_file: Path) -> None:
    chromium = FakeChromium("4322")
    shared_browser.launch_shared_chromium(MagicMock(chromium=chromium), headless=True)
    atexit.unregister(shared_browser._unpublish)
    assert browser_endpoint_file.exists()
    shared_browser.forget_shared_chromium()
    assert not browser_endpoint_file.exists() and shared_endpoint() is None
    shared_browser.forget_shared_chromium()  # nothing to forget
