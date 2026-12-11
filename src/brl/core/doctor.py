"""Doctor: one pasteable report about a machine we may never be able to log into.

Phase 0 §11 turned "experiments run on a machine the assistant cannot touch" into a design
constraint. This module is the answer to it: it measures host capabilities, the pinned browser,
the config, and (optionally) the model endpoint, and emits a single JSON object that a
collaborator can paste back. Nothing here writes to the database or contacts a benchmark site;
it is read-only apart from a temporary screenshot file.

Exit codes (documented so CI-free scripts can branch on them):
    0  everything passed or only non-blocking warnings
    10 at least one blocking failure
    20 configuration invalid (fail closed — nothing else was attempted)
    30 doctor itself crashed
"""

from __future__ import annotations

import datetime as dt
import json
import os
import platform
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from brl import __version__
from brl.core import browsercheck
from brl.core.config import Config
from brl.core.config_types import ConfigError
from brl.core.doctor_checks import ROLES, build_checks
from brl.core.doctor_types import Check

EXIT_OK = 0
EXIT_BLOCKING = 10
EXIT_CONFIG = 20
EXIT_INTERNAL = 30
REPORT_SCHEMA = 1
_PASTE_INSTRUCTION = (
    "Paste the JSON above back to your collaborator (file: doctor.json). No secrets are included: "
    "credential values are redacted by brl.core.redact."
)


@dataclass
class DoctorReport:
    schema_version: int
    generated_at: str
    brl_version: str
    role: str
    exit_code: int
    summary: dict[str, Any]
    host: dict[str, Any]
    config: dict[str, Any]
    checks: list[dict[str, Any]]
    note: str
    # measurements/next_actions exist so one pasteable report is enough to finish ADR-0002 and to
    # tell a remote operator what to do; both are derived from the checks, never measured twice.
    measurements: dict[str, Any] = field(default_factory=dict)
    next_actions: list[str] = field(default_factory=list)

    def as_json(self, *, indent: int | None = 2) -> str:
        return json.dumps(asdict(self), indent=indent, sort_keys=False, default=str)


def resolve_role(config: Config, requested: str = "auto") -> str:
    """``run`` (an experiment host: GPU/browser/endpoint expected) vs ``dev`` (this sandbox)."""
    if requested not in ROLES:
        raise ConfigError(f"--role must be one of {ROLES}, got {requested!r}")
    if requested != "auto":
        return requested
    return "run" if (config.llm.base_url or config.meta.phase >= 5) else "dev"


def run_doctor(
    *,
    config: Config,
    role: str = "auto",
    network: bool = True,
    probe_llm: bool = False,
    artifact_dir: Path | None = None,
) -> DoctorReport:
    """Execute all checks and build the report. Exceptions inside a check become ``fail`` rows."""
    resolved_role = resolve_role(config, role)
    checks: list[Check] = []
    for builder in build_checks(resolved_role):
        try:
            result = builder(config, network=network, probe_llm=probe_llm, role=resolved_role)
            if not result.name:
                result.name = getattr(builder, "check_name", "unnamed_check")
            checks.append(result)
        except Exception as exc:
            checks.append(
                Check(
                    name=getattr(builder, "check_name", "unknown_check"),
                    status="fail",
                    # A crashing check is a doctor bug and must be loud, not silently ignored.
                    blocking=True,
                    summary=f"check raised {type(exc).__name__}: {exc}",
                    hint="this is a doctor bug; report it, the rest of the report is still valid",
                )
            )

    summary = {
        "pass": sum(1 for c in checks if c.status == "pass"),
        "warn": sum(1 for c in checks if c.status == "warn"),
        "fail": sum(1 for c in checks if c.status == "fail"),
        "skip": sum(1 for c in checks if c.status == "skip"),
        "blocking_failures": [c.name for c in checks if c.status == "fail" and c.blocking],
        "non_blocking_issues": [c.name for c in checks if c.status in ("warn", "fail")],
    }
    exit_code = EXIT_BLOCKING if summary["blocking_failures"] else EXIT_OK

    host = {
        "hostname": platform.node(),
        "system": platform.system(),
        "python": platform.python_version(),
    }
    config_view = {
        "loaded_files": [p.as_posix() for p in config.loaded_files],
        "overridden_keys": config.overridden_keys,
        "phase": config.meta.phase,
        "config_hash": config.config_hash,
        "env_config_hash": config.env_config_hash,
        "serving_config_hash": config.serving_config_hash,
        "verify_enabled": config.runtime.verify.enabled,
        "llm_configured": bool(config.llm.base_url),
        "llm_model": config.llm.model or None,
        "capture_level": config.capture.level,
        "artifact_dir_probe": (
            artifact_dir or config.abs_path(config.paths.artifacts_dir)
        ).as_posix(),
    }

    return DoctorReport(
        schema_version=REPORT_SCHEMA,
        generated_at=dt.datetime.now(dt.UTC).isoformat(timespec="seconds"),
        brl_version=__version__,
        role=resolved_role,
        exit_code=exit_code,
        summary=summary,
        host=host,
        config=config_view,
        checks=[c.as_dict() for c in checks],
        note=_PASTE_INSTRUCTION,
        measurements=_measurements(checks, os.environ, resolved_role),
        next_actions=_next_actions(checks, resolved_role),
    )


def _details(checks: list[Check], name: str) -> dict[str, Any]:
    for check in checks:
        if check.name == name:
            return check.details or {}
    return {}


# Rough single-stream footprints at 8k context (weights + KV + activation headroom), in GiB.
# Estimates, not vendor claims: they only narrow the candidate list, and ADR-0002 records that the
# final choice was confirmed by llm.throughput on the real host.
_MODEL_FOOTPRINTS: tuple[tuple[str, float, str], ...] = (
    ("~8B instruct", 10.0, "main grid candidate (Tier 1)"),
    ("~12-14B instruct", 16.0, "transfer slice candidate"),
    ("~30B-A3B MoE instruct", 34.0, "capability ceiling slice (Tier 2)"),
)
_VRAM_USABLE_FRACTION = 0.85  # leave room for the browser, the runtime and KV growth


def _model_tiers(gpu: dict[str, Any]) -> list[dict[str, Any]]:
    """Apply the ADR-0002 selection rule to the measured VRAM, with the arithmetic visible."""
    if not gpu.get("devices"):
        return [
            {
                "label": "none",
                "fits": False,
                "reason": "no CUDA device measured; ADR-0002 stays open and D1 option A/C "
                "(external endpoint / cloud box) is the fallback",
            }
        ]
    total_mib = gpu.get("total_mib") or 0
    usable_gib = total_mib / 1024 * _VRAM_USABLE_FRACTION
    out = [
        {
            "label": label,
            "estimated_gib": gib,
            "fits": gib <= usable_gib,
            "usable_gib": round(usable_gib, 1),
            "note": note,
        }
        for label, gib, note in _MODEL_FOOTPRINTS
    ]
    if not any(row["fits"] for row in out):
        out.append(
            {
                "label": "re-open D5",
                "fits": False,
                "reason": f"~{round(usable_gib, 1)} GiB usable cannot host an 8B model at 8k "
                "context: shrink the grid or choose a smaller model (documented scope change)",
            }
        )
    return out


def _measurements(checks: list[Check], env: dict[str, str], role: str) -> dict[str, Any]:
    """The numbers ADR-0002 needs, lifted out of the checks that already measured them."""
    packages = _details(checks, "toolchain.packages")
    pin = _details(checks, "toolchain.playwright_pin")
    gpu = _details(checks, "host.gpu")
    memory = _details(checks, "host.memory")
    secrets = _details(checks, "secrets.platform_inference")
    launch = _details(checks, "browser.launch")
    return {
        "role": role,
        "packages": packages.get("versions", {}),
        "browser": {
            "chromium_revision": launch.get("chromium_revision")
            or (pin.get("revisions") or {}).get("chromium"),
            "expected_chromium_revision": pin.get("expected"),
            "browsers_root": str(browsercheck.browsers_root()),
            "launch_ms": launch.get("launch_ms"),
        },
        "gpu": {
            "present": bool(gpu.get("devices")),
            "total_mib": gpu.get("total_mib"),
            "devices": [d.get("name") for d in gpu.get("devices", []) if isinstance(d, dict)],
            "note": gpu.get("note"),
        },
        "memory_mib": memory.get("effective_available_mib"),
        "platform_env": {
            "forbidden_present": secrets.get("forbidden_env_names_present", []),
            "openai_model_present": secrets.get("OPENAI_MODEL_present"),
            "values_logged": secrets.get("values_logged", False),
        },
        "suggested_model_tiers": _model_tiers(gpu),
        "assumptions": {
            "context_tokens": 8192,
            "usable_vram_fraction": _VRAM_USABLE_FRACTION,
            "footprints_gib": {label: gib for label, gib, _ in _MODEL_FOOTPRINTS},
            "source": "docs/adr/0002-model-and-serving.md (estimates; confirm with --probe-llm)",
        },
    }


def _next_actions(checks: list[Check], role: str) -> list[str]:
    """Concrete next steps, so a pasted report is actionable without a second round trip."""
    statuses = {c.name: c.status for c in checks}
    actions: list[str] = []
    leaked = _details(checks, "secrets.platform_inference").get("forbidden_env_names_present") or []
    if statuses.get("secrets.platform_inference") in {"warn", "fail"} or leaked:
        actions.append(
            f"platform inference vars are set on this host ({', '.join(leaked) or 'see report'}): "
            "they are the assistant's sandbox route, not the experiment's budget — unset them, or "
            "keep llm.base_url project-owned, and never let a run fall through to them (ADR-0002)"
        )
    if statuses.get("host.gpu") == "fail":
        actions.append(
            "run `scripts/bootstrap_run.sh && brl doctor --role run --json --out doctor.json` on "
            "the GPU host and send back doctor.json (Phase 0 §11 handover)"
        )
    if statuses.get("host.memory") in {"warn", "fail"}:
        actions.append(
            "memory is below the declared floor; keep llm.concurrency and browser instances at 1 "
            "until re-measured"
        )
    if statuses.get("llm.endpoint") == "skip":
        actions.append(
            "start the local OpenAI-compatible server and set llm.base_url in configs/local.toml "
            "(copy configs/local.example.toml), then re-run with --probe-llm"
        )
    if role == "dev":
        actions.append(
            "fill the measured parameters into docs/adr/0002-model-and-serving.md and request "
            "approval before Phase 2"
        )
    if statuses.get("research.git_state") == "warn":
        actions.append("commit Phase 1 (see README) so config hashes are traceable to a revision")
    if not actions:
        actions.append("environment ready: proceed to Phase 2 (benchmark tasks)")
    return actions


# ------------------------------------------------------------------ text rendering

_STATUS_MARK = {"pass": "ok  ", "warn": "warn", "fail": "FAIL", "skip": "skip"}


def format_text(report: DoctorReport) -> str:
    lines: list[str] = []
    width = max((len(c["name"]) for c in report.checks), default=12)
    lines.append(
        f"BRL doctor — role={report.role} brl={report.brl_version} host={report.host['hostname']} "
        f"({report.host['system']}, py {report.host['python']})"
    )
    lines.append(
        "summary: "
        + "  ".join(f"{key}={report.summary[key]}" for key in ("pass", "warn", "fail", "skip"))
    )
    if report.summary["blocking_failures"]:
        lines.append("blocking failures: " + ", ".join(report.summary["blocking_failures"]))
    lines.append("")
    for check in report.checks:
        mark = _STATUS_MARK[check["status"]]
        blocking = "  [blocking]" if check["blocking"] else ""
        lines.append(f"  {mark} {check['name'].ljust(width)}  {check['summary']}{blocking}")
        if check["status"] in ("warn", "fail") and check.get("hint"):
            lines.append(f"       ↳ {check['hint']}")
    lines.append("")
    lines.append(f"config hash {report.config['config_hash']} (phase {report.config['phase']})")
    lines.append(_PASTE_INSTRUCTION)
    if report.measurements.get("suggested_model_tiers"):
        lines.append("")
        lines.append("model candidates (ADR-0002, from measured VRAM):")
        for row in report.measurements["suggested_model_tiers"]:
            fits = "fits" if row.get("fits") else "no"
            size = row.get("estimated_gib")
            lines.append(
                f"  [{fits:>3}] {row['label']}"
                + (f" ~{size} GiB" if size else "")
                + (f" — {row['reason']}" if row.get("reason") else "")
            )
    if report.next_actions:
        lines.append("")
        lines.append("next actions:")
        lines.extend(f"  {i}. {action}" for i, action in enumerate(report.next_actions, 1))
    lines.append("")
    lines.append(f"exit code {report.exit_code}")
    return "\n".join(lines)


# --------------------------------------------------------------------------- compare

#: Fields whose drift invalidates cross-host trace comparability (Phase 0 §12 R-14).
_STRICT_FIELDS = (
    ("browser.chromium_revision", "playwright/chromium revision"),
    ("packages.playwright", "playwright pin"),
)
#: Fields that must match for results to be pooled at all.
_CRITICAL_FIELDS = (
    ("config.env_config_hash", "env/capture/runtime config"),
    ("config.serving_config_hash", "model/serving/budget/experiment config"),
)


def compare_reports(left: dict[str, Any], right: dict[str, Any]) -> dict[str, Any]:
    """Compare two doctor reports (e.g. dev sandbox vs experiment host).

    Extraction is name-agnostic — it scans every check's ``details`` — because which checks ran
    depends on role and flags, and a comparison that silently reported "missing" whenever a check
    was skipped would be worse than useless. Verdicts:

    * ``same``     both measured it and they agree
    * ``drift``    both measured it and they disagree  -> blocking for strict/critical fields
    * ``missing``  one host measured it, the other did not -> blocking (unverifiable comparability)
    * ``unknown``  neither could measure it -> never blocking, but the report says so
    """
    rows: list[dict[str, Any]] = []
    flat_left, flat_right = _flatten(left), _flatten(right)
    strict_paths = {path for path, _ in _STRICT_FIELDS}
    critical_paths = {path for path, _ in _CRITICAL_FIELDS}

    for path, label in (*_STRICT_FIELDS, *_CRITICAL_FIELDS):
        a, b = flat_left.get(path), flat_right.get(path)
        if a is None and b is None:
            verdict = "unknown"
        elif a is None or b is None:
            verdict = "missing"
        else:
            verdict = "same" if a == b else "drift"
        rows.append({"field": path, "label": label, "left": a, "right": b, "verdict": verdict})

    for key in ("brl_version", "host.python", "config.phase"):
        a, b = flat_left.get(key), flat_right.get(key)
        verdict = "unknown" if a is None and b is None else ("same" if a == b else "drift")
        rows.append({"field": key, "label": key, "left": a, "right": b, "verdict": verdict})

    relevant = strict_paths | critical_paths
    blocking = [
        r["field"] for r in rows if r["verdict"] in {"drift", "missing"} and r["field"] in relevant
    ]
    # An unmeasured strict field is not drift, but claiming comparability anyway would be an
    # unverified claim — so it blocks the verdict too, with its own reason.
    unverified = [r["field"] for r in rows if r["verdict"] == "unknown" and r["field"] in relevant]
    if blocking:
        note = "drift on a strict/critical field means traces from the two hosts must not be pooled"
    elif unverified:
        note = (
            "strict fields were not measured on at least one host "
            "(browser check skipped?); comparability is unproven"
        )
    else:
        note = "no strict/critical drift detected"
    return {
        "rows": rows,
        "blocking": blocking,
        "unverified": unverified,
        "comparable": not blocking and not unverified,
        "note": note,
    }


def _extract_chromium_revision(report: dict[str, Any]) -> str | None:
    for check in report.get("checks", []):
        details = check.get("details") or {}
        revision = details.get("chromium_revision") or (details.get("revisions") or {}).get(
            "chromium"
        )
        if revision:
            return str(revision)
    return None


def _extract_package(report: dict[str, Any], package: str) -> str | None:
    for check in report.get("checks", []):
        versions = (check.get("details") or {}).get("versions") or {}
        if package in versions:
            return versions[package]
    return None


def _flatten(report: dict[str, Any]) -> dict[str, Any]:
    """Flatten a doctor report to the dotted paths compare() cares about."""
    out: dict[str, Any] = {
        "brl_version": report.get("brl_version"),
        "host.python": (report.get("host") or {}).get("python"),
        "browser.chromium_revision": _extract_chromium_revision(report),
        "packages.playwright": _extract_package(report, "playwright"),
    }
    for key, value in (report.get("config") or {}).items():
        out[f"config.{key}"] = value
    return out


def format_compare(result: dict[str, Any]) -> str:
    lines = ["doctor comparison (left = local, right = supplied report)", ""]
    for row in result["rows"]:
        lines.append(
            f"  {row['verdict'].upper().ljust(7)} {row['label']}: "
            f"left={row['left']} right={row['right']}"
        )
    lines.append("")
    if result.get("unverified"):
        lines.append("unverified strict fields: " + ", ".join(result["unverified"]))
    lines.append(f"comparable: {result['comparable']} — {result['note']}")
    return "\n".join(lines)


def load_report(path: Path) -> dict[str, Any]:
    try:
        loaded = json.loads(Path(path).read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"doctor report not found: {path}") from exc
    except json.JSONDecodeError as exc:
        raise ConfigError(f"{path} is not valid JSON: {exc}") from exc
    if not isinstance(loaded, dict) or "checks" not in loaded:
        raise ConfigError(f"{path} does not look like a brl doctor report")
    return loaded
