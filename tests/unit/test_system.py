"""Tests for brl.core.system probes, run against fixture files.

Reading the real /proc on the developer's machine cannot be asserted, so every parser takes a
root override — that is also what makes the same probes trustworthy on a machine nobody can log
into.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from brl.core import system

pytestmark = pytest.mark.unit


def make_tree(
    tmp_path: Path,
    *,
    mem_total_kb: int,
    mem_avail_kb: int,
    cgroup_v2: str | None,
    cgroup_v1: str | None,
    current: str | None,
) -> tuple[Path, Path]:
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "meminfo").write_text(
        f"MemTotal:       {mem_total_kb} kB\n"
        f"MemFree:        {mem_avail_kb // 2} kB\n"
        f"MemAvailable:   {mem_avail_kb} kB\n"
        f"Buffers:               1 kB\n"
        f"SwapTotal:      0 kB\n",
        encoding="utf-8",
    )
    (proc / "cpuinfo").write_text(
        "processor\t: 0\nmodel name\t: Test CPU @ 2.00GHz\nprocessor\t: 1\n", encoding="utf-8"
    )
    cgroup = tmp_path / "cgroup"
    cgroup.mkdir()
    if cgroup_v2 is not None:
        (cgroup / "memory.max").write_text(cgroup_v2, encoding="utf-8")
    if current is not None:
        (cgroup / "memory.current").write_text(current, encoding="utf-8")
    if cgroup_v1 is not None:
        legacy = cgroup / "memory"
        legacy.mkdir(exist_ok=True)
        (legacy / "memory.limit_in_bytes").write_text(cgroup_v1, encoding="utf-8")
    return proc, cgroup


def test_parse_meminfo_kb() -> None:
    text = "MemTotal:  1024 kB\nMemAvailable: 512 kB\nGarbage line\nHugePages:  0\n"
    parsed = system._parse_meminfo_kb(text)
    assert parsed == {"MemTotal": 1024, "MemAvailable": 512, "HugePages": 0}


def test_mem_info_cgroup_v2_limits_effective(tmp_path: Path) -> None:
    proc, cgroup = make_tree(
        tmp_path,
        mem_total_kb=1024 * 4096,
        mem_avail_kb=1024 * 3072,
        cgroup_v2=str(1024 * 1024 * 1024),
        cgroup_v1=None,
        current=str(100 * 1024 * 1024),
    )
    info = system.mem_info(proc=proc, cgroup=cgroup)
    assert info["cgroup_version"] == 2
    assert info["mem_available_mib"] == pytest.approx(3072.0)
    assert info["cgroup_memory_limit_mib"] == pytest.approx(1024.0)
    # 1 GiB limit minus 100 MiB used is the binding constraint, not the host's 3 GiB available
    assert info["effective_available_mib"] == pytest.approx(924.0, abs=1.0)


def test_mem_info_cgroup_v1_unlimited_sentinel(tmp_path: Path) -> None:
    proc, cgroup = make_tree(
        tmp_path,
        mem_total_kb=1024 * 8192,
        mem_avail_kb=1024 * 6000,
        cgroup_v2=None,
        cgroup_v1=str(9223372036854771712),
        current=None,
    )
    info = system.mem_info(proc=proc, cgroup=cgroup)
    assert info["cgroup_memory_limit_bytes"] is None
    assert info["effective_available_mib"] == pytest.approx(6000.0)


def test_mem_info_missing_files_never_raises(tmp_path: Path) -> None:
    info = system.mem_info(proc=tmp_path / "nope", cgroup=tmp_path / "nope2")
    assert info["mem_total_mib"] == 0
    assert info["effective_available_mib"] == 0


def test_os_info_reads_os_release(tmp_path: Path) -> None:
    etc = tmp_path / "etc"
    etc.mkdir()
    (etc / "os-release").write_text(
        'PRETTY_NAME="Debian GNU/Linux 12"\nNAME="Debian"\nID=debian\nVERSION_ID="12.15"\n',
        encoding="utf-8",
    )
    info = system.os_info(root=tmp_path)
    assert info["distro_id"] == "debian"
    assert info["is_debian_like"] is True
    assert info["distro_version"] == "12.15"
    assert isinstance(info["is_linux"], bool)


def test_os_info_on_missing_file_is_graceful(tmp_path: Path) -> None:
    info = system.os_info(root=tmp_path)
    assert info["distro_id"] == ""
    assert info["is_debian_like"] is False


def test_cpu_info_reads_model_name(tmp_path: Path) -> None:
    proc = tmp_path / "proc"
    proc.mkdir()
    (proc / "cpuinfo").write_text("model name\t: Xeon Test\n", encoding="utf-8")
    info = system.cpu_info(proc=proc)
    assert info["model"] == "Xeon Test"
    assert info["logical_cores"] >= 1
    assert info["loadavg_1m"] >= 0.0


def test_disk_info_reports_free(tmp_path: Path) -> None:
    info = system.disk_info(tmp_path)
    assert info["free_gib"] is None or info["free_gib"] >= 0
    assert info["path"] == str(tmp_path)


def test_shm_info_shape() -> None:
    info = system.shm_info()
    assert "exists" in info and "size_mib" in info


def test_gpu_info_without_nvidia_smi(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system.shutil, "which", lambda name: None)
    info = system.gpu_info()
    assert info["nvidia_smi"] is False
    assert info["devices"] == []
    assert "blocking for the run host" in info["note"]


def test_gpu_info_parses_csv(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system.shutil, "which", lambda name: "/usr/bin/nvidia-smi")

    class Completed:
        returncode = 0
        stdout = "NVIDIA GeForce RTX 4090, 24564, 23100, 550.54.14\n"
        stderr = ""

    monkeypatch.setattr(system.subprocess, "run", lambda *a, **k: Completed())
    info = system.gpu_info()
    assert info["nvidia_smi"] is True
    assert info["total_mib"] == 24564
    assert info["devices"][0]["driver_version"] == "550.54.14"


def test_gpu_info_handles_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(system.shutil, "which", lambda name: "/usr/bin/nvidia-smi")

    def boom(*_a, **_k):
        raise OSError("nvidia-smi crashed")

    monkeypatch.setattr(system.subprocess, "run", boom)
    info = system.gpu_info()
    assert "OSError" in info["error"]


def test_package_versions_missing_returns_none() -> None:
    versions = system.package_versions(["definitely-not-installed-xyz", "pip"])
    assert versions["definitely-not-installed-xyz"] is None
    assert versions["pip"]


def test_python_info_shape() -> None:
    info = system.python_info()
    assert info["version_info"][0] == 3
    assert isinstance(info["in_virtualenv"], bool)
    assert info["executable"]


def test_fonts_info_shape() -> None:
    info = system.fonts_info()
    assert set(info) == {"dirs_present", "top_level", "truetype_present"}


def test_chromium_libs_info_partitions() -> None:
    info = system.chromium_libs_info()
    assert set(info) == {"present", "missing"}
    assert set(info["present"]).isdisjoint(info["missing"])
    assert len(info["present"]) + len(info["missing"]) == 14


def test_network_probe_reports_http_error_as_reachable(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.error
    import urllib.request

    def raise_http_error(*_a, **_k):
        raise urllib.error.HTTPError("http://x", 401, "Unauthorized", {}, None)  # type: ignore[arg-type]

    monkeypatch.setattr(urllib.request, "urlopen", raise_http_error)
    result = system.network_probe("http://x")
    assert result["ok"] is True and result["status"] == 401


def test_network_probe_reports_failure_without_raising(monkeypatch: pytest.MonkeyPatch) -> None:
    import urllib.request

    def raise_conn_error(*_a, **_k):
        raise OSError("no network")

    monkeypatch.setattr(urllib.request, "urlopen", raise_conn_error)
    result = system.network_probe("http://x", timeout_s=0.5)
    assert result["ok"] is False
    assert "error" in result
