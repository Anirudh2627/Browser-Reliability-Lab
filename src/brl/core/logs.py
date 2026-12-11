"""Structured logging: human console line + per-process JSONL, both redacted.

Contract (docs/dev/conventions.md §Logging):
* ``logger.info("msg", extra={"k": v})`` — the ``extra`` mapping is attached to the JSONL
  record and passed through :func:`brl.core.redact.redact_mapping`.
* a run/step context (run_id, task_id, condition, step) is attached automatically by
  :func:`run_context`, so log lines can be cross-referenced with trace records without
  threading ids through every call site.
* repeated :func:`setup_logging` calls replace our own handlers instead of stacking them:
  duplicated JSONL lines would corrupt per-run log analysis.
"""

from __future__ import annotations

import contextlib
import contextvars
import json
import logging
import sys
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Any

from brl.core.redact import redact_mapping, redact_text

JSONL_ATTR = "_brl_jsonl_fields"
MANAGED_ATTR = "_brl_managed"
# default=None, not {}: a mutable ContextVar default would be shared across contexts (B039).
_CONTEXT: contextvars.ContextVar[dict[str, Any] | None] = contextvars.ContextVar(
    "brl_log_ctx", default=None
)


def _ctx() -> dict[str, Any]:
    """The ambient log context, normalised to a dict."""
    return _CONTEXT.get() or {}


_PREFIX = "[brl]"


class RedactingFormatter(logging.Formatter):
    """Console formatter: scrubbed text, context appended as ``k=v``."""

    def format(self, record: logging.LogRecord) -> str:
        base = super().format(record)
        ctx = _ctx()
        suffix = "".join(
            f" {key}={_compact(value)}" for key, value in sorted(ctx.items()) if value is not None
        )
        line = f"{base}{suffix}" if suffix else base
        if record.exc_info:
            line = f"{line}\n{redact_text(self.formatException(record.exc_info))}"
        return redact_text(line)


class JsonlFormatter(logging.Formatter):
    """One JSON object per line — greppable and directly loadable by analysis code."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": f"{record.created:.3f}",
            "level": record.levelname,
            "logger": record.name,
            "msg": redact_text(record.getMessage()),
        }
        for key, value in _ctx().items():
            if value is not None:
                payload[key] = redact_mapping(value)
        extra = getattr(record, JSONL_ATTR, None)
        if isinstance(extra, Mapping):
            payload.update(redact_mapping(dict(extra)))
        if record.exc_info:
            payload["exc"] = redact_text(self.formatException(record.exc_info))
        try:
            return json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
        except (TypeError, ValueError):  # pragma: no cover - defensive
            return json.dumps({"level": record.levelname, "msg": "unserializable log record"})


def _compact(value: Any) -> str:
    text = str(value)
    return text if len(text) <= 32 else text[:31] + "…"


def setup_logging(
    *,
    level: str = "INFO",
    console: bool = True,
    jsonl: bool = True,
    logs_dir: Path | None = None,
    jsonl_filename: str = "brl.jsonl",
    logger_name: str = "brl",
    quiet_loggers: tuple[str, ...] = ("httpx", "httpcore", "urllib3"),
) -> logging.Logger:
    """Configure the ``brl`` logger tree and return it. Safe to call repeatedly."""
    logger = logging.getLogger(logger_name)
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    logger.propagate = False

    for handler in list(logger.handlers):
        if getattr(handler, MANAGED_ATTR, False):
            logger.removeHandler(handler)
            with contextlib.suppress(OSError):
                handler.close()

    if console:
        stream = logging.StreamHandler(sys.stderr)
        stream.setFormatter(RedactingFormatter(f"{_PREFIX} %(levelname)s %(name)s %(message)s"))
        setattr(stream, MANAGED_ATTR, True)
        logger.addHandler(stream)

    if jsonl and logs_dir is not None:
        logs_dir.mkdir(parents=True, exist_ok=True)
        file_handler = logging.FileHandler(logs_dir / jsonl_filename, encoding="utf-8")
        file_handler.setFormatter(JsonlFormatter())
        setattr(file_handler, MANAGED_ATTR, True)
        logger.addHandler(file_handler)

    for noisy in quiet_loggers:
        logging.getLogger(noisy).setLevel(max(logging.WARNING, logger.level))

    return logger


def log_fields(fields: Mapping[str, Any]) -> dict[str, Any]:
    """Build the ``extra`` payload for ``logger.info(..., extra=log_fields({...}))``.

    Wrapped in one key so a caller cannot accidentally overwrite LogRecord attributes such
    as ``msg`` or ``levelname`` — a real, silent-corruption failure mode.
    """
    return {JSONL_ATTR: dict(fields)}


@contextlib.contextmanager
def run_context(**fields: Any) -> Iterator[None]:
    """Merge fields into the ambient log context for the duration of the block."""
    merged = dict(_ctx())
    merged.update(redact_mapping({k: v for k, v in fields.items() if v is not None}))
    token = _CONTEXT.set(merged)
    try:
        yield
    finally:
        _CONTEXT.reset(token)


def current_context() -> dict[str, Any]:
    return dict(_ctx())


def get_logger(name: str | None = None) -> logging.Logger:
    return logging.getLogger("brl" if not name else f"brl.{name}")
