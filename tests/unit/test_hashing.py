"""Tests for brl.core.hashing: determinism is the whole point of these functions."""

from __future__ import annotations

from pathlib import Path

import pytest

from brl.core.hashing import (
    artifact_relpath,
    canonical_json,
    fingerprint,
    hash_bytes,
    hash_file,
    hash_json,
    merge_hashes,
    short_hash,
)

pytestmark = pytest.mark.unit


def test_canonical_json_ignores_key_order() -> None:
    a = {"x": 1, "y": {"p": 2, "q": 3}}
    b = {"y": {"q": 3, "p": 2}, "x": 1}
    assert canonical_json(a) == canonical_json(b)
    assert hash_json(a) == hash_json(b)


def test_canonical_json_normalizes_paths_and_sets() -> None:
    assert "configs/default.toml" in canonical_json({"p": Path("configs/default.toml")})
    assert canonical_json({"s": {"b", "a"}}) == canonical_json({"s": ["a", "b"]})


def test_bytes_are_hex_normalised() -> None:
    assert canonical_json({"b": b"\x00\x01"}) == '{"b":"0001"}'


def test_fingerprint_changes_when_value_changes() -> None:
    base = fingerprint({"headless": True, "args": ["--no-sandbox"]})
    moved = fingerprint({"headless": False, "args": ["--no-sandbox"]})
    assert base != moved
    assert len(base) == 12


def test_hash_file_matches_hash_bytes(tmp_path: Path) -> None:
    payload = b"trace row\n" * 100
    path = tmp_path / "blob"
    path.write_bytes(payload)
    assert hash_file(path) == hash_bytes(payload)


def test_short_hash_rejects_too_short_length() -> None:
    with pytest.raises(ValueError):
        short_hash("0" * 64, 4)


def test_artifact_relpath_is_two_char_shard() -> None:
    rel = artifact_relpath("abcdef0123456789" * 4)
    assert rel.parts == ("ab", "abcdef0123456789" * 4)


def test_merge_hashes_is_order_insensitive() -> None:
    assert merge_hashes("aaa111", "bbb222") == merge_hashes("bbb222", "aaa111")
    assert merge_hashes("aaa111") != merge_hashes("bbb222")


def test_digest_is_stable_across_calls() -> None:
    first = hash_json({"reps": 3, "tasks": 24, "conditions": ["A", "C"]})
    assert first == hash_json({"conditions": ["A", "C"], "tasks": 24, "reps": 3})
