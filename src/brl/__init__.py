"""Browser Reliability Lab — empirical failure analysis for browser agents.

Public surface is deliberately small in Phase 1: configuration, identifiers, logging, and the
doctor. Benchmark code, traces, agents and (much later) the reliability layer arrive in Phases
2-8 and will each be their own package under ``brl.*``.

Module dependency direction is enforced by docs/dev/conventions.md §Architecture and, from
Phase 4, by an import-firewall test: ``brl.oracle`` must never be importable from the agent or
runtime code paths.
"""

from __future__ import annotations

__version__ = "0.1.0"
__all__ = ["__version__"]
