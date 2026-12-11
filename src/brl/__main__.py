"""``python -m brl`` entry point (works before the console script is installed)."""

from __future__ import annotations

from brl.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
