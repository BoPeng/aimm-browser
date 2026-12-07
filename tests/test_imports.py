"""Importing aimm-browser does not load Playwright: it is imported where a browser is used."""

import subprocess
import sys


def test_import_does_not_load_playwright() -> None:
    code = "import sys, aimm_browser\nprint('playwright' in sys.modules)"
    out = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert out == "False"
