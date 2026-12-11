"""Chromium bring-up checks — the de-risking core of Phase 1.

Why this module exists as its own thing (Phase 0 recon §5, risks E2/E5/E7): the Playwright
version is *pinned* because Chromium builds of revision >= 1208 cannot be downloaded from this
environment, and the pinned browser is useless if the system libraries are missing. Both facts
are only discoverable by actually launching a page, so ``doctor`` does exactly that rather than
trusting an install to have worked.

Phase 3 will grow a full browser lifecycle in ``brl.runtime``; this module stays deliberately
small and is reused as the preflight primitive.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# A page that needs no network and no server: proves launch, layout, script execution and
# screenshot encoding in one shot. The marker is drawn with a rectangle so a non-blank PNG is
# evidence of actual rendering (a blank/white frame would mean the compositor is broken).
_SMOKE_HTML = """<!doctype html>
<html><head><meta charset="utf-8"><title>brl-smoke</title>
<style>body{margin:0;font:16px sans-serif;background:#fafafa}
#marker{position:absolute;left:40px;top:40px;width:220px;height:120px;background:#1a7f37;
color:#fff;padding:8px}#js{margin-top:180px}</style></head>
<body><div id="marker">BRL RENDER OK</div><div id="js">pending</div>
<script>document.getElementById('js').textContent='JS ' + (2+3);</script>
</body></html>"""

PLAYWRIGHT_PIN = "1.57.0"
EXPECTED_CHROMIUM_REV = "1200"  # browsers.json of playwright 1.57.0 (measured in Phase 0)
MIN_PNG_BYTES = 2000
_MIN_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


@dataclass
class BrowserCheckResult:
    """Outcome of one preflight. ``ok`` False always carries a remediation hint."""

    ok: bool
    detail: str
    chromium_revision: str | None = None
    browser_path: str | None = None
    headless_shell: bool | None = None
    screenshot_bytes: int | None = None
    launch_ms: int | None = None
    hint: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "detail": self.detail,
            "chromium_revision": self.chromium_revision,
            "browser_path": self.browser_path,
            "headless_shell": self.headless_shell,
            "screenshot_bytes": self.screenshot_bytes,
            "launch_ms": self.launch_ms,
            "hint": self.hint,
            **self.extra,
        }


def playwright_available() -> tuple[bool, str | None]:
    """Import guard: returns (available, version)."""
    try:
        from importlib import metadata

        import playwright  # noqa: F401  (presence check)

        return True, metadata.version("playwright")
    except Exception:
        return False, None


def driver_package_dir() -> Path | None:
    """The bundled driver's ``package`` dir, without depending on private Playwright internals.

    ``playwright._impl._driver.get_driver_dir`` does not exist in the pinned 1.57.0 driver (found
    by running doctor, not by reading docs), so the package is located relative to the installed
    module instead. Both layouts are tried so a future re-packaging fails as ``None``, not as a
    wrong answer.
    """
    try:
        import playwright
    except Exception:
        return None
    base = Path(playwright.__file__).resolve().parent
    for candidate in (base / "driver" / "package", base / "driver"):
        if (candidate / "browsers.json").exists():
            return candidate
    return None


def chromium_revisions() -> dict[str, str]:
    """name -> revision from the *installed driver's* browsers.json: the authoritative pin."""
    revisions: dict[str, str] = {}
    package = driver_package_dir()
    if package is None:
        return revisions
    try:
        data = json.loads((package / "browsers.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return revisions
    for browser in data.get("browsers", []):
        name = browser.get("name")
        revision = browser.get("revision")
        if name and revision is not None:
            revisions[str(name)] = str(revision)
    return revisions


def _default_browsers_root() -> Path:
    """Playwright's per-OS cache location (replicated to avoid private-API coupling)."""
    if sys.platform.startswith("linux"):
        return Path.home() / ".cache" / "ms-playwright"
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Caches" / "ms-playwright"
    return Path.home() / "AppData" / "Local" / "ms-playwright"


def browsers_root() -> Path:
    """Where Playwright keeps downloaded browsers (honours PLAYWRIGHT_BROWSERS_PATH)."""
    override = os.environ.get("PLAYWRIGHT_BROWSERS_PATH")
    if override and override != "0":
        return Path(override)
    return _default_browsers_root()


def installed_browser_info() -> dict[str, Any]:
    """Where browsers live and which revisions are present. Launches nothing.

    Splitting this from the launch check lets doctor distinguish "not downloaded" from
    "downloaded but unrunnable" (missing system libs) — the two failure modes have opposite fixes.
    """
    root = browsers_root()
    info: dict[str, Any] = {"browsers_root": root.as_posix(), "installed": [], "error": None}
    if not root.exists():
        info["error"] = "browsers root does not exist (nothing downloaded yet)"
        return info
    info["installed"] = sorted(p.name for p in root.iterdir() if p.is_dir())
    return info


def launch_and_screenshot(
    out_path: Path | None = None,
    *,
    headless: bool = True,
    extra_args: list[str] | None = None,
    timeout_ms: int = 30_000,
    executable_path: str = "",
) -> BrowserCheckResult:
    """Launch Chromium, render the smoke page, screenshot it, verify the PNG is non-trivial."""
    import time

    started = time.monotonic()
    ok_pw, version = playwright_available()
    if not ok_pw:
        return BrowserCheckResult(
            False,
            "playwright is not importable",
            hint=f"pip install playwright=={PLAYWRIGHT_PIN} (see scripts/bootstrap_dev.sh)",
        )

    try:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import sync_playwright
    except Exception as exc:
        return BrowserCheckResult(
            False,
            f"playwright import failed: {type(exc).__name__}: {exc}",
            hint="reinstall playwright",
        )

    target = Path(out_path) if out_path else Path.cwd() / "data" / "artifacts" / "doctor-smoke.png"
    target.parent.mkdir(parents=True, exist_ok=True)
    args = list(extra_args or [])
    launch_kwargs: dict[str, Any] = {"headless": headless, "args": args, "timeout": timeout_ms}
    if executable_path:
        launch_kwargs["executable_path"] = executable_path

    try:
        with sync_playwright() as playwright:
            browser_type = playwright.chromium
            browser = browser_type.launch(**launch_kwargs)
            try:
                context = browser.new_context(viewport={"width": 1024, "height": 640})
                page = context.new_page()
                page.set_default_timeout(timeout_ms)
                page.set_content(_SMOKE_HTML, wait_until="load")
                js_marker = page.locator("#js").inner_text(timeout=timeout_ms)
                page.screenshot(path=str(target), type="png", timeout=timeout_ms)
                context.close()
            finally:
                browser.close()
    except PlaywrightError as exc:
        message = str(exc).strip().splitlines()[0] if str(exc).strip() else "unknown"
        return BrowserCheckResult(
            False,
            f"Chromium launch failed: {message}",
            hint=_launch_hint(str(exc))
            or f"playwright install chromium-headless-shell (v{version})",
            extra={"playwright_version": version},
        )
    except Exception as exc:
        return BrowserCheckResult(
            False, f"unexpected preflight error: {type(exc).__name__}: {exc}", playwright_hint()
        )

    elapsed = int((time.monotonic() - started) * 1000)
    if js_marker.strip() != "JS 5":
        return BrowserCheckResult(
            False,
            f"page loaded but JS marker wrong ({js_marker!r})",
            hint="compositor/sandbox mismatch; retry with browser.args including --no-sandbox",
        )
    if not target.exists():
        return BrowserCheckResult(
            False, "screenshot was not written", hint="check disk/permissions"
        )

    size = target.stat().st_size
    magic = target.read_bytes()[:8]
    revisions = chromium_revisions()
    result = BrowserCheckResult(
        size >= MIN_PNG_BYTES and magic == _MIN_PNG_MAGIC,
        f"rendered smoke page and wrote PNG in {elapsed} ms ({size} bytes)",
        chromium_revision=revisions.get("chromium"),
        browser_path=_executable_path_of(browser_type),
        headless_shell=headless,
        screenshot_bytes=size,
        launch_ms=elapsed,
        extra={"playwright_version": version, "png_magic_ok": magic == _MIN_PNG_MAGIC},
    )
    if not result.ok:
        result.hint = (
            f"screenshot looks wrong ({size} bytes, magic={magic!r}); fonts likely missing -> "
            "apt-get install -y fonts-liberation"
        )
    return result


def _executable_path_of(browser_type: Any) -> str | None:
    """Playwright reports the binary it launched; recorded so a distro-Chromium fallback is
    visible in the doctor report instead of being a silent substitution."""
    try:
        return str(browser_type.executable_path)
    except Exception:
        return None


def playwright_hint() -> str:
    return "re-run scripts/bootstrap_dev.sh and check `python -m brl doctor --json`"


def _launch_hint(text: str) -> str | None:
    """Translate Playwright's own error text into the specific remediation for this stack."""
    lowered = text.lower()
    if "host system is missing dependencies" in lowered or "libnss" in lowered:
        return "install system libs: apt-get install -y libnss3 libgbm1 libasound2 ... (see bootstrap_dev.sh)"
    if "executable doesn't exist" in lowered or "no such file or directory" in lowered:
        return f"playwright install chromium-headless-shell  (pinned playwright=={PLAYWRIGHT_PIN})"
    if "download" in lowered and ("404" in lowered or "400" in lowered or "bad request" in lowered):
        return (
            "CDN cannot serve this Chromium revision from this network: pin playwright=="
            f"{PLAYWRIGHT_PIN} (ADR-0001) or fall back to apt chromium via browser.executable_path"
        )
    if "timeout" in lowered:
        return "launch timed out: check memory pressure (1 GiB limit) and browser.args"
    return None


def apt_fallback_chromium() -> str | None:
    """Path of a distro Chromium, if present (documented fallback for the CDN constraint)."""
    for name in ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable"):
        found = shutil.which(name)
        if found:
            return found
    return None


def browser_revision_matches_pin(expected: str = EXPECTED_CHROMIUM_REV) -> tuple[bool, str]:
    revisions = chromium_revisions()
    actual = revisions.get("chromium", "")
    if not actual:
        return False, "browsers.json unreadable"
    return actual == expected, f"driver declares chromium rev {actual} (expected {expected})"


def run_playwright_install(kind: str = "chromium-headless-shell", *, timeout_s: int = 900) -> int:
    """Used by bootstrap scripts; returns the subprocess exit code (never raises here)."""
    try:
        return subprocess.run(
            [sys.executable, "-m", "playwright", "install", kind], check=False, timeout=timeout_s
        ).returncode
    except (OSError, subprocess.SubprocessError):
        return 1
