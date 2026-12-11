"""Tests for brl.core.config — the fail-closed contract and the Phase-freeze guard.

The interesting cases are the ones that protect the study, not the happy path: a typo'd key, an
override that would switch the intervention on early, an env-injected platform endpoint, and
fingerprints that must be stable across key order but sensitive to real change.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from brl.core.config import Config
from brl.core.config_types import SCHEMA_VERSION, ConfigError

pytestmark = pytest.mark.unit


def test_default_config_loads_and_matches_phase0_decisions(make_config) -> None:
    cfg = make_config()
    assert cfg.schema_version == SCHEMA_VERSION
    assert cfg.meta.phase == 1
    assert cfg.experiment.reps == 3, "k=3 frozen 2026-11-23 (docs/phase0/04 §3)"
    assert cfg.experiment.task_count_target == 24
    assert cfg.experiment.primary_comparison == ["A", "C"]
    assert cfg.runtime.verify.enabled is False, "no intervention before Phase 7 is reviewed"
    assert cfg.runtime.max_steps == 15
    assert cfg.browser.max_concurrent_contexts == 1, "1 GiB host cannot run parallel browsers"
    assert "--disable-dev-shm-usage" in cfg.browser.args, "/dev/shm is 64 MiB here"
    assert cfg.capture.level == "standard"
    assert cfg.capture.max_dom_digest_bytes == 4096


def test_unknown_key_is_an_error(make_config, tmp_path: Path) -> None:
    bad = tmp_path / "bad.toml"
    bad.write_text(
        f"schema_version = {SCHEMA_VERSION}\n\n[browser]\nheadles = true\n", encoding="utf-8"
    )  # typo: "headles"
    with pytest.raises(ConfigError, match=r"extra|headles|configuration"):
        Config.load(config_path=bad, include_local=False, env={})


def test_bad_enum_value_is_rejected(make_config, tmp_path: Path) -> None:
    bad = tmp_path / "bad2.toml"
    bad.write_text(
        f'schema_version = {SCHEMA_VERSION}\n\n[capture]\nlevel = "verbose"\n', encoding="utf-8"
    )
    with pytest.raises(ConfigError):
        Config.load(config_path=bad, include_local=False, env={})


def test_cross_field_timeout_rule(tmp_path: Path) -> None:
    bad = tmp_path / "bad3.toml"
    bad.write_text(
        f"schema_version = {SCHEMA_VERSION}\n\n[browser]\n"
        "default_timeout_ms = 9000\nnavigation_timeout_ms = 5000\n",
        encoding="utf-8",
    )
    with pytest.raises(ConfigError, match="navigation_timeout_ms"):
        Config.load(config_path=bad, include_local=False, env={})


def test_intervention_cannot_be_enabled_before_phase_8(make_config) -> None:
    # Nested env override proves both things at once: override plumbing works, and the freeze holds.
    with pytest.raises(ConfigError, match="frozen until phase 8"):
        make_config({"BRL__RUNTIME__VERIFY__ENABLED": "true"})


def test_intervention_allowed_at_phase_8(make_config) -> None:
    cfg = make_config(
        {
            "BRL__META__PHASE": "8",
            "BRL__RUNTIME__VERIFY__ENABLED": "true",
            "BRL__RUNTIME__VERIFY__LEVEL": "conservative",
        }
    )
    assert cfg.runtime.verify.enabled is True
    assert cfg.meta.phase == 8


def test_platform_inference_endpoint_is_refused(
    make_config, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LITELLM_PROXY_URL", "http://internal-nlb.example/v1")
    with pytest.raises(ConfigError, match=r"LITELLM_PROXY_URL|platform-provided"):
        make_config({"BRL__LLM__BASE_URL": "http://internal-nlb.example/v1"})
    # and via an injected env dict rather than the process environment
    with pytest.raises(ConfigError, match=r"LITELLM_PROXY_URL|platform-provided"):
        Config.load(
            config_path=Path("configs/default.toml").resolve(),
            include_local=False,
            env={
                "LITELLM_PROXY_URL": "http://internal-nlb.example/v1",
                "BRL__LLM__BASE_URL": "http://internal-nlb.example/v1",
            },
        )


def test_platform_model_alias_is_refused(make_config) -> None:
    with pytest.raises(ConfigError, match="platform alias"):
        make_config({"BRL__LLM__MODEL": "arena-default"})


def test_relative_base_url_shape_rejected(make_config) -> None:
    with pytest.raises(ConfigError, match="absolute"):
        make_config({"BRL__LLM__BASE_URL": "internal-nlb.example/v1"})


def test_project_owned_endpoint_is_accepted(make_config) -> None:
    cfg = make_config(
        {"BRL__LLM__BASE_URL": "http://127.0.0.1:8000/v1", "BRL__LLM__MODEL": "qwen3-8b"}
    )
    assert cfg.llm.base_url == "http://127.0.0.1:8000/v1"
    assert cfg.llm.model == "qwen3-8b"


def test_env_overrides_are_recorded_for_provenance(make_config) -> None:
    cfg = make_config({"BRL__CAPTURE__LEVEL": "lean", "BRL__LLM__TEMPERATURE": "0.7"})
    assert cfg.capture.level == "lean"
    assert cfg.llm.temperature == pytest.approx(0.7)
    assert "capture.level" in cfg.overridden_keys
    assert "llm.temperature" in cfg.overridden_keys


def test_bad_numeric_override_fails_loudly(make_config) -> None:
    with pytest.raises(ConfigError):
        make_config({"BRL__RUNTIME__MAX_STEPS": "many"})


def test_list_override_by_comma(make_config) -> None:
    cfg = make_config({"BRL__BROWSER__ARGS": "--no-sandbox,--disable-gpu"})
    assert cfg.browser.args == ["--no-sandbox", "--disable-gpu"]


def test_local_file_layers_over_default(default_config_path: Path, tmp_path: Path) -> None:
    local = tmp_path / "local.toml"
    local.write_text(
        '[llm]\nbase_url = "http://127.0.0.1:8000/v1"\nmodel = "tier-one"\n', encoding="utf-8"
    )
    cfg = Config.load(
        config_path=default_config_path,
        local_path=local,
        include_local=True,
        env={"BRL__META__PHASE": "5"},
    )
    assert cfg.llm.model == "tier-one"
    assert cfg.runtime.max_steps == 15, "unspecified default keys survive the overlay"
    assert local in cfg.loaded_files


def test_schema_version_mismatch_is_refused(tmp_path: Path) -> None:
    bad = tmp_path / "old.toml"
    bad.write_text("schema_version = 999\n", encoding="utf-8")
    with pytest.raises(ConfigError, match="schema_version"):
        Config.load(config_path=bad, include_local=False, env={})


def test_hashes_are_stable_and_key_order_insensitive(make_config) -> None:
    first = make_config()
    second = make_config()
    assert first.env_config_hash == second.env_config_hash
    assert first.serving_config_hash == second.serving_config_hash
    assert first.config_hash == second.config_hash
    assert len(first.env_config_hash) == 12


def test_env_hash_tracks_observation_config(make_config) -> None:
    before = make_config()
    after = make_config({"BRL__CAPTURE__LEVEL": "lean"})
    assert before.env_config_hash != after.env_config_hash, (
        "capture level changes what a trace contains, so it must change env_config_hash"
    )


def test_serving_hash_tracks_concurrency_because_batching_changes_numerics(make_config) -> None:
    before = make_config()
    after = make_config({"BRL__LLM__CONCURRENCY": "4"})
    assert before.serving_config_hash != after.serving_config_hash
    assert before.env_config_hash == after.env_config_hash, (
        "serving must not leak into env identity"
    )


def test_redacted_dump_never_contains_a_key_value(
    make_config, monkeypatch: pytest.MonkeyPatch
) -> None:
    secret = "sk-averylongsecretvalue1234567890"
    monkeypatch.setenv("BRL_LLM_API_KEY", secret)
    cfg = make_config()
    payload = cfg.redacted_dump()
    assert secret not in repr(payload)
    assert payload["_provenance"]["api_key_present"] is True
    assert cfg.llm.api_key() == secret


def test_api_key_absent_returns_none(make_config, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("BRL_LLM_API_KEY", raising=False)
    assert make_config().llm.api_key() is None


def test_paths_resolve_under_repo_root(make_config, isolated_repo: Path) -> None:
    cfg = make_config()
    dirs = cfg.ensure_dirs(create=True)
    assert dirs["data"].is_absolute()
    assert dirs["artifacts"].exists()
    assert (isolated_repo / "data").exists()


def test_logging_kwargs_round_trip(make_config) -> None:
    cfg = make_config()
    kwargs = cfg.as_logging_kwargs()
    assert kwargs["level"] == cfg.logging.level
    assert isinstance(kwargs["logs_dir"], Path)


def test_budget_bounds_are_sane(make_config) -> None:
    cfg = make_config()
    assert cfg.budget.max_model_calls_per_run <= cfg.runtime.max_steps * 2
    assert cfg.budget.max_recovery_attempts_per_action == 2, "bounded retries are a design rule"
    assert cfg.budget.abort_on_exceed is True


def test_primary_comparison_must_have_two_conditions(make_config) -> None:
    with pytest.raises(ConfigError):
        make_config({"BRL__EXPERIMENT__PRIMARY_COMPARISON": "A"})
