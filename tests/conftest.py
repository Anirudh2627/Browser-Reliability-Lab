"""Shared fixtures.

Two principles that matter for a measurement project:
* tests never depend on the developer's ambient environment (BRL__* overrides and platform
  inference vars are scrubbed unless a test asks for them explicitly);
* tests never touch the network or a paid endpoint. `network`-marked tests are excluded by
  pytest config; the LLM probe is exercised against a fake httpx client.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG = REPO_ROOT / "configs" / "default.toml"
FORBIDDEN_ENV = ("LITELLM_PROXY_URL", "DASHSCOPE_API_BASE", "OPENAI_MODEL")


def _scrubbed_env(extra: dict[str, str] | None = None) -> dict[str, str]:
    """A copy of os.environ without BRL__ overrides, platform inference vars, or repo pins."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("BRL__")
        and key not in FORBIDDEN_ENV
        and key not in {"BRL_REPO_ROOT", "BRL_CONFIG", "BRL_CONFIG_LOCAL", "BRL_LLM_API_KEY"}
    }
    env.update(extra or {})
    return env


@pytest.fixture
def clean_env() -> dict[str, str]:
    return _scrubbed_env()


@pytest.fixture
def default_config_path() -> Path:
    assert DEFAULT_CONFIG.exists(), f"missing committed default config: {DEFAULT_CONFIG}"
    return DEFAULT_CONFIG


@pytest.fixture
def make_config(default_config_path: Path):
    """Loader bound to the repo's committed default config + a caller-supplied env."""

    def _load(env: dict[str, str] | None = None, *, local_path: Path | None = None):
        from brl.core.config import Config

        return Config.load(
            config_path=default_config_path,
            local_path=local_path,
            include_local=local_path is not None,
            env=_scrubbed_env(env),
        )

    return _load


@pytest.fixture
def isolated_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """Point repo resolution and all data paths at a tmp tree (no writes into the workspace)."""
    (tmp_path / "pyproject.toml").write_text("[project]\nname = 'fake'\n", encoding="utf-8")
    (tmp_path / "configs").mkdir()
    monkeypatch.setenv("BRL_REPO_ROOT", str(tmp_path))
    yield tmp_path


@pytest.fixture
def skip_browser(monkeypatch: pytest.MonkeyPatch) -> None:
    """Doctor's launch check honours this flag; unit tests must not spawn Chromium."""
    monkeypatch.setenv("BRL_DOCTOR_SKIP_BROWSER", "1")


@pytest.fixture
def no_forbidden_platform_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in FORBIDDEN_ENV:
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def fake_response():
    """Expose the fake transport types via fixtures rather than `import conftest` (import-mode
    dependent, and silent breakage is the last thing a test suite needs)."""
    return FakeResponse, FakeClient


@pytest.fixture
def stub_http_client(monkeypatch: pytest.MonkeyPatch):
    """Replace llmprobe's httpx client with a scripted fake. No sockets, ever."""
    from brl.core import llmprobe

    def _install(responses: dict[str, FakeResponse | Exception]) -> FakeClient:
        client = FakeClient(responses)
        monkeypatch.setattr(llmprobe, "_client", lambda timeout_s, api_key, base_url: client)
        return client

    return _install


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        payload: Any = None,
        headers: dict | None = None,
        text: str = "",
    ) -> None:
        self.status_code = status_code
        self._payload = payload if payload is not None else {}
        self.headers = headers or {}
        self.text = text

    def json(self) -> Any:
        return self._payload


class FakeClient:
    """Minimal stand-in for httpx.Client: scripted responses per path, no sockets."""

    def __init__(self, responses: dict[str, FakeResponse | Exception]) -> None:
        self.responses = responses
        self.calls: list[tuple[str, str]] = []
        self.closed = False

    def __enter__(self) -> FakeClient:
        return self

    def __exit__(self, *exc: object) -> bool:
        self.closed = True
        return False

    def _reply(self, method: str, path: str):
        self.calls.append((method, path))
        key = f"{method} {path}"
        if key not in self.responses:
            raise AssertionError(f"unexpected request {key!r}; scripted: {sorted(self.responses)}")
        reply = self.responses[key]
        if isinstance(reply, Exception):
            raise reply
        return reply

    def get(self, path: str) -> FakeResponse:
        return self._reply("GET", path)

    def post(self, path: str, json: dict | None = None) -> FakeResponse:
        return self._reply("POST", path)
