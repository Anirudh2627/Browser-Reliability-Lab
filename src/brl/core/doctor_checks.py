"""The individual doctor checks.

Kept separate from :mod:`brl.core.doctor` (which owns the report shape, rendering and
comparison) so that adding a measurement does not mean growing an already-central module.

Conventions:
* a check never raises — the runner converts an escaping exception into a ``fail`` row;
* ``blocking`` is decided by *role*: a missing GPU is normal on the dev sandbox and fatal on the
  experiment host, so the same measurement gets a different verdict without being rewritten;
* every non-passing row must carry a concrete, copy-pasteable hint. "Something is wrong" is not
  an actionable finding (project rule: debug, don't hide).
"""

from __future__ import annotations

import functools
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

from brl.core import browsercheck, llmprobe, system
from brl.core.config import Config
from brl.core.doctor_types import Check
from brl.core.hashing import hash_file, short_hash

Role = str
ROLES = ("auto", "dev", "run")

MIN_BROWSER_MEM_MIB = 500.0  # measured need: chromium headless shell + one page + python
MIN_RUN_HOST_MEM_MIB = 2048.0
MIN_FREE_DISK_GIB = 2.0
TARGET_DECODE_TPS = 12.0
REQUIRED_PACKAGES = ("playwright", "pydantic", "httpx")
EXPECTED_PLAYWRIGHT = browsercheck.PLAYWRIGHT_PIN
_DOC_FILES = (
    "docs/phase0/00-environment-recon.md",
    "docs/phase0/01-research-design.md",
    "docs/phase0/02-failure-taxonomy-v0.1.md",
    "docs/phase0/03-decisions-needed.md",
    "docs/phase0/04-decision-log-impact.md",
)


def check(
    name: str,
    *,
    blocking_roles: tuple[str, ...] | None = None,
) -> Callable[..., Any]:
    """Register a check. ``blocking_roles=None`` keeps whatever the check decided itself."""

    def decorator(fn: Callable[..., Check]) -> Callable[..., Check]:
        @functools.wraps(fn)
        def wrapper(
            config: Config, *, network: bool = True, probe_llm: bool = False, role: Role = "dev"
        ) -> Check:
            result = fn(config, network=network, probe_llm=probe_llm, role=role)
            result.name = name
            if blocking_roles is not None:
                result.blocking = role in blocking_roles
            return result

        wrapper.check_name = name  # type: ignore[attr-defined]
        return wrapper

    return decorator


# ------------------------------------------------------------------------ toolchain


@check("toolchain.python")
def _python_version(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    info = system.python_info()
    ok = tuple(info["version_info"][:2]) >= (3, 11)
    return Check(
        name="",
        status="pass" if ok else "fail",
        blocking=True,
        summary=f"python {info['version']} ({'inside' if info['in_virtualenv'] else 'outside'} venv)",
        details=info,
        hint=None if ok else "BRL requires Python >= 3.11 (see scripts/bootstrap_*.sh)",
    )


@check("toolchain.packages")
def _packages(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    versions = system.package_versions([*REQUIRED_PACKAGES, "pytest", "ruff"])
    missing = [pkg for pkg in REQUIRED_PACKAGES if not versions.get(pkg)]
    pw = versions.get("playwright")
    wrong_pin = pw is not None and pw != EXPECTED_PLAYWRIGHT
    if missing:
        status, summary = "fail", f"missing required packages: {', '.join(missing)}"
        hint = "pip install -e '.[dev]' (or run scripts/bootstrap_dev.sh)"
    elif wrong_pin:
        status, summary = "fail", f"playwright {pw} != pinned {EXPECTED_PLAYWRIGHT}"
        hint = (
            f"pip install 'playwright=={EXPECTED_PLAYWRIGHT}' then "
            "python -m playwright install chromium-headless-shell (ADR-0001)"
        )
    else:
        dev_only_missing = [p for p in ("pytest", "ruff") if not versions.get(p)]
        if dev_only_missing and role == "dev":
            status, summary = "warn", f"dev tools missing: {', '.join(dev_only_missing)}"
            hint = "pip install -e '.[dev]'"
        else:
            status, summary = "pass", f"playwright=={pw}, pydantic=={versions['pydantic']}"
            hint = None
    return Check(
        name="",
        status=status,
        blocking=False,
        summary=summary,
        hint=hint,
        details={"versions": versions, "expected_playwright": EXPECTED_PLAYWRIGHT},
    )


@check("toolchain.playwright_pin")
def _pin_matches_driver(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    ok, detail = browsercheck.browser_revision_matches_pin()
    revisions = browsercheck.chromium_revisions()
    return Check(
        name="",
        status="pass" if ok else "warn",
        blocking=False,
        summary=detail,
        hint=None
        if ok
        else "driver revision differs from the Phase-0 measurement; verify the "
        "Chromium build is downloadable on this host before running a grid",
        details={"revisions": revisions, "expected": browsercheck.EXPECTED_CHROMIUM_REV},
    )


# ------------------------------------------------------------------------------ host


@check("host.memory")
def _memory(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    info = system.mem_info()
    effective = info["effective_available_mib"] or 0.0
    floor = MIN_RUN_HOST_MEM_MIB if role == "run" else MIN_BROWSER_MEM_MIB
    details = {**info, "floor_mib": floor}
    if effective < floor:
        return Check(
            name="",
            status="fail",
            blocking=True,
            summary=f"{effective:.0f} MiB effective memory < {floor:.0f} MiB needed",
            details=details,
            hint="run fewer browser contexts (browser.max_concurrent_contexts=1) and free memory; "
            "on a 1 GiB host expect one context at a time and sampled screenshots",
        )
    status = "pass" if effective >= 2 * floor else "warn"
    return Check(
        name="",
        status=status,
        blocking=False,
        summary=f"{effective:.0f} MiB effective (limit {info['cgroup_memory_limit_mib']} MiB)",
        details=details,
        hint=None
        if status == "pass"
        else "tight for a 4-way concurrent grid; measure before raising experiment concurrency",
    )


@check("host.cpu")
def _cpu(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    info = system.cpu_info()
    cores = info["affinity_cores"] or info["logical_cores"]
    if cores < 2:
        return Check(
            name="",
            status="fail",
            blocking=True,
            summary=f"only {cores} core(s)",
            details=info,
            hint="browser automation needs >= 2 cores",
        )
    if role == "run" and cores < 4:
        return Check(
            name="",
            status="warn",
            blocking=False,
            summary=f"{cores} cores",
            details=info,
            hint="concurrency 4 will be CPU-bound; measure amortised wall-clock before freezing",
        )
    return Check(name="", status="pass", blocking=False, summary=f"{cores} cores", details=info)


@check("host.disk")
def _disk(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    target = config.abs_path(config.paths.data_dir)
    info = system.disk_info(target.parent if not target.exists() else target)
    free = info["free_gib"]
    if free is None:
        return Check(
            name="",
            status="warn",
            blocking=False,
            summary="disk usage unreadable",
            details=info,
            hint="check the data directory path",
        )
    ok = free >= MIN_FREE_DISK_GIB
    return Check(
        name="",
        status="pass" if ok else "warn",
        blocking=False,
        summary=f"{free:.2f} GiB free at {info['path']}",
        details=info,
        hint=None if ok else "artifact storage budget is ~250 MB/run-set; free disk or move data/",
    )


@check("host.shm")
def _shm(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    info = system.shm_info()
    mitigated = "--disable-dev-shm-usage" in config.browser.args
    size = info.get("size_mib")
    if not info.get("exists"):
        return Check(
            name="",
            status="warn",
            blocking=False,
            summary="/dev/shm not present",
            details=info,
            hint="non-Linux host; confirm the flag set works there",
        )
    small = size is not None and size < 256
    if small and not mitigated:
        return Check(
            name="",
            status="fail",
            blocking=True,
            summary=f"/dev/shm {size} MiB without mitigation",
            details={**info, "mitigated": mitigated},
            hint="add --disable-dev-shm-usage to browser.args, else Chromium crashes on real pages",
        )
    return Check(
        name="",
        status="warn" if small else "pass",
        blocking=False,
        summary=f"/dev/shm {size} MiB" + (" (mitigated by config flag)" if small else ""),
        details={**info, "mitigated": mitigated},
        hint="Chromium tab crashes are a likely FE-11 source if this flag is ever dropped"
        if small
        else None,
    )


@check("host.gpu", blocking_roles=("run",))
def _gpu(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    info = system.gpu_info()
    devices = info.get("devices") or []
    if info.get("error"):
        return Check(
            name="",
            status="warn",
            blocking=False,
            summary=f"nvidia-smi error: {info['error']}",
            details=info,
            hint="install/repair the driver, or accept a non-CUDA fallback",
        )
    if not devices:
        # On the experiment host the GPU is the entire point of the machine, so absence is a
        # blocking failure there; on the dev sandbox it is expected and merely informational.
        return Check(
            name="",
            status="fail" if role == "run" else "warn",
            blocking=False,
            summary="no NVIDIA device reported",
            details={**info, "dev_dri": Path("/dev/dri").exists()},
            hint="expected on the dev sandbox; on the experiment host this blocks model serving "
            "(see ADR-0002 fallbacks: Ollama/Metal, or D1 option A/C)",
        )
    names = ", ".join(f"{d['name']} {d['memory_total_mib']:.0f} MiB" for d in devices)
    return Check(
        name="",
        status="pass",
        blocking=False,
        summary=f"{len(devices)} device(s): {names}",
        details=info,
    )


@check("host.fonts")
def _fonts(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    info = system.fonts_info()
    ok = info["truetype_present"] or bool(info["top_level"])
    return Check(
        name="",
        status="pass" if ok else "warn",
        blocking=False,
        summary="fonts present" if ok else "no font directories found",
        details=info,
        hint=None
        if ok
        else "apt-get install -y fonts-liberation fonts-dejavu-core "
        "(screenshots would render as tofu boxes)",
    )


# -------------------------------------------------------------------------- browser


@check("browser.system_libs")
def _libs(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    info = system.chromium_libs_info()
    missing = info["missing"]
    if missing:
        return Check(
            name="",
            status="fail",
            blocking=True,
            summary=f"{len(missing)} Chromium shared libs missing",
            details=info,
            hint="apt-get update && apt-get install -y libnss3 libnspr4 libatk1.0-0 "
            "libatk-bridge2.0-0 libcups2 libdrm2 libdbus-1-3 libxcb1 libxkbcommon0 "
            "libatspi2.0-0 libx11-6 libxcomposite1 libxdamage1 libxext6 libxfixes3 libxrandr2 "
            "libgbm1 libpango-1.0-0 libcairo2 libasound2 fonts-liberation   "
            "(or run scripts/bootstrap_dev.sh)",
        )
    return Check(
        name="", status="pass", blocking=False, summary="all required libs resolvable", details=info
    )


@check("browser.launch")
def _launch(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    """The Phase 1 de-risking act: actually launch, render, execute JS, screenshot, verify PNG."""
    if os.environ.get("BRL_DOCTOR_SKIP_BROWSER") == "1":
        return Check(
            name="",
            status="skip",
            blocking=False,
            summary="skipped via BRL_DOCTOR_SKIP_BROWSER=1",
            details={},
        )

    out_path = config.abs_path(config.paths.artifacts_dir) / "doctor-smoke.png"
    result = browsercheck.launch_and_screenshot(
        out_path,
        headless=config.browser.headless,
        extra_args=list(config.browser.args),
        timeout_ms=config.browser.navigation_timeout_ms,
        executable_path=config.browser.executable_path,
    )
    installed = browsercheck.installed_browser_info()
    details = {
        **result.as_dict(),
        "browsers_root": installed.get("browsers_root"),
        "installed_browsers": installed.get("installed"),
        "executable_path": result.browser_path or installed.get("installed"),
    }
    if result.ok:
        return Check(
            name="", status="pass", blocking=True, summary=result.detail, details=details, hint=None
        )
    fallback = browsercheck.apt_fallback_chromium()
    hint = result.hint or "run scripts/bootstrap_dev.sh"
    if fallback:
        hint += f" — or set browser.executable_path={fallback} (documented apt fallback, ADR-0001)"
    return Check(
        name="", status="fail", blocking=True, summary=result.detail, details=details, hint=hint
    )


# ---------------------------------------------------------------------- config/secrets


@check("config.integrity")
def _config_integrity(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    details = {
        "loaded_files": [p.as_posix() for p in config.loaded_files],
        "overridden_keys": config.overridden_keys,
        "schema_version": config.schema_version,
        "phase": config.meta.phase,
        "verify_enabled": config.runtime.verify.enabled,
        "config_hash": config.config_hash,
        "env_config_hash": config.env_config_hash,
        "serving_config_hash": config.serving_config_hash,
        "capture_level": config.capture.level,
    }
    problems: list[str] = []
    if (
        config.runtime.verify.enabled
        and config.meta.phase < config.runtime.verify.frozen_until_phase
    ):
        problems.append("verify.enabled at a phase below the freeze boundary")
    if config.experiment.reps != 3:
        problems.append(f"reps={config.experiment.reps} but k=3 was frozen on 2026-11-23")
    if config.experiment.task_count_target < 12:
        problems.append("task_count_target is below the pilot floor")
    status = "pass" if not problems else "warn"
    return Check(
        name="",
        status=status,
        blocking=False,
        summary="config valid; hashes computed" if not problems else "; ".join(problems),
        details=details,
        hint=None
        if not problems
        else "re-read docs/phase0/04-decision-log-impact.md §3 before "
        "changing frozen experiment values",
    )


@check("secrets.platform_inference")
def _platform_inference(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    """Report the platform's own inference vars (names only) and confirm we are not using them."""
    present = {name: True for name in config.llm.forbidden_base_url_envs if os.environ.get(name)}
    if config.llm.model in config.llm.forbidden_model_values:
        return Check(
            name="",
            status="fail",
            blocking=True,
            summary="llm.model is a forbidden platform alias",
            details=present,
            hint="pin an exact model id (ADR-0002)",
        )
    using_forbidden = bool(config.llm.base_url) and any(
        (os.environ.get(name) or "").rstrip("/") in config.llm.base_url.rstrip("/")
        for name in config.llm.forbidden_base_url_envs
    )
    if using_forbidden:
        return Check(
            name="",
            status="fail",
            blocking=True,
            summary="llm.base_url matches a platform-provided endpoint",
            details=present,
            hint="use a project-owned endpoint (Phase 0 D1)",
        )
    return Check(
        name="",
        status="pass",
        blocking=False,
        summary="platform inference vars present but unused"
        if present
        else "no platform inference vars in use",
        details={
            "forbidden_env_names_present": sorted(present),
            "values_logged": False,
            "OPENAI_MODEL_present": bool(os.environ.get("OPENAI_MODEL")),
            "api_key_present": config.llm.api_key() is not None,
        },
        hint="model access must be an explicit project decision, never an inherited default",
    )


@check("storage.writable")
def _storage(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    dirs = config.ensure_dirs(create=True)
    probe = dirs["artifacts"] / ".brl-write-probe"
    try:
        probe.write_text("ok", encoding="utf-8")
        readable = probe.read_text(encoding="utf-8") == "ok"
    except OSError as exc:
        return Check(
            name="",
            status="fail",
            blocking=True,
            summary=f"cannot write artifacts: {exc}",
            details={"dirs": {k: str(v) for k, v in dirs.items()}},
            hint="fix ownership or move paths.data_dir",
        )
    finally:
        probe.unlink(missing_ok=True)
    return Check(
        name="",
        status="pass" if readable else "fail",
        blocking=True,
        summary=f"data tree writable at {dirs['data']}",
        details={"dirs": {k: v.as_posix() for k, v in dirs.items()}},
        hint=None if readable else "write succeeded but read failed",
    )


@check("research.pre_registration")
def _docs(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    root = Path.cwd()
    hashes: dict[str, str] = {}
    missing: list[str] = []
    for rel in _DOC_FILES:
        path = root / rel
        if path.exists():
            hashes[short_hash(hash_file(path), 16)] = rel
        else:
            missing.append(rel)
    if missing:
        return Check(
            name="",
            status="warn",
            blocking=False,
            summary=f"{len(missing)} design docs missing",
            details={"missing": missing, "digests": hashes},
            hint="the Phase-0 freeze manifest lives in these files",
        )
    return Check(
        name="",
        status="pass",
        blocking=False,
        summary=f"{len(hashes)} design docs present and digest-hashed",
        details={"digests": hashes},
        hint="these digests are the pre-registration anchors (rule R-A2)",
    )


@check("research.git_state")
def _git(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    import subprocess

    root = Path.cwd()
    try:
        inside = subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        inside = ""
    if inside != "true":
        return Check(
            name="",
            status="warn",
            blocking=False,
            summary="no git repository yet",
            details={"cwd": root.as_posix()},
            hint="git init -b main, then commit the Phase-0 docs before Phase 2 starts "
            "(the assistant does not commit)",
        )
    head = subprocess.run(
        ["git", "rev-parse", "--short", "HEAD"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    ).stdout.strip()
    status = subprocess.run(
        ["git", "status", "--porcelain"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    ).stdout
    return Check(
        name="",
        status="pass",
        blocking=False,
        summary=f"git repo at {root.name}, HEAD={head or 'unborn'}",
        details={"head": head, "dirty_lines": len(status.splitlines())},
    )


# ------------------------------------------------------------------------ egress/llm


@check("egress.pypi", blocking_roles=())
def _egress_pypi(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    if not network:
        return Check(name="", status="skip", blocking=False, summary="--no-network", details={})
    result = system.network_probe("https://pypi.org/simple/playwright/")
    return Check(
        name="",
        status="pass" if result["ok"] else "warn",
        blocking=False,
        summary=f"PyPI {'reachable' if result['ok'] else 'UNREACHABLE'} ({result.get('status')})",
        details={"pypi": result},
        hint=None
        if result["ok"]
        else "bootstrap needs PyPI; pre-populate a wheel cache or run on a connected host",
    )


@check("egress.playwright_cdn", blocking_roles=())
def _egress_cdn(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    """Pin-critical: this is the exact URL whose 400-vs-200 behaviour forced playwright==1.57.0."""
    if not network:
        return Check(name="", status="skip", blocking=False, summary="--no-network", details={})
    revision = browsercheck.chromium_revisions().get("chromium", browsercheck.EXPECTED_CHROMIUM_REV)
    url = (
        "https://cdn.playwright.dev/dbazure/download/playwright/builds/chromium/"
        f"{revision}/chromium-headless-shell-linux.zip"
    )
    result = system.network_probe(url, timeout_s=10.0)
    if result["ok"] and (result.get("status") in (200, 206)):
        return Check(
            name="",
            status="pass",
            blocking=False,
            summary=f"Chromium rev {revision} downloadable",
            details={"url": url, **result},
        )
    return Check(
        name="",
        status="warn",
        blocking=False,
        summary=f"Chromium rev {revision} not confirmed downloadable ({result.get('status') or result.get('error')})",
        details={"url": url, **result},
        hint="browser already installed? then this is informational. Otherwise pin the newest "
        "Playwright whose build this host can fetch (Phase 0 recon §5 method)",
    )


@check("llm.endpoint", blocking_roles=("run",))
def _llm(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    if not config.llm.base_url:
        return Check(
            name="",
            status="skip",
            blocking=False,
            summary="no llm.base_url configured (expected on the dev sandbox)",
            details={"model": config.llm.model or None},
            hint="on the experiment host set [llm] in configs/local.toml, then re-run doctor; "
            "the report decides ADR-0002",
        )
    if not network:
        return Check(
            name="",
            status="skip",
            blocking=False,
            summary="--no-network",
            details={"base_url": config.llm.base_url},
        )
    result = llmprobe.probe(
        base_url=config.llm.base_url,
        model=config.llm.model,
        api_key=config.llm.api_key(),
        timeout_s=min(20.0, config.llm.timeout_s),
        smoke_completion=probe_llm,
    ).as_dict()
    if result.get("error") and not result.get("reachable"):
        return Check(
            name="",
            status="fail",
            blocking=False,
            summary=f"endpoint unreachable: {result['error']}",
            details=result,
            hint="start the server, or check base_url/proxy settings (trust_env is off)",
        )
    summary_bits = [f"reachable={result.get('reachable')}"]
    if result.get("model_listed") is not None:
        summary_bits.append(f"model_listed={result['model_listed']}")
    if result.get("chat_ok") is not None:
        summary_bits.append(f"chat_ok={result['chat_ok']}")
    if result.get("decode_tok_per_s") is not None:
        summary_bits.append(f"~{result['decode_tok_per_s']} tok/s")
    status = (
        "warn"
        if result.get("model_listed") is False or (probe_llm and not result.get("chat_ok"))
        else "pass"
    )
    return Check(
        name="",
        status=status,
        blocking=False,
        summary=", ".join(summary_bits),
        details=result,
        hint=result.get("note"),
    )


@check("llm.throughput", blocking_roles=())
def _throughput(config: Config, *, network: bool, probe_llm: bool, role: Role) -> Check:
    if not probe_llm:
        return Check(
            name="",
            status="skip",
            blocking=False,
            summary="not requested (pass --probe-llm)",
            details={},
        )
    if not config.llm.base_url:
        return Check(
            name="", status="skip", blocking=False, summary="no endpoint configured", details={}
        )
    result = llmprobe.probe(
        base_url=config.llm.base_url,
        model=config.llm.model,
        api_key=config.llm.api_key(),
        timeout_s=min(60.0, config.llm.timeout_s),
        smoke_completion=True,
    ).as_dict()
    tps = result.get("decode_tok_per_s")
    if tps is None:
        return Check(
            name="",
            status="warn",
            blocking=False,
            summary="throughput not measurable from this response",
            details=result,
            hint="single-stream micro-benchmark: run `brl doctor --probe-llm` on the host "
            "and report the number before freezing concurrency",
        )
    ok = tps >= TARGET_DECODE_TPS
    return Check(
        name="",
        status="pass" if ok else "warn",
        blocking=False,
        summary=f"~{tps} tok/s decode (single stream, coarse)",
        details=result,
        hint=None
        if ok
        else f"below the {TARGET_DECODE_TPS} tok/s assumption in the runtime model; "
        "expect the 4-5 h grid estimate to stretch and re-measure before committing to k=3",
    )


def build_checks(role: str) -> list[Callable[..., Check]]:
    """Ordered list of check wrappers. Order is presentation order: toolchain → host → browser
    → config/storage → research anchors → egress → model endpoint."""
    del role  # role is passed to each wrapper by the runner; kept in the signature for clarity
    return [
        _python_version,
        _packages,
        _pin_matches_driver,
        _memory,
        _cpu,
        _disk,
        _shm,
        _gpu,
        _fonts,
        _libs,
        _launch,
        _config_integrity,
        _platform_inference,
        _storage,
        _docs,
        _git,
        _egress_pypi,
        _egress_cdn,
        _llm,
        _throughput,
    ]
