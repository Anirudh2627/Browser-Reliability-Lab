"""Architecture guard tests: phase discipline and dependency purity, enforced in CI-free form.

These encode rules the project keeps repeating, which is precisely why they should not live only in
prose:

* **No intervention before Phase 7 is reviewed** → `brl.verify` must not exist while
  `configs/default.toml` says the repo is in an earlier phase.
* **Dependency policy** (`docs/dev/conventions.md` §11) → `brl.core` imports only stdlib plus
  pydantic/httpx, so the foundation stays installable on a compiler-less host.
* **Documentation contract** → every module in the package has a docstring, because a research
  artifact nobody can read is not reproducible.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit

SRC = Path(__file__).resolve().parents[2] / "src"
BRL = SRC / "brl"
REPO = Path(__file__).resolve().parents[2]

FORBIDDEN_WHILE_PHASED = {
    "brl.verify": "the reliability layer may not exist before the Phase 7 analysis is reviewed",
    "brl.oracle": "evaluators arrive in Phase 4; earlier they would tempt leakage",
    "brl.agent": "the model interface arrives in Phase 5",
    "brl.runtime": "the harness arrives in Phase 3",
    "brl.tasks": "task specs arrive in Phase 2",
    "brl.env": "the sandbox site arrives in Phase 2",
    "brl.trace": "trace store arrives in Phase 3",
    "brl.exp": "orchestration arrives in Phase 6",
    "brl.label": "labelling arrives in Phase 7",
    "brl.analysis": "analysis arrives in Phase 7/9",
}

CORE_ALLOWED_THIRD_PARTY = {"pydantic", "httpx", "brl"}


def _modules(package: Path) -> list[Path]:
    return sorted(package.rglob("*.py"))


def _imports_of(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.add(node.module.split(".")[0])
    return found


def test_no_premature_phase_packages_exist() -> None:
    present = [
        name for name in FORBIDDEN_WHILE_PHASED if importlib.util.find_spec(name) is not None
    ]
    assert not present, "phase-ahead packages must not exist yet: " + ", ".join(
        f"{p} ({FORBIDDEN_WHILE_PHASED[p]})" for p in present
    )


def test_current_phase_is_early_enough_for_the_freeze() -> None:
    config_text = (REPO / "configs" / "default.toml").read_text(encoding="utf-8")
    assert "phase = 1" in config_text, "Phase 1; bump deliberately at each approved boundary"
    assert "enabled = false" in config_text, "runtime.verify.enabled must stay false pre-Phase 8"


def test_core_only_imports_allowed_third_party() -> None:
    stdlib = set(sys.stdlib_module_names)
    offenders: dict[str, set[str]] = {}
    for module in _modules(BRL / "core"):
        allowed = set(CORE_ALLOWED_THIRD_PARTY)
        if module.name == "browsercheck.py":
            allowed |= {"playwright"}  # the single intentional browser seam, asserted next
        external = {
            name for name in _imports_of(module) if name not in stdlib and name not in allowed
        }
        if external:
            offenders[module.name] = external
    assert not offenders, f"unexpected dependencies in brl.core: {offenders}"


def test_no_dependency_on_playwright_outside_browsercheck() -> None:
    """Phase 1 touches the browser in exactly one place, so Phase 3 owns one seam, not five."""
    users = [
        module.name
        for module in _modules(BRL / "core")
        if "playwright" in _imports_of(module) and module.name != "browsercheck.py"
    ]
    assert not users, f"playwright imported outside browsercheck.py: {users}"


def test_every_module_has_a_docstring() -> None:
    missing = []
    for module in _modules(BRL):
        tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
        if ast.get_docstring(tree) is None:
            missing.append(str(module.relative_to(REPO)))
    assert not missing, f"modules without a docstring: {missing}"


def test_package_metadata_pins_match_the_installed_world() -> None:
    pyproject = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    assert "playwright==1.57.0" in pyproject, "ADR-0001"
    assert "numpy<2.5" in pyproject, "numpy 2.5+ requires Python >=3.12 (Phase 0 recon §6)"
    assert "scipy" not in pyproject, "scipy is deliberately absent; stats are stdlib-implemented"
    assert 'requires-python = ">=3.11"' in pyproject


def test_default_config_parses_and_covers_every_model_section() -> None:
    import tomllib

    from brl.core.config import Config

    with (REPO / "configs" / "default.toml").open("rb") as handle:
        data = tomllib.load(handle)
    declared = set(Config.model_fields) - {"loaded_files", "overridden_keys"}
    assert set(data) <= declared, f"config keys with no model: {set(data) - declared}"
    assert declared - set(data) == set(), (
        f"sections missing from configs/default.toml: {sorted(declared - set(data))} — "
        "an undocumented default is how drift starts"
    )


def test_no_bare_except_anywhere() -> None:
    offenders = []
    for module in _modules(BRL):
        tree = ast.parse(module.read_text(encoding="utf-8"), filename=str(module))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                offenders.append(f"{module.name}:{node.lineno}")
    assert not offenders, f"bare `except:` swallows measurement errors: {offenders}"
