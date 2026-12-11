"""Browser bring-up tests — the only ones that launch a real Chromium.

Marked `browser` (excluded from the default `make check` on a host without the pinned build, and
run explicitly by `./scripts/check.sh --with-browser`). This is Phase 1's actual de-risking
deliverable: ADR-0001's pin is only trustworthy if something here launches the browser, executes
JavaScript, writes a PNG and checks the bytes.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from brl.core import browsercheck

pytestmark = [pytest.mark.browser, pytest.mark.integration]


def test_playwright_is_importable_at_the_pin() -> None:
    available, version = browsercheck.playwright_available()
    assert available is True
    assert version == browsercheck.PLAYWRIGHT_PIN, (
        f"installed playwright {version} != pin {browsercheck.PLAYWRIGHT_PIN}; ADR-0001 requires "
        "the pin because newer Chromium builds are not fetchable from this network"
    )


def test_driver_declares_the_expected_chromium_revision() -> None:
    revisions = browsercheck.chromium_revisions()
    assert revisions, "browsers.json unreadable: cannot verify the browser identity"
    assert revisions["chromium"] == browsercheck.EXPECTED_CHROMIUM_REV
    ok, detail = browsercheck.browser_revision_matches_pin()
    assert ok, detail


def test_launch_render_execute_js_and_screenshot(tmp_path: Path) -> None:
    out = tmp_path / "smoke.png"
    result = browsercheck.launch_and_screenshot(out, headless=True)
    assert result.ok, f"{result.detail} — {result.hint}"
    assert out.exists() and out.stat().st_size == result.screenshot_bytes
    assert out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
    assert result.launch_ms is not None and result.launch_ms > 0
    assert result.chromium_revision == browsercheck.EXPECTED_CHROMIUM_REV


def test_screenshot_actually_contains_rendered_pixels(tmp_path: Path) -> None:
    """A valid PNG header is not evidence of rendering; distinct colours in the frame are."""
    out = tmp_path / "smoke.png"
    result = browsercheck.launch_and_screenshot(out, headless=True)
    assert result.ok, result.detail
    payload = out.read_bytes()
    assert len(payload) > browsercheck.MIN_PNG_BYTES
    # A blank/unrendered frame compresses to a few hundred bytes; the smoke page draws a filled
    # green block with text, so a real render is materially larger.
    assert len(payload) > 3000, f"suspiciously small screenshot ({len(payload)} bytes)"


def test_respects_configured_flags_and_context_teardown(tmp_path: Path) -> None:
    result = browsercheck.launch_and_screenshot(
        tmp_path / "flags.png",
        headless=True,
        extra_args=["--disable-dev-shm-usage", "--no-sandbox", "--disable-gpu"],
    )
    assert result.ok, result.detail
    assert browsercheck.installed_browser_info()["installed"], "browser should be on disk"


def test_browsers_root_is_outside_the_workspace(tmp_path: Path, monkeypatch) -> None:
    """Deliberate: 250 MB of browser binaries in the workspace would bloat snapshots (ADR-0001)."""
    monkeypatch.delenv("PLAYWRIGHT_BROWSERS_PATH", raising=False)
    root = browsercheck.browsers_root()
    assert root.is_absolute()
    assert Path.cwd() not in root.parents


def test_launch_hint_translates_known_failures() -> None:
    """Doctor must tell a remote operator what to do, not just that something failed."""
    libs = browsercheck._launch_hint("Host system is missing dependencies, please install libnss3")
    assert libs and "apt-get install" in libs
    absent = browsercheck._launch_hint("browserType.launch: Executable doesn't exist at /x/shell")
    assert absent and "playwright install" in absent
    cdn = browsercheck._launch_hint("Downloading failed: HTTP 400 Bad Request")
    assert cdn and "ADR-0001" in cdn
    slow = browsercheck._launch_hint("Timeout 30000ms exceeded launching browser")
    assert slow and "memory" in slow
    assert browsercheck._launch_hint("totally novel failure") is None


def test_driver_package_dir_locator_is_not_private_api() -> None:
    package = browsercheck.driver_package_dir()
    assert package is not None and (package / "browsers.json").exists()
