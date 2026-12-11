"""Tests for brl.core.doctor: report shape, role semantics, crash handling, drift comparison.

Doctor is the handover contract for a machine nobody can log into (ADR-0004), so its output
format is a tested interface, not an implementation detail.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from brl.core import doctor as doctor_module
from brl.core.config import Config
from brl.core.config_types import ConfigError
from brl.core.doctor import (
    EXIT_BLOCKING,
    EXIT_OK,
    Check,
    compare_reports,
    format_compare,
    format_text,
    load_report,
    resolve_role,
    run_doctor,
)

pytestmark = pytest.mark.unit


@pytest.fixture
def config(make_config) -> Config:
    return make_config()


def _named(fn: Any) -> Any:
    """Mirror what the @check decorator does, for locally-defined stub checks."""
    fn.check_name = fn.__name__
    return fn


def _patch_checks(monkeypatch: pytest.MonkeyPatch, *fns: Any) -> None:
    monkeypatch.setattr(doctor_module, "build_checks", lambda role: [_named(f) for f in fns])


def test_run_doctor_produces_a_serialisable_report(
    config: Config, monkeypatch, skip_browser
) -> None:
    def good(cfg: Config, **_kw) -> Check:
        return Check(status="pass", blocking=True, summary="fine", details={"n": 1})

    def noisy(cfg: Config, **_kw) -> Check:
        return Check(status="warn", blocking=False, summary="tight memory", hint="free RAM")

    _patch_checks(monkeypatch, good, noisy)
    report = run_doctor(config=config, role="dev", network=False)
    payload = json.loads(report.as_json())

    assert payload["schema_version"] == 1
    assert payload["role"] == "dev"
    assert payload["exit_code"] == EXIT_OK
    assert [c["name"] for c in payload["checks"]] == ["good", "noisy"]  # names injected by runner
    assert payload["summary"]["warn"] == 1
    assert payload["summary"]["blocking_failures"] == []
    assert "config_hash" in payload["config"]
    assert payload["config"]["verify_enabled"] is False
    assert "note" in payload


def test_blocking_failure_sets_exit_code(config: Config, monkeypatch) -> None:
    def broken(cfg: Config, **_kw) -> Check:
        return Check(status="fail", blocking=True, summary="chromium missing", hint="install")

    _patch_checks(monkeypatch, broken)
    report = run_doctor(config=config, role="run", network=False)
    assert report.exit_code == EXIT_BLOCKING
    assert report.summary["blocking_failures"] == ["broken"]


def test_non_blocking_failure_keeps_exit_zero(config: Config, monkeypatch) -> None:
    def meh(cfg: Config, **_kw) -> Check:
        return Check(status="fail", blocking=False, summary="cosmetic")

    _patch_checks(monkeypatch, meh)
    assert run_doctor(config=config, role="dev", network=False).exit_code == EXIT_OK


def test_check_that_raises_becomes_a_blocking_failure(config: Config, monkeypatch) -> None:
    def explodes(cfg: Config, **_kw) -> Check:
        raise RuntimeError("probe bug")

    _patch_checks(monkeypatch, explodes)
    report = run_doctor(config=config, role="dev", network=False)
    assert report.exit_code == EXIT_BLOCKING, "a crashing check must be loud, not silently ignored"
    row = report.checks[0]
    assert row["status"] == "fail"
    assert "RuntimeError" in row["summary"]


def test_text_report_lists_hints_and_exit_code(config: Config, monkeypatch) -> None:
    def one(cfg: Config, **_kw) -> Check:
        return Check(
            name="browser.launch",
            status="fail",
            blocking=True,
            summary="no chromium",
            hint="run scripts/bootstrap_dev.sh",
        )

    _patch_checks(monkeypatch, one)
    text = format_text(run_doctor(config=config, role="dev", network=False))
    assert "FAIL" in text
    assert "browser.launch" in text
    assert "run scripts/bootstrap_dev.sh" in text
    assert "exit code 10" in text


def test_resolve_role(make_config) -> None:
    cfg = make_config()
    assert resolve_role(cfg, "dev") == "dev"
    assert resolve_role(cfg, "run") == "run"
    assert resolve_role(cfg, "auto") == "dev", "no endpoint + phase 1 => dev"
    with pytest.raises(ConfigError):
        resolve_role(cfg, "production")


def test_full_check_suite_runs_offline_without_crashing(config: Config, skip_browser) -> None:
    """The real registry: every check must return a well-formed row, and the report must be JSON."""
    report = run_doctor(config=config, role="dev", network=False)
    names = {c["name"] for c in report.checks}
    assert {
        "toolchain.python",
        "host.memory",
        "secrets.platform_inference",
        "storage.writable",
    } <= names
    assert all(c["status"] in {"pass", "warn", "fail", "skip"} for c in report.checks)
    assert all(c["summary"] for c in report.checks), "every check must say something"
    json.loads(report.as_json())


def test_run_role_blocks_missing_gpu(config: Config, monkeypatch, skip_browser) -> None:
    from brl.core import doctor_checks

    monkeypatch.setattr(
        doctor_checks.system,
        "gpu_info",
        lambda: {"nvidia_smi": False, "devices": [], "total_mib": None},
    )
    dev = run_doctor(config=config, role="dev", network=False)
    run = run_doctor(config=config, role="run", network=False)
    dev_row = next(c for c in dev.checks if c["name"] == "host.gpu")
    run_row = next(c for c in run.checks if c["name"] == "host.gpu")
    assert dev_row["blocking"] is False
    assert run_row["blocking"] is True, "the same fact must be judged by the machine's role"
    assert run.exit_code == EXIT_BLOCKING


def test_reps_drift_is_reported(make_config, skip_browser) -> None:
    cfg = make_config({"BRL__EXPERIMENT__REPS": "6"})
    report = run_doctor(config=cfg, role="dev", network=False)
    row = next(c for c in report.checks if c["name"] == "config.integrity")
    assert row["status"] == "warn"
    assert "reps=6" in row["summary"]


def test_platform_inference_check_passes_when_unused(config: Config, skip_browser) -> None:
    report = run_doctor(config=config, role="dev", network=False)
    row = next(c for c in report.checks if c["name"] == "secrets.platform_inference")
    assert row["status"] == "pass"
    assert row["details"]["values_logged"] is False


def test_compare_detects_chromium_and_config_drift() -> None:
    left = {
        "brl_version": "0.1.0",
        "host": {"python": "3.11.2"},
        "config": {
            "env_config_hash": "aaa111bbb222",
            "serving_config_hash": "ccc333ddd444",
            "phase": 1,
        },
        "checks": [
            {"name": "browser.chromium", "details": {"chromium_revision": "1200"}},
            {"name": "packages.pins", "details": {"versions": {"playwright": "1.57.0"}}},
        ],
    }
    same = json.loads(json.dumps(left))
    assert compare_reports(left, same)["comparable"] is True

    browser_drift = json.loads(json.dumps(left))
    browser_drift["checks"][0]["details"]["chromium_revision"] = "1208"
    result = compare_reports(left, browser_drift)
    assert result["comparable"] is False
    assert "browser.chromium_revision" in result["blocking"]

    config_drift = json.loads(json.dumps(left))
    config_drift["config"]["serving_config_hash"] = "zzz999yyy888"
    assert compare_reports(left, config_drift)["blocking"] == ["config.serving_config_hash"]

    assert "drift" in format_compare(result).lower()


def test_compare_treats_two_unmeasured_fields_as_unknown_not_drift() -> None:
    """A skipped browser check must not fabricate drift; it must be visible as unknown."""
    minimal = {"checks": []}
    result = compare_reports(minimal, minimal)
    rows = {row["field"]: row["verdict"] for row in result["rows"]}
    assert rows["browser.chromium_revision"] == "unknown"
    assert result["blocking"] == []
    assert {"browser.chromium_revision", "packages.playwright"} <= set(result["unverified"])
    assert result["comparable"] is False, (
        "unknown strict fields are not drift, but claiming comparability would be an "
        "unverified claim"
    )


def test_compare_flags_one_sided_measurement_as_missing() -> None:
    measured = {
        "brl_version": "0.1.0",
        "host": {"python": "3.11.2"},
        "config": {"env_config_hash": "a", "serving_config_hash": "b", "phase": 1},
        "checks": [{"name": "browser.launch", "details": {"chromium_revision": "1200"}}],
    }
    unmeasured = {
        "brl_version": "0.1.0",
        "host": {"python": "3.11.2"},
        "config": {"env_config_hash": "a", "serving_config_hash": "b", "phase": 1},
        "checks": [],
    }
    result = compare_reports(measured, unmeasured)
    assert "browser.chromium_revision" in result["blocking"]
    assert result["comparable"] is False


def test_load_report_rejects_garbage(tmp_path: Path) -> None:
    bad = tmp_path / "bad.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(ConfigError, match="not valid JSON"):
        load_report(bad)

    wrong = tmp_path / "wrong.json"
    wrong.write_text('{"hello": 1}', encoding="utf-8")
    with pytest.raises(ConfigError, match="doctor report"):
        load_report(wrong)

    with pytest.raises(ConfigError, match="not found"):
        load_report(tmp_path / "absent.json")


def test_report_written_to_file_by_cli_layer(tmp_path: Path, config: Config, skip_browser) -> None:
    report = run_doctor(config=config, role="dev", network=False)
    out = tmp_path / "doctor.json"
    out.write_text(report.as_json(), encoding="utf-8")
    reloaded = load_report(out)
    assert reloaded["summary"]["fail"] == report.summary["fail"]
    assert isinstance(out.read_text(), str)


# ------------------------------------------------------- measurements / next actions
# These two blocks exist because the experiment host is unreachable (ADR-0004): the report has to
# carry the numbers ADR-0002 needs and tell the operator what to do, in one paste.


def _gpu_check(total_mib: int | None, *, devices: list[dict[str, Any]] | None = None) -> Check:
    return Check(
        name="host.gpu",
        status="pass" if devices else "fail",
        blocking=True,
        summary="one device" if devices else "no NVIDIA device reported",
        details={"devices": devices or [], "total_mib": total_mib},
    )


def _base_checks(gpu: Check) -> list[Any]:
    return [
        Check(
            name="toolchain.packages",
            status="pass",
            details={"versions": {"playwright": "1.57.0", "httpx": "0.28.1"}},
        ),
        Check(
            name="toolchain.playwright_pin",
            status="pass",
            details={"revisions": {"chromium": "1200"}, "expected": "1200"},
        ),
        gpu,
        Check(name="host.memory", status="pass", details={"effective_available_mib": 30000.0}),
        Check(
            name="secrets.platform_inference",
            status="warn",
            details={
                "forbidden_env_names_present": ["LITELLM_PROXY_URL"],
                "OPENAI_MODEL_present": True,
                "values_logged": False,
            },
        ),
        Check(
            name="browser.launch",
            status="pass",
            details={"chromium_revision": "1200", "launch_ms": 812},
        ),
    ]


def _stub(config: Config, *checks: Check) -> Any:
    def builder(cfg: Config, **_kw: Any) -> Check:
        return checks.pop(0) if checks else Check(status="pass", summary="stub")

    return _named(builder)


def test_measurements_lift_the_adr_0002_numbers_out_of_the_checks(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    gpu = _gpu_check(24564, devices=[{"name": "NVIDIA GeForce RTX 4090", "memory.total": 24564}])
    checks = _base_checks(gpu)
    _patch_checks(monkeypatch, *[_stub(config, *checks)])
    # one builder per check: patch with a builder list matching the check count
    builders = []
    for check in checks:

        def make(c: Check = check) -> Any:
            def builder(cfg: Config, **_kw: Any) -> Check:
                return c

            return _named(builder)

        builders.append(make())
    _patch_checks(monkeypatch, *builders)

    report = run_doctor(config=config, role="run", network=False)
    measured = report.measurements
    assert measured["packages"] == {"playwright": "1.57.0", "httpx": "0.28.1"}
    assert measured["browser"]["chromium_revision"] == "1200"
    assert measured["browser"]["expected_chromium_revision"] == "1200"
    assert measured["browser"]["launch_ms"] == 812
    assert measured["gpu"]["present"] is True
    assert measured["gpu"]["devices"] == ["NVIDIA GeForce RTX 4090"]
    assert measured["memory_mib"] == 30000.0
    assert measured["platform_env"]["forbidden_present"] == ["LITELLM_PROXY_URL"]
    assert measured["assumptions"]["footprints_gib"]["~8B instruct"] == 10.0
    # 24 GiB * 0.85 = 20.9 GiB usable -> 8B and 12-14B fit, a 30B MoE does not
    tiers = {row["label"]: row for row in measured["suggested_model_tiers"]}
    assert tiers["~8B instruct"]["fits"] is True
    assert tiers["~12-14B instruct"]["fits"] is True
    assert tiers["~30B-A3B MoE instruct"]["fits"] is False
    # the blocks must survive the JSON round trip, since the report travels as JSON text
    payload = json.loads(report.as_json())
    assert payload["measurements"]["gpu"]["total_mib"] == 24564
    assert payload["next_actions"]


def test_a_gpuless_host_is_told_to_use_the_handover_protocol(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks = _base_checks(_gpu_check(None))
    builders = []
    for check in checks:

        def make(c: Check = check) -> Any:
            def builder(cfg: Config, **_kw: Any) -> Check:
                return c

            return _named(builder)

        builders.append(make())
    _patch_checks(monkeypatch, *builders)
    report = run_doctor(config=config, role="dev", network=False)
    assert report.measurements["gpu"]["present"] is False
    assert report.measurements["suggested_model_tiers"][0]["label"] == "none"
    joined = " ".join(report.next_actions)
    assert "bootstrap_run.sh" in joined
    assert "LITELLM_PROXY_URL" in joined, "the leaked var must be named, not described generically"
    assert report.exit_code == EXIT_OK or report.exit_code == EXIT_BLOCKING


def test_tiers_under_twelve_gib_reopen_the_scale_decision() -> None:
    tiers = doctor_module._model_tiers({"devices": [{"name": "tiny"}], "total_mib": 8192})
    assert not [row for row in tiers if row.get("fits")]
    assert tiers[-1]["label"] == "re-open D5"


def test_format_text_surfaces_candidates_and_actions(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    checks = _base_checks(_gpu_check(24564, devices=[{"name": "L20"}]))
    builders = []
    for check in checks:

        def make(c: Check = check) -> Any:
            def builder(cfg: Config, **_kw: Any) -> Check:
                return c

            return _named(builder)

        builders.append(make())
    _patch_checks(monkeypatch, *builders)
    text = format_text(run_doctor(config=config, role="run", network=False))
    assert "model candidates (ADR-0002" in text
    assert "next actions:" in text
