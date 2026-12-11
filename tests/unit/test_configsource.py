"""Tests for brl.core.configsource: layering and precedence, independently of the schema."""

from __future__ import annotations

from pathlib import Path

import pytest

from brl.core.config_types import ConfigError
from brl.core.configsource import (
    apply_env_overrides,
    coerce_env_value,
    deep_update,
    default_config_path,
    local_config_path,
    read_toml,
    repo_root,
    same_origin,
)

pytestmark = pytest.mark.unit


def test_deep_update_merges_nested_dicts_and_replaces_scalars() -> None:
    target = {"browser": {"headless": True, "args": ["a"]}, "keep": 1}
    deep_update(target, {"browser": {"args": ["b"]}, "new": {"x": 2}})
    assert target == {"browser": {"headless": True, "args": ["b"]}, "keep": 1, "new": {"x": 2}}


def test_deep_update_replaces_dict_with_scalar() -> None:
    target = {"a": {"b": 1}}
    deep_update(target, {"a": 5})
    assert target["a"] == 5


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("true", True),
        ("FALSE", False),
        ("null", None),
        ("none", None),
        ("--no-sandbox,--disable-gpu", ["--no-sandbox", "--disable-gpu"]),
        ("plain string", "plain string"),
        ("  spaced  ", "spaced"),
    ],
)
def test_coerce_env_value(raw: str, expected: object) -> None:
    assert coerce_env_value(raw) == expected


def test_env_override_nested_and_logged() -> None:
    data = {"browser": {"headless": True}, "runtime": {"verify": {"enabled": False}}}
    log: list[str] = []
    apply_env_overrides(
        data,
        {"BRL__BROWSER__HEADLESS": "false", "BRL__RUNTIME__VERIFY__ENABLED": "true"},
        log,
    )
    assert data["browser"]["headless"] is False
    assert data["runtime"]["verify"]["enabled"] is True
    assert sorted(log) == ["browser.headless", "runtime.verify.enabled"]


def test_env_override_creates_missing_section() -> None:
    data: dict[str, object] = {}
    apply_env_overrides(data, {"BRL__NEWSECTION__KEY": "value"}, [])
    assert data == {"newsection": {"key": "value"}}


def test_non_brl_env_vars_ignored() -> None:
    data = {"browser": {"headless": True}}
    apply_env_overrides(data, {"PATH": "/bin", "BRL__": "x", "BRL__BROWSER": "x"}, [])
    assert data == {"browser": {"headless": True}}


def test_deterministic_iteration_order_is_stable() -> None:
    data: dict[str, object] = {}
    log_a: list[str] = []
    log_b: list[str] = []
    env = {"BRL__LLM__MODEL": "m2", "BRL__LLM__TEMPERATURE": "0.5"}
    apply_env_overrides(data, env, log_a)
    apply_env_overrides({}, dict(reversed(list(env.items()))), log_b)
    assert log_a == log_b == ["llm.model", "llm.temperature"]


def test_read_toml_reports_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not found"):
        read_toml(tmp_path / "nope.toml")


def test_read_toml_reports_syntax_error(tmp_path: Path) -> None:
    broken = tmp_path / "broken.toml"
    broken.write_text("[section\nunclosed", encoding="utf-8")
    with pytest.raises(ConfigError, match="TOML syntax error"):
        read_toml(broken)


def test_repo_root_prefers_env_override(tmp_path: Path) -> None:
    assert repo_root({"BRL_REPO_ROOT": str(tmp_path)}) == tmp_path.resolve()


def test_config_path_helpers(tmp_path: Path) -> None:
    env = {"BRL_CONFIG": "/tmp/elsewhere.toml", "BRL_CONFIG_LOCAL": "/tmp/local.toml"}
    assert default_config_path(env) == Path("/tmp/elsewhere.toml")
    assert local_config_path(env) == Path("/tmp/local.toml")


@pytest.mark.parametrize(
    ("left", "right", "expected"),
    [
        ("http://host:8000/v1", "http://host:8000/v1/chat/completions", True),
        ("http://host:8000/v1", "http://other:8000/v1", False),
        ("https://host/v1", "http://host/v1", False),
        ("", "http://host/v1", False),
    ],
)
def test_same_origin(left: str, right: str, expected: bool) -> None:
    assert same_origin(left, right) is expected
