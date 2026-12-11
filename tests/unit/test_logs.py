"""Tests for brl.core.logs: one JSON object per line, redacted, context-tagged, idempotent setup."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest

from brl.core.logs import (
    JsonlFormatter,
    RedactingFormatter,
    current_context,
    log_fields,
    run_context,
    setup_logging,
)

pytestmark = pytest.mark.unit

SECRET = "sk-zebra1234567890ABCDEFGHIJKL"


def test_setup_logging_is_idempotent() -> None:
    first = setup_logging(console=True, jsonl=False, logger_name="brl.test.idem")
    before = list(first.handlers)
    again = setup_logging(console=True, jsonl=False, logger_name="brl.test.idem")
    assert again is first
    assert len(again.handlers) == len(before) == 1, "handlers must not stack across calls"


def test_jsonl_sink_emits_parseable_lines_with_context(tmp_path: Path) -> None:
    logger = setup_logging(
        level="INFO",
        console=False,
        jsonl=True,
        logs_dir=tmp_path,
        jsonl_filename="run.jsonl",
        logger_name="brl.test.jsonl",
    )
    with run_context(run_id="run_01ABC", task_id="t04", condition="A", step=3):
        logger.info("action executed", extra=log_fields({"action_kind": "click", "ok": True}))
        logger.warning("leaked credential %s in message", SECRET)
        logger.info("nested secret field", extra=log_fields({"api_key": SECRET}))
    logger.handlers[0].flush()

    lines = (tmp_path / "run.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 3, "expected exactly one JSON object per log call"
    parsed = [json.loads(line) for line in lines]
    assert all(row["run_id"] == "run_01ABC" for row in parsed)
    assert parsed[0]["action_kind"] == "click"
    assert parsed[0]["step"] == 3
    assert parsed[0]["level"] == "INFO"
    assert SECRET not in lines[1], "message text must be redacted before it reaches disk"
    assert SECRET not in lines[2], "extra fields must be redacted before they reach disk"
    assert parsed[2]["api_key"] == "***REDACTED***"


def test_run_context_nesting_and_restoration() -> None:
    logger = setup_logging(console=False, jsonl=False, logger_name="brl.test.ctx")
    assert current_context() == {}
    with run_context(run_id="run_outer"), run_context(step=1):
        assert current_context() == {"run_id": "run_outer", "step": 1}
        with run_context(step=2):
            assert current_context()["step"] == 2
        assert current_context()["step"] == 1
    assert current_context() == {}
    assert logger.name == "brl.test.ctx"


def test_console_formatter_redacts_and_appends_context(caplog: pytest.LogCaptureFixture) -> None:
    handler = logging.StreamHandler()
    handler.setFormatter(RedactingFormatter("%(levelname)s %(name)s %(message)s"))
    records: list[str] = []
    handler.emit = records.append  # type: ignore[method-assign]
    record = logging.LogRecord(
        "brl.test", logging.INFO, "logs.py", 1, f"using key {SECRET}", None, None
    )
    with run_context(run_id="run_XYZ"):
        formatted = handler.format(record)
    assert SECRET not in formatted
    assert "run_id=run_XYZ" in formatted


def test_jsonl_formatter_serialises_odd_values(tmp_path: Path) -> None:
    record = logging.LogRecord("brl.test", logging.ERROR, "logs.py", 2, "obj here", None, None)
    record._brl_jsonl_fields = {"obj": object(), "path": tmp_path / "x"}
    parsed = json.loads(JsonlFormatter().format(record))
    assert parsed["level"] == "ERROR"
    assert str(tmp_path / "x") in parsed["path"]
    assert "obj here" in parsed["msg"]


def test_jsonl_formatter_records_exception_text() -> None:
    try:
        raise ValueError(f"boom with {SECRET}")
    except ValueError:
        import sys

        record = logging.LogRecord(
            "brl.test", logging.ERROR, "logs.py", 3, "failed", None, sys.exc_info()
        )
        parsed = json.loads(JsonlFormatter().format(record))
    assert SECRET not in parsed["exc"]
    assert "ValueError" in parsed["exc"]


def test_log_fields_wraps_under_a_single_key() -> None:
    payload = log_fields({"msg": "attempted override", "step": 4})
    assert set(payload) == {"_brl_jsonl_fields"}
    assert payload["_brl_jsonl_fields"]["step"] == 4


def test_quiet_loggers_are_not_more_verbose_than_brl() -> None:
    setup_logging(level="WARNING", console=False, jsonl=False, logger_name="brl.test.quiet")
    assert logging.getLogger("httpx").level >= logging.WARNING


def test_setup_creates_logs_dir(tmp_path: Path) -> None:
    target = tmp_path / "deep" / "logs"
    logger = setup_logging(console=False, jsonl=True, logs_dir=target, logger_name="brl.test.dir")
    logger.info("hello")
    assert (target / "brl.jsonl").exists()
    for handler in logger.handlers:
        handler.close()
