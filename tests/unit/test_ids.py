"""Tests for brl.core.ids: ids are primary keys and sort keys, so ordering is a contract."""

from __future__ import annotations

import pytest

from brl.core.ids import (
    ID_LEN,
    is_ulid,
    new_id,
    new_ulid,
    parse_id,
    ulid_of,
    ulid_timestamp_ms,
)

pytestmark = pytest.mark.unit


def test_ulid_shape_and_charset() -> None:
    value = new_ulid()
    assert len(value) == ID_LEN == 26
    assert is_ulid(value)
    # Crockford alphabet excludes ambiguous characters
    assert not set(value) & set("ILOUilo")


def test_ids_generated_in_a_burst_are_strictly_increasing() -> None:
    values = [new_ulid() for _ in range(3000)]
    assert len(set(values)) == len(values), "duplicate id generated"
    assert values == sorted(values), "ids must sort in creation order"


def test_same_millisecond_increments_random_component() -> None:
    ms = 1_800_000_000_000
    first = new_ulid(now_ms=ms, random_int=7)
    second = new_ulid(now_ms=ms)
    assert first != second
    assert second > first
    assert ulid_timestamp_ms(second) == ms


def test_timestamp_roundtrip() -> None:
    ms = 1_750_000_000_123
    value = new_ulid(now_ms=ms, random_int=1)
    assert ulid_timestamp_ms(value) == ms


def test_namespaced_ids_and_parsing() -> None:
    for kind in ("run", "exp", "label", "note", "evt"):
        value = new_id(kind)
        assert value.startswith(f"{kind}_")
        assert parse_id(value) == (kind, ulid_of(value))


def test_unknown_kind_is_rejected() -> None:
    with pytest.raises(ValueError):
        new_id("task")
    with pytest.raises(ValueError):
        parse_id("bogus_0123456789ABCDEFGHJKMNPQ")
    with pytest.raises(ValueError):
        parse_id("run_notavalidulid")


def test_is_ulid_rejects_bad_input() -> None:
    assert not is_ulid("0123456789ABCDEFGHIJKL")  # 24 chars
    assert not is_ulid("")
    assert not is_ulid("0123456789abcdefghijklmn")  # lowercase


def test_out_of_range_inputs_raise() -> None:
    with pytest.raises(ValueError):
        new_ulid(now_ms=-1)
    with pytest.raises(ValueError):
        new_ulid(now_ms=1 << 48)
    with pytest.raises(ValueError):
        new_ulid(now_ms=1_800_000_000_000, random_int=1 << 80)
