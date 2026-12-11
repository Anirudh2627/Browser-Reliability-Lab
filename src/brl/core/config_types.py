"""Shared, dependency-free types for configuration.

A leaf module: it exists so :mod:`brl.core.config` (schema) and
:mod:`brl.core.configsource` (layering) can both raise/return the same error type without one
importing the other.
"""

from __future__ import annotations

SCHEMA_VERSION = 1

CAPTURE_LEVELS = ("debug", "standard", "lean", "off")
SCREENSHOT_TRIGGERS = ("run_start", "digest_change", "error", "verdict_fail", "run_end")
ID_KINDS = ("run", "exp", "label", "note", "evt")


class ConfigError(ValueError):
    """Raised for any configuration problem. Callers must not proceed after it."""
