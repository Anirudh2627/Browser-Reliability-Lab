"""Host capability probes — stdlib only, read-only, and never raising.

Every function returns plain dicts of JSON-serialisable values so that ``doctor`` can emit one
pasteable report from a machine nobody can log into (Phase 0 §11). Each probe accepts a
``root`` override so parsing can be unit-tested against fixture files instead of guessing at
whatever ``/proc`` says on the reviewer's machine.
"""

from __future__ import annotations

import contextlib
import os
import platform
import re
import shutil
import subprocess
import sys
from importlib import metadata
from pathlib import Path
from typing import Any

PROC = Path("/proc")
CGROUP = Path("/sys/fs/cgroup")


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def os_info(root: Path = Path("/")) -> dict[str, Any]:
    """Distro identity from /etc/os-release plus kernel/arch. Windows/macOS degrade politely."""
    fields: dict[str, str] = {}
    text = _read_text(root / "etc/os-release")
    for line in text.splitlines():
        if "=" in line:
            key, _, value = line.partition("=")
            fields[key.strip()] = value.strip().strip('"')
    return {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "distro_id": fields.get("ID", ""),
        "distro_version": fields.get("VERSION_ID", ""),
        "distro_pretty": fields.get("PRETTY_NAME", platform.platform()),
        "is_debian_like": fields.get("ID", "") in {"debian", "ubuntu", "linuxmint"},
        "is_linux": platform.system() == "Linux",
    }


def cpu_info(proc: Path = PROC) -> dict[str, Any]:
    count = os.cpu_count() or 0
    model = ""
    m_match = re.search(r"^model name\s*:\s*(.+)$", _read_text(proc / "cpuinfo"), re.MULTILINE)
    if m_match:
        model = m_match.group(1).strip()
    load1 = 0.0
    with contextlib.suppress(OSError):  # not available on all platforms
        load1 = os.getloadavg()[0]
    return {
        "logical_cores": count,
        "model": model,
        "loadavg_1m": round(load1, 2),
        "affinity_cores": len(os.sched_getaffinity(0))
        if hasattr(os, "sched_getaffinity")
        else count,
    }


def _parse_meminfo_kb(text: str) -> dict[str, int]:
    values: dict[str, int] = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[1].isdigit():
            values[parts[0].rstrip(":")] = int(parts[1])
    return values


def _cgroup_int(path: Path) -> int | None:
    raw = _read_text(path).strip()
    if not raw or raw == "max":
        return None
    try:
        return int(raw)
    except ValueError:  # pragma: no cover - malformed cgroup file
        return None


def mem_info(proc: Path = PROC, cgroup: Path = CGROUP) -> dict[str, Any]:
    """Host memory + the *effective* cgroup limit, which is what actually constrains us."""
    info = _parse_meminfo_kb(_read_text(proc / "meminfo"))
    total_kb = info.get("MemTotal", 0)
    avail_kb = info.get("MemAvailable", 0)

    limit_v2 = _cgroup_int(cgroup / "memory.max")
    current_v2 = _cgroup_int(cgroup / "memory.current")
    limit_v1 = _cgroup_int(cgroup / "memory" / "memory.limit_in_bytes")
    if limit_v1 is not None and limit_v1 > (1 << 62):
        limit_v1 = None  # v1 reports "unlimited" as a huge sentinel

    limit_bytes = limit_v2 if limit_v2 is not None else limit_v1
    return {
        "mem_total_mib": round(total_kb / 1024, 1),
        "mem_available_mib": round(avail_kb / 1024, 1),
        "swap_total_mib": round(info.get("SwapTotal", 0) / 1024, 1),
        "cgroup_memory_limit_bytes": limit_bytes,
        "cgroup_memory_limit_mib": round(limit_bytes / 1048576, 1) if limit_bytes else None,
        "cgroup_memory_current_mib": (
            round(current_v2 / 1048576, 1) if current_v2 is not None else None
        ),
        "cgroup_version": 2 if limit_v2 is not None or (cgroup / "memory.max").exists() else 1,
        # The number that matters for one browser context: min(host available, cgroup headroom).
        "effective_available_mib": round(
            min(
                avail_kb / 1024,
                (limit_bytes - (current_v2 or 0)) / 1048576 if limit_bytes else avail_kb / 1024,
            ),
            1,
        ),
    }


def disk_info(path: Path | None = None) -> dict[str, Any]:
    """Free space where ``path`` (default: the current working directory) lives."""
    target = Path(path) if path is not None else Path.cwd()
    probe = target
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    try:
        usage = shutil.disk_usage(probe)
    except OSError:
        return {"path": str(probe), "free_gib": None, "total_gib": None, "error": "unavailable"}
    return {
        "path": str(probe),
        "free_gib": round(usage.free / 1073741824, 2),
        "total_gib": round(usage.total / 1073741824, 2),
        "used_percent": round(100.0 * usage.used / usage.total, 1) if usage.total else None,
    }


def shm_info() -> dict[str, Any]:
    """``/dev/shm`` size: 64 MiB here, which is why the config passes --disable-dev-shm-usage."""
    shm = Path("/dev/shm")
    if not shm.exists():
        return {"exists": False, "size_mib": None}
    try:
        usage = shutil.disk_usage(shm)
    except OSError:
        return {"exists": True, "size_mib": None}
    return {"exists": True, "size_mib": round(usage.total / 1048576, 1)}


def python_info() -> dict[str, Any]:
    return {
        "version": platform.python_version(),
        "version_info": list(sys.version_info[:3]),
        "executable": sys.executable,
        "prefix": sys.prefix,
        "in_virtualenv": sys.prefix != getattr(sys, "base_prefix", sys.prefix),
        "implementation": platform.python_implementation(),
    }


def package_versions(packages: list[str]) -> dict[str, str | None]:
    """Installed distributions, or None when absent (never raises)."""
    out: dict[str, str | None] = {}
    for name in packages:
        try:
            out[name] = metadata.version(name)
        except metadata.PackageNotFoundError:
            out[name] = None
    return out


def gpu_info() -> dict[str, Any]:
    """NVIDIA details when ``nvidia-smi`` exists; /dev/dri as a weak AMD/Intel signal.

    Absence is normal and non-blocking on the development sandbox — the GPU lives on the
    experiment host, which is exactly why doctor is run there too.
    """
    result: dict[str, Any] = {"nvidia_smi": False, "devices": [], "total_mib": None}
    if shutil.which("nvidia-smi") is None:
        result["note"] = "nvidia-smi not found; fine for the dev sandbox, blocking for the run host"
        return result
    result["nvidia_smi"] = True
    cmd = [
        "nvidia-smi",
        "--query-gpu=name,memory.total,memory.free,driver_version",
        "--format=csv,noheader,nounits",
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError) as exc:
        result["error"] = f"{type(exc).__name__}: {exc}"
        return result
    if proc.returncode != 0:
        result["error"] = (proc.stderr or proc.stdout).strip()[:300]
        return result
    total = 0.0
    for line in proc.stdout.strip().splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) < 4:
            continue
        name, mem_total, mem_free, driver = parts[:4]
        try:
            mem_total_i, mem_free_i = float(mem_total), float(mem_free)
        except ValueError:
            mem_total_i = mem_free_i = 0.0
        total += mem_total_i
        result["devices"].append(
            {
                "name": name,
                "memory_total_mib": mem_total_i,
                "memory_free_mib": mem_free_i,
                "driver_version": driver,
            }
        )
    result["total_mib"] = total or None
    if not result["devices"]:
        result["note"] = "nvidia-smi present but reported no devices"
    return result


def fonts_info() -> dict[str, Any]:
    """Font presence decides whether screenshots are legible or tofu boxes."""
    dirs = [Path("/usr/share/fonts"), Path("/usr/local/share/fonts")]
    families: list[str] = []
    for directory in dirs:
        if not directory.exists():
            continue
        families.extend(sorted(p.name for p in directory.glob("*") if p.is_dir()))
    have_ttc = any((d / "truetype").exists() for d in dirs if d.exists())
    return {
        "dirs_present": [str(d) for d in dirs if d.exists()],
        "top_level": families,
        "truetype_present": have_ttc,
    }


def chromium_libs_info() -> dict[str, list[str]]:
    """Which Chromium shared-library dependencies are resolvable via ldconfig."""
    required = [
        "libnss3.so",
        "libnspr4.so",
        "libatk-1.0.so.0",
        "libatk-bridge-2.0.so.0",
        "libcups.so.2",
        "libdrm.so.2",
        "libdbus-1.so.3",
        "libxkbcommon.so.0",
        "libatspi.so.0",
        "libgbm.so.1",
        "libasound.so.2",
        "libpango-1.0.so.0",
        "libcairo.so.2",
        "libX11.so.6",
    ]
    cache = _read_text(Path("/etc/ld.so.cache"))  # presence check without spawning ldconfig
    if shutil.which("ldconfig"):
        try:
            proc = subprocess.run(
                ["ldconfig", "-p"], capture_output=True, text=True, timeout=20, check=False
            )
            listing = proc.stdout
        except (OSError, subprocess.SubprocessError):
            listing = cache
    else:
        listing = cache
    present = [lib for lib in required if lib in listing]
    return {"present": present, "missing": [lib for lib in required if lib not in listing]}


def network_probe(url: str, *, timeout_s: float = 6.0) -> dict[str, Any]:
    """Minimal HTTPS reachability check with stdlib urllib (no browser, no third-party deps)."""
    import urllib.error
    import urllib.request

    try:
        request = urllib.request.Request(
            url, method="GET", headers={"User-Agent": "brl-doctor/0.1"}
        )
        with urllib.request.urlopen(request, timeout=timeout_s) as response:
            return {"url": url, "ok": True, "status": getattr(response, "status", None)}
    except urllib.error.HTTPError as exc:
        # A 4xx means the endpoint answered: reachability is the question here, not validity.
        return {"url": url, "ok": True, "status": exc.code, "note": "http error (reachable)"}
    except Exception as exc:
        return {"url": url, "ok": False, "status": None, "error": f"{type(exc).__name__}"}
