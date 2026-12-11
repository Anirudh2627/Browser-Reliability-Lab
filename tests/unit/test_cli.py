"""Tests for the CLI surface. Doctor's JSON is a handover contract, so its shape is tested here."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from brl.cli import build_parser, main
from brl.core.doctor import EXIT_CONFIG

pytestmark = pytest.mark.unit


def test_parser_accepts_documented_flags() -> None:
    parser = build_parser()
    args = parser.parse_args(["doctor", "--role", "run", "--probe-llm"])
    assert args.command == "doctor" and args.role == "run" and args.probe_llm is True


def test_version_flag(capsys: pytest.CapFixture) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--version"])
    assert exit_info.value.code == 0
    assert "brl 0.1.0" in capsys.readouterr().out


def test_config_hashes_output_is_parseable(capsys, default_config_path: Path) -> None:
    assert main(["--config", str(default_config_path), "config", "hashes"]) == 0
    out = capsys.readouterr().out
    assert "config_hash" in out and "env_config_hash" in out and "serving_config_hash" in out
    assert "reps               3" in out
    assert "verify.enabled     False" in out


def test_config_show_json_has_no_secrets(
    capsys, default_config_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("BRL_LLM_API_KEY", "sk-clitestsecretvalue1234567890")
    assert main(["--config", str(default_config_path), "config", "show", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert "sk-clitestsecretvalue1234567890" not in json.dumps(payload)
    assert payload["_provenance"]["api_key_present"] is True


def test_invalid_config_exits_with_config_error(capsys, tmp_path: Path) -> None:
    broken = tmp_path / "broken.toml"
    broken.write_text("schema_version = 42\n", encoding="utf-8")
    assert main(["--config", str(broken), "config", "hashes"]) == EXIT_CONFIG
    assert "config error" in capsys.readouterr().err


def test_doctor_json_is_a_valid_report(
    capsys, default_config_path: Path, monkeypatch, skip_browser
) -> None:
    monkeypatch.setenv("BRL_CONFIG", str(default_config_path))
    assert main(["doctor", "--no-network", "--role", "dev", "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["schema_version"] == 1
    assert report["role"] == "dev"
    assert {c["name"] for c in report["checks"]} >= {"toolchain.python", "config.integrity"}


def test_doctor_text_mode_and_out_file(
    tmp_path: Path, default_config_path: Path, monkeypatch, skip_browser, capsys
) -> None:
    out = tmp_path / "doctor.json"
    code = main(
        [
            "--config",
            str(default_config_path),
            "doctor",
            "--no-network",
            "--role",
            "dev",
            "--out",
            str(out),
        ]
    )
    assert code in (0, 10)
    written = json.loads(out.read_text(encoding="utf-8"))
    assert written["summary"]["pass"] >= 5
    assert "BRL doctor" in capsys.readouterr().out


def test_doctor_exit_zero_flag_overrides_blocking(
    tmp_path: Path, default_config_path: Path, monkeypatch, skip_browser
) -> None:
    monkeypatch.setenv("BRL_REPO_ROOT", str(tmp_path))  # no design docs there => warnings only
    code = main(
        [
            "--config",
            str(default_config_path),
            "doctor",
            "--no-network",
            "--role",
            "run",
            "--exit-zero",
        ]
    )
    assert code == 0


def test_compare_detects_drift_and_fails(
    tmp_path: Path, default_config_path: Path, monkeypatch, skip_browser, capsys
) -> None:
    monkeypatch.setenv("BRL_REPO_ROOT", str(Path.cwd()))
    other = {
        "schema_version": 1,
        "brl_version": "0.1.0",
        "host": {"python": "3.11.2"},
        "config": {
            "env_config_hash": "deadbeef0000",
            "serving_config_hash": "cafebabe0000",
            "phase": 1,
        },
        "checks": [
            {"name": "browser.chromium", "details": {"chromium_revision": "1255"}},
            {"name": "packages.pins", "details": {"versions": {"playwright": "1.65.2"}}},
        ],
    }
    path = tmp_path / "remote.json"
    path.write_text(json.dumps(other), encoding="utf-8")
    code = main(
        ["--config", str(default_config_path), "doctor", "--no-network", "--compare", str(path)]
    )
    assert code == EXIT_CONFIG
    printed = capsys.readouterr().out
    assert "DRIFT" in printed
    assert "comparable: False" in printed


def test_compare_json_mode(
    tmp_path: Path, default_config_path: Path, monkeypatch, skip_browser, capsys
) -> None:
    same_report = tmp_path / "same.json"
    main(["--config", str(default_config_path), "doctor", "--no-network", "--json"])
    produced = json.loads(capsys.readouterr().out)
    same_report.write_text(json.dumps(produced), encoding="utf-8")
    assert (
        main(
            [
                "--config",
                str(default_config_path),
                "doctor",
                "--no-network",
                "--compare",
                str(same_report),
                "--json",
            ]
        )
        == 0
    )
    assert json.loads(capsys.readouterr().out)["comparable"] is True


def test_missing_compare_report_is_a_config_error(
    tmp_path: Path, default_config_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("BRL_REPO_ROOT", str(Path.cwd()))
    assert (
        main(
            [
                "--config",
                str(default_config_path),
                "doctor",
                "--compare",
                str(tmp_path / "absent.json"),
            ]
        )
        == EXIT_CONFIG
    )


def test_local_config_can_be_disabled(
    tmp_path: Path, default_config_path: Path, monkeypatch, capsys
) -> None:
    """`--local-config ''` must ignore an overlay, including one named by BRL_CONFIG_LOCAL."""
    sneaky = tmp_path / "sneaky.toml"
    sneaky.write_text("[meta]\nphase = 5\n[experiment]\nreps = 9\n", encoding="utf-8")
    monkeypatch.setenv("BRL_CONFIG_LOCAL", str(sneaky))
    assert (
        main(["--config", str(default_config_path), "--no-local-config", "config", "hashes"]) == 0
    )
    out = capsys.readouterr().out
    assert "phase              1" in out and "reps               3" in out
    # ...and the same overlay IS applied when not disabled
    assert (
        main(
            [
                "--config",
                str(default_config_path),
                "--local-config",
                str(sneaky),
                "config",
                "hashes",
            ]
        )
        == 0
    )
    assert "phase              5" in capsys.readouterr().out


def test_unknown_subcommand_is_rejected(capsys) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["nope"])
    assert exit_info.value.code == 2
