"""The project site (website/, tools/build_site.py) builds, and its pages draw without errors."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.skipif(
    not os.environ.get("TSUNAGI_BROWSER_PYTHON"), reason="Optional Playwright environment"
)
def test_site_pages_draw(tmp_path):
    built = subprocess.run(
        [sys.executable, str(ROOT / "tools/build_site.py"), "--out", str(tmp_path / "site")],
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    if built.returncode and "urlopen error" in built.stderr:
        pytest.skip("The site build reads the releases from GitHub, which is out of reach")
    assert built.returncode == 0, built.stderr
    subprocess.run(
        [
            os.environ["TSUNAGI_BROWSER_PYTHON"],
            str(ROOT / "tools/check_site.py"),
            str(tmp_path / "site"),
        ],
        check=True,
        timeout=120,
    )
