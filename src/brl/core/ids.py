"""Identifier scheme: time-sortable, dependency-free ULIDs plus namespaced record ids.

Why ULID and not uuid4: experiment records must be listable in creation order without
storing a separate timestamp index, and text-sorting must equal time-sorting (design doc §6
uses ids as SQLite primary keys). uuid7 is not in the stdlib on Python 3.11.

Monotonicity is enforced per process: ids generated in the same millisecond increment the
random component, so `ORDER BY run_id` is a correct creation order even inside a burst.
"""

from __future__ import annotations

import re
import secrets
import threading
import time
from typing import Final

from brl.core.config_types import ID_KINDS

# Crockford base32 (no I, L, O, U to avoid visual ambiguity).
_ALPHABET: Final = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_TIME_LEN: Final = 10  # 48 bits of ms timestamp
_RAND_LEN: Final = 16  # 80 bits of randomness
ID_LEN: Final = _TIME_LEN + _RAND_LEN
_RAND_MAX: Final = (1 << 80) - 1

_KINDS: Final = ID_KINDS
_KIND_RE: Final = re.compile(r"^(?P<kind>[a-z]+)_(?P<ulid>[0-9A-HJKMNP-TV-Z]{26})$")
_ULID_RE: Final = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")

_lock = threading.Lock()
_state: dict[str, int | None] = {"ms": None, "rand": None}


def _encode_int(value: int, width: int) -> str:
    return "".join(_ALPHABET[(value >> (5 * (width - 1 - i))) & 0x1F] for i in range(width))


def _decode_str(text: str) -> int:
    value = 0
    for ch in text:
        value = (value << 5) | _ALPHABET.index(ch)
    return value


def new_ulid(now_ms: int | None = None, random_int: int | None = None) -> str:
    """26-char ULID.

    ``now_ms``/``random_int`` exist for tests and for reconstructing ids from recorded
    inputs — never pass them in production code paths.
    """
    ms = int(time.time() * 1000) if now_ms is None else int(now_ms)
    if not 0 <= ms < (1 << 48):
        raise ValueError(f"timestamp out of ULID range: {ms}")

    with _lock:
        prev_ms = _state["ms"]
        prev_rand = _state["rand"]
        if ms == prev_ms and prev_rand is not None:
            rand = int(prev_rand) + 1
            if rand > _RAND_MAX:  # 80-bit overflow within one ms: practically unreachable
                rand = secrets.randbelow(_RAND_MAX + 1)
        elif random_int is not None:
            rand = int(random_int)
        else:
            rand = secrets.randbelow(_RAND_MAX + 1)
        if not 0 <= rand <= _RAND_MAX:
            raise ValueError("random_int out of range (needs 80 bits)")
        _state["ms"] = ms
        _state["rand"] = rand

    return _encode_int(ms, _TIME_LEN) + _encode_int(rand, _RAND_LEN)


def is_ulid(value: str) -> bool:
    return bool(_ULID_RE.fullmatch(value))


def new_id(kind: str) -> str:
    """Namespaced record id, e.g. ``run_01J...``."""
    if kind not in _KINDS:
        raise ValueError(f"unknown id kind {kind!r}; expected one of {_KINDS}")
    return f"{kind}_{new_ulid()}"


def parse_id(value: str) -> tuple[str, str]:
    """Return ``(kind, ulid)``; raises ValueError on malformed input (fail closed)."""
    match = _KIND_RE.fullmatch(value)
    if not match:
        raise ValueError(f"not a BRL id: {value!r}")
    kind, ulid = match.group("kind"), match.group("ulid")
    if kind not in _KINDS:
        raise ValueError(f"unknown id kind {kind!r} in {value!r}")
    return kind, ulid


def ulid_timestamp_ms(ulid: str) -> int:
    if not is_ulid(ulid):
        raise ValueError(f"not a ULID: {ulid!r}")
    return _decode_str(ulid[:_TIME_LEN])


def ulid_of(record_id: str) -> str:
    """Bare ULID from a namespaced id, validating the shape."""
    return parse_id(record_id)[1]
