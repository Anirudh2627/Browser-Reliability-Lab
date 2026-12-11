"""Core plumbing only: configuration, identifiers, logging, redaction, hashing, doctor.

Nothing in this package may know about tasks, agents, browsers-as-experiment-objects or the
intervention. That keeps the dependency graph pointing one way and makes the later
oracle/agent firewalls testable rather than aspirational (docs/dev/conventions.md).
"""
