"""Config *source* handling: repo discovery, TOML reading, layering, env overrides.

Separated from :mod:`brl.core.config` (the schema) so that the messy part — where settings come
from, and in what precedence order — is independently testable and stays honest:

    configs/default.toml  <  configs/local.toml (git-ignored)  <  BRL__SECTION__KEY env vars

Every layer records itself in ``Config.loaded_files`` / ``Config.overridden_keys``, because a run
record that cannot say which config produced it is not reproducible (design doc §6).
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

from brl.core.config_types import ConfigError

ENV_PREFIX = "BRL__"


def repo_root(environ: dict[str, str] | None = None) -> Path:
    """Project root: $BRL_REPO_ROOT, else nearest ancestor containing pyproject.toml, else cwd."""
    environ = os.environ if environ is None else environ
    override = environ.get("BRL_REPO_ROOT")
    if override:
        return Path(override).resolve()
    start = Path.cwd().resolve()
    for candidate in (start, *start.parents):
        if (candidate / "pyproject.toml").exists():
            return candidate
    return start


def default_config_path(environ: dict[str, str] | None = None) -> Path:
    environ = os.environ if environ is None else environ
    override = environ.get("BRL_CONFIG")
    if override:
        return Path(override)
    return repo_root(environ) / "configs" / "default.toml"


def local_config_path(environ: dict[str, str] | None = None) -> Path:
    environ = os.environ if environ is None else environ
    override = environ.get("BRL_CONFIG_LOCAL")
    if override:
        return Path(override)
    return repo_root(environ) / "configs" / "local.toml"


def read_toml(path: Path) -> dict[str, Any]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except FileNotFoundError as exc:
        raise ConfigError(f"config file not found: {path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path}: TOML syntax error: {exc}") from exc


def deep_update(target: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Recursive in-place merge of ``extra`` into ``target`` (dicts merge, others replace)."""
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(target.get(key), dict):
            deep_update(target[key], value)
        else:
            target[key] = value
    return target


def apply_env_overrides(data: dict[str, Any], environ: dict[str, str], out_log: list[str]) -> None:
    """Apply ``BRL__<SECTION>__<KEY>`` (and ``...__<SECTION>__<KEY>__<SUBKEY>``) onto ``data``.

    Values are coerced only for the unambiguous booleans/nulls/lists; everything else stays a
    string so pydantic does the real validation and a typo like ``BRL__RUNTIME__MAX_STEPS=ab_c``
    fails loudly instead of silently becoming a default.
    """
    for name in sorted(environ):
        if not name.startswith(ENV_PREFIX) or len(name) <= len(ENV_PREFIX):
            continue
        parts = name[len(ENV_PREFIX) :].lower().split("__")
        if len(parts) < 2 or not all(parts):
            continue
        section, key = parts[0], ".".join(parts[1:])
        value = coerce_env_value(environ[name])
        if not isinstance(data.get(section), dict):
            data[section] = {}
        if "." in key:  # nested, e.g. BRL__RUNTIME__VERIFY__ENABLED
            outer, inner = key.split(".", 1)
            node = data[section].setdefault(outer, {})
            if isinstance(node, dict):
                node[inner] = value
        else:
            data[section][key] = value
        out_log.append(f"{section}.{key}")


def coerce_env_value(raw: str) -> Any:
    text = raw.strip()
    lowered = text.lower()
    if lowered in {"true", "false"}:
        return lowered == "true"
    if lowered in {"null", "none"}:
        return None
    if "," in text:  # list syntax, used for browser.args
        return [item.strip() for item in text.split(",") if item.strip()]
    return text


def same_origin(left: str, right: str) -> bool:
    """scheme+host(+port) equality, used to detect a borrowed platform endpoint."""
    from urllib.parse import urlsplit

    a, b = urlsplit(left), urlsplit(right)
    return bool(a.scheme and a.netloc and a.scheme == b.scheme and a.netloc == b.netloc)
