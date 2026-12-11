"""Canonical hashing for configuration fingerprints and artifact content addressing.

Two distinct jobs, deliberately kept in one small module so callers cannot invent their own
"hash of the config":

* ``hash_json`` — a stable fingerprint of a *settings dict* (config freeze, env drift checks).
* ``hash_file`` / ``store_bytes`` — content-addressed artifact identity (design doc §6).

Ordering-insensitivity is the point of ``canonical_json``: two runs whose dicts differ only in
key order must hash identically, otherwise every ``env_config_hash`` comparison is noise.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

MASK_PREFIX = 12


def canonical_json(obj: Any) -> str:
    """Deterministic JSON: sorted keys, no insignificant whitespace, non-ASCII preserved."""
    return json.dumps(
        obj,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_fallback,
    )


def _fallback(value: Any) -> str:
    """Serialize Path/set/tuple-ish/unknown objects deterministically rather than crashing."""
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, (set, frozenset)):
        return sorted(str(v) for v in value)
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).hex()
    return repr(value)


def sha256_hex(data: str | bytes) -> str:
    raw = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    return hashlib.sha256(raw).hexdigest()


def hash_json(obj: Any) -> str:
    """sha256 over the canonical JSON form of ``obj`` (64 hex chars)."""
    return sha256_hex(canonical_json(obj))


def short_hash(hex_digest: str, length: int = MASK_PREFIX) -> str:
    """Truncated digest for logs/human output. Full digests stay in records."""
    if length < 8:  # pragma: no cover - defensive
        raise ValueError("short_hash length must be >= 8")
    return hex_digest[:length]


def fingerprint(obj: Any, length: int = MASK_PREFIX) -> str:
    """hash_json + truncation: the form used inside run records."""
    return short_hash(hash_json(obj), length)


def hash_file(path: Path, chunk_size: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while chunk := fh.read(chunk_size):
            h.update(chunk)
    return h.hexdigest()


def hash_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def artifact_relpath(digest: str) -> Path:
    """Content-addressed layout: data/artifacts/<sha[:2]>/<sha>. Keeps dirs flat-ish."""
    if len(digest) < 4:  # pragma: no cover - defensive
        raise ValueError("digest too short")
    return Path(digest[:2]) / digest


def merge_hashes(*digests: str) -> str:
    """Order-insensitive combination of several digests into one fingerprint."""
    return sha256_hex("".join(sorted(digests)))
