"""Leaf types shared by :mod:`brl.core.doctor` and :mod:`brl.core.doctor_checks`.

Exists only to break what would otherwise be a circular import (the runner needs the checks, the
checks need the result type). Keeping the dataclass here means neither module imports the other.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Literal

Status = Literal["pass", "warn", "fail", "skip"]


@dataclass
class Check:
    """One measured fact with a verdict and, when not passing, a concrete remediation."""

    name: str = ""
    status: Status = "skip"
    blocking: bool = False
    summary: str = ""
    details: dict[str, Any] = field(default_factory=dict)
    hint: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)
