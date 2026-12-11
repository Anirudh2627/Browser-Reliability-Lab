"""Typed, fail-closed configuration (design doc §5: one resolver, explicit paths, versioned).

Deliberate deviations from the Phase-0 text, justified in docs/dev/conventions.md:
  * format is TOML, not YAML — ``tomllib`` is stdlib, which removes the pyyaml dependency;
  * no typer/click — argparse is stdlib and the CLI is a handful of subcommands.

Principles that are *not* negotiable:
  * unknown keys are an error (``extra="forbid"``): silent config drift is the classic way an
    experiment stops matching its own pre-registration;
  * secrets are never stored here — only the *name* of the env var holding them;
  * the platform's own inference route (``LITELLM_PROXY_URL`` / ``DASHSCOPE_API_BASE`` /
    ``OPENAI_MODEL=arena-default``) is refused explicitly (Phase 0 decision D1);
  * ``runtime.verify.enabled`` cannot be true while ``meta.phase`` is below
    ``verify.frozen_until_phase`` — "no intervention before the Phase 7 analysis" is
    machine-checked, not merely promised.

Layering itself lives in :mod:`brl.core.configsource`.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from brl.core.config_types import CAPTURE_LEVELS, SCHEMA_VERSION, SCREENSHOT_TRIGGERS, ConfigError
from brl.core.configsource import (
    apply_env_overrides,
    deep_update,
    default_config_path,
    local_config_path,
    read_toml,
    repo_root,
    same_origin,
)
from brl.core.hashing import fingerprint

VerifyLevel = Literal["off", "conservative", "aggressive"]


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class Meta(_Base):
    design_ref: str = "docs/phase0/01-research-design.md"
    phase: int = 1  # which project phase the repo is in; gates the intervention freeze

    @field_validator("phase")
    @classmethod
    def _phase_range(cls, value: int) -> int:
        if not 0 <= value <= 11:
            raise ValueError("meta.phase must be within 0..11")
        return value


class Paths(_Base):
    data_dir: Path = Path("data")
    artifacts_dir: Path = Path("data/artifacts")
    logs_dir: Path = Path("data/logs")
    exports_dir: Path = Path("data/exports")


class Logging(_Base):
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    console: bool = True
    jsonl: bool = True
    jsonl_filename: str = "brl.jsonl"


class Browser(_Base):
    headless: bool = True
    channel: str = ""
    executable_path: str = ""
    args: list[str] = Field(default_factory=list)
    viewport_width: int = Field(default=1280, ge=320, le=3840)
    viewport_height: int = Field(default=900, ge=320, le=2160)
    default_timeout_ms: int = Field(default=8000, ge=100, le=120_000)
    navigation_timeout_ms: int = Field(default=15000, ge=100, le=300_000)
    max_concurrent_contexts: int = Field(default=1, ge=1, le=4)

    @model_validator(mode="after")
    def _nav_not_shorter_than_default(self) -> Self:
        if self.navigation_timeout_ms < self.default_timeout_ms:
            raise ValueError("navigation_timeout_ms must be >= default_timeout_ms")
        return self


class Capture(_Base):
    level: str = "standard"
    max_dom_digest_bytes: int = Field(default=4096, ge=256, le=65536)
    max_dom_full_bytes: int = Field(default=262_144, ge=1024, le=8_388_608)
    max_screenshot_bytes: int = Field(default=1_500_000, ge=10_240, le=16_777_216)
    screenshot_format: Literal["png", "jpeg"] = "png"
    screenshot_quality: int = Field(default=80, ge=1, le=100)
    store_screenshot_on: list[str] = Field(default_factory=list)
    redact_artifacts: bool = True

    @field_validator("level")
    @classmethod
    def _known_level(cls, value: str) -> str:
        if value not in CAPTURE_LEVELS:
            raise ValueError(f"capture.level must be one of {CAPTURE_LEVELS}")
        return value

    @field_validator("store_screenshot_on")
    @classmethod
    def _known_triggers(cls, value: list[str]) -> list[str]:
        unknown = sorted(set(value) - set(SCREENSHOT_TRIGGERS))
        if unknown:
            raise ValueError(f"capture.store_screenshot_on has unknown triggers: {unknown}")
        return value


class Verify(_Base):
    enabled: bool = False
    level: VerifyLevel = "conservative"
    frozen_until_phase: int = Field(default=8, ge=1, le=11)


class Runtime(_Base):
    max_steps: int = Field(default=15, ge=1, le=100)
    action_timeout_ms: int = Field(default=10_000, ge=100, le=120_000)
    step_settle_ms: int = Field(default=350, ge=0, le=10_000)
    min_action_interval_ms: int = Field(default=350, ge=0, le=10_000)
    navigation_settle_ms: int = Field(default=800, ge=0, le=20_000)
    loop_window: int = Field(default=4, ge=2, le=20)
    loop_repeat_threshold: int = Field(default=2, ge=2, le=10)
    wall_clock_cap_ms: int = Field(default=60_000, ge=1000, le=3_600_000)
    stop_on_timeout: bool = True
    verify: Verify = Field(default_factory=Verify)

    @model_validator(mode="after")
    def _loop_window_allows_repeat(self) -> Self:
        if self.loop_window < self.loop_repeat_threshold:
            raise ValueError("loop_window must be >= loop_repeat_threshold")
        return self


class LLM(_Base):
    base_url: str = ""
    model: str = ""
    api_key_env: str = "BRL_LLM_API_KEY"
    temperature: float = Field(default=0.0, ge=0.0, le=2.0)
    top_p: float = Field(default=1.0, ge=0.0, le=1.0)
    max_tokens: int = Field(default=512, ge=16, le=32768)
    seed: int | None = 1234
    timeout_s: float = Field(default=60.0, gt=0, le=600)
    max_retries: int = Field(default=2, ge=0, le=10)
    concurrency: int = Field(default=1, ge=1, le=16)
    system_prompt_version: str = "unset"
    forbidden_base_url_envs: list[str] = Field(
        default_factory=lambda: ["LITELLM_PROXY_URL", "DASHSCOPE_API_BASE"]
    )
    forbidden_model_values: list[str] = Field(default_factory=lambda: ["arena-default"])

    @model_validator(mode="after")
    def _no_platform_inference_route(self) -> Self:
        self.ensure_project_owned_endpoint(os.environ)
        return self

    def ensure_project_owned_endpoint(self, env: dict[str, str]) -> None:
        """Refuse the sandbox's own assistant endpoint (Phase 0 decision D1).

        Two ways to borrow it by accident: copy the value into the config, or leave the client
        to fall back to a platform env var. Both are checked at config time so the refusal is a
        property of configuration, not of one call site.

        Takes the environment explicitly: ``Config.load`` validates against the env dict it was
        handed, so tests (and a future runner with an injected environment) exercise the real
        guard instead of a global-os.environ approximation.
        """
        base = self.base_url.strip()
        for env_name in self.forbidden_base_url_envs:
            forbidden = (env.get(env_name) or "").strip()
            if not (base and forbidden):
                continue
            if same_origin(forbidden, base) or base.startswith(forbidden.rstrip("/")):
                raise ValueError(
                    f"llm.base_url resolves to the platform-provided {env_name}. Experiments "
                    "must use a project-owned endpoint (Phase 0 D1): serve the model yourself "
                    "or configure an explicit API endpoint in configs/local.toml."
                )
        if self.model.strip() and self.model.strip() in {
            m.strip() for m in self.forbidden_model_values
        }:
            raise ValueError(
                f"llm.model={self.model!r} is a platform alias, not a verifiable model identity. "
                "Pin an exact model id (ADR-0002) before running experiments."
            )

    @field_validator("base_url")
    @classmethod
    def _url_shape(cls, value: str) -> str:
        text = value.strip()
        if text and not text.startswith(("http://", "https://", "unix://")):
            raise ValueError("llm.base_url must be an absolute http(s):// URL (or empty)")
        return text.rstrip("/")

    def api_key(self) -> str | None:
        """Read the key from the named env var. ``EMPTY`` means "this server ignores auth"."""
        if not self.api_key_env:
            return None
        value = os.environ.get(self.api_key_env)
        if value in (None, ""):
            return None
        return "EMPTY" if value == "EMPTY" else value


class Budget(_Base):
    pilot_usd: float = Field(default=5.0, ge=0)
    main_usd: float = Field(default=40.0, ge=0)
    max_tokens_per_run: int = Field(default=80_000, ge=1000)
    max_model_calls_per_run: int = Field(default=20, ge=1, le=200)
    max_recovery_attempts_per_action: int = Field(default=2, ge=0, le=5)
    max_replan_requests_per_run: int = Field(default=3, ge=0, le=20)
    abort_on_exceed: bool = True


class Experiment(_Base):
    conditions: list[str] = Field(default_factory=lambda: ["A", "B", "C"])
    primary_comparison: list[str] = Field(default_factory=lambda: ["A", "C"])
    task_count_target: int = Field(default=24, ge=1, le=500)
    reps: int = Field(default=3, ge=1, le=20)
    temperature_main: float = Field(default=0.0, ge=0.0, le=2.0)
    seed_rng: int = 20_261_123

    @model_validator(mode="after")
    def _primary_subset_of_conditions(self) -> Self:
        if not set(self.primary_comparison) <= set(self.conditions):
            raise ValueError("experiment.primary_comparison must be a subset of .conditions")
        if len(self.primary_comparison) != 2:
            raise ValueError("primary_comparison must name exactly two conditions")
        return self


class Config(_Base):
    schema_version: int = SCHEMA_VERSION
    meta: Meta = Field(default_factory=Meta)
    paths: Paths = Field(default_factory=Paths)
    logging: Logging = Field(default_factory=Logging)
    browser: Browser = Field(default_factory=Browser)
    capture: Capture = Field(default_factory=Capture)
    runtime: Runtime = Field(default_factory=Runtime)
    llm: LLM = Field(default_factory=LLM)
    budget: Budget = Field(default_factory=Budget)
    experiment: Experiment = Field(default_factory=Experiment)

    # Provenance, populated by load(). Excluded from fingerprints: absolute paths differ per
    # machine, so including them would make every env_config_hash look like drift.
    loaded_files: list[Path] = Field(default_factory=list)
    overridden_keys: list[str] = Field(default_factory=list)

    @field_validator("schema_version")
    @classmethod
    def _version_supported(cls, value: int) -> int:
        if value != SCHEMA_VERSION:
            raise ValueError(
                f"config schema_version={value} is not supported (expected {SCHEMA_VERSION}); "
                "see docs/adr/ for the migration note"
            )
        return value

    @model_validator(mode="after")
    def _intervention_freeze(self) -> Self:
        """Enforce "do not build AVR before the Phase 7 analysis is reviewed"."""
        verify = self.runtime.verify
        if verify.enabled and self.meta.phase < verify.frozen_until_phase:
            raise ValueError(
                f"runtime.verify.enabled=true is refused at meta.phase={self.meta.phase}: the "
                f"reliability layer is frozen until phase {verify.frozen_until_phase} "
                "(project rule; docs/phase0/01-research-design.md §5.4)."
            )
        return self

    # ------------------------------------------------------------------ loading

    @classmethod
    def load(
        cls,
        *,
        config_path: Path | str | None = None,
        local_path: Path | str | None = None,
        include_local: bool = True,
        env: dict[str, str] | None = None,
    ) -> Config:
        """Merge default file < local file < ``BRL__*`` env overrides, then validate."""
        environ = dict(os.environ if env is None else env)
        defaults = Path(config_path) if config_path else default_config_path(environ)
        if not defaults.exists():
            raise ConfigError(f"default config not found: {defaults}")

        data = read_toml(defaults)
        files = [defaults]

        if include_local:
            local = Path(local_path) if local_path else local_config_path(environ)
            if local and local.is_file():
                deep_update(data, read_toml(local))
                files.append(local)

        overridden: list[str] = []
        apply_env_overrides(data, environ, overridden)

        try:
            cfg = cls.model_validate(data)
            # Re-run the endpoint guard against the *effective* env, which may differ from the
            # process environment when a caller injects one.
            cfg.llm.ensure_project_owned_endpoint(environ)
        except Exception as exc:  # ValidationError -> one clear project error type
            raise ConfigError(f"invalid configuration: {exc}") from exc
        cfg.loaded_files = files
        cfg.overridden_keys = overridden
        return cfg

    # -------------------------------------------------------------- fingerprints

    def section_dict(self, name: str) -> dict[str, Any]:
        return getattr(self, name).model_dump(mode="json")

    def fingerprint_for(self, *names: str) -> str:
        """Short, key-order-insensitive hash of the named sections (the ``*_config_hash`` fields)."""
        return fingerprint({name: self.section_dict(name) for name in names})

    @property
    def env_config_hash(self) -> str:
        """Environment/observation identity: browser + capture + runtime."""
        return self.fingerprint_for("browser", "capture", "runtime")

    @property
    def serving_config_hash(self) -> str:
        """Model/serving identity, including concurrency (batching changes numerics)."""
        return self.fingerprint_for("llm", "budget", "experiment")

    @property
    def config_hash(self) -> str:
        return self.fingerprint_for(
            "meta",
            "paths",
            "logging",
            "browser",
            "capture",
            "runtime",
            "llm",
            "budget",
            "experiment",
        )

    def redacted_dump(self) -> dict[str, Any]:
        """JSON-ready view for logs and run records; never contains a credential value."""
        payload = self.model_dump(mode="json", exclude={"loaded_files", "overridden_keys"})
        payload["_provenance"] = {
            "loaded_files": [p.as_posix() for p in self.loaded_files],
            "overridden_keys": list(self.overridden_keys),
            "api_key_present": self.llm.api_key() is not None,
        }
        return payload

    # ---------------------------------------------------------------------- paths

    def abs_path(self, value: Path | str) -> Path:
        path = Path(value)
        return path if path.is_absolute() else (repo_root() / path).resolve()

    def ensure_dirs(self, *, create: bool = True) -> dict[str, Path]:
        resolved = {
            "data": self.abs_path(self.paths.data_dir),
            "artifacts": self.abs_path(self.paths.artifacts_dir),
            "logs": self.abs_path(self.paths.logs_dir),
            "exports": self.abs_path(self.paths.exports_dir),
        }
        if create:
            for path in resolved.values():
                path.mkdir(parents=True, exist_ok=True)
        return resolved

    def as_logging_kwargs(self) -> dict[str, Any]:
        return {
            "level": self.logging.level,
            "console": self.logging.console,
            "jsonl": self.logging.jsonl,
            "logs_dir": self.abs_path(self.paths.logs_dir),
            "jsonl_filename": self.logging.jsonl_filename,
        }


__all__ = [
    "LLM",
    "Browser",
    "Budget",
    "Capture",
    "Config",
    "ConfigError",
    "Experiment",
    "Logging",
    "Meta",
    "Paths",
    "Runtime",
    "Verify",
    "default_config_path",
    "local_config_path",
    "repo_root",
]
