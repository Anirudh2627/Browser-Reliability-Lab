"""Tests for brl.core.redact.

These are not cosmetic: the released dataset includes traces and logs from a machine that also
holds model credentials, so "the logging path cannot leak a key" is a safety property of the
instrument, and it needs the same rigour as the measurement code.
"""

from __future__ import annotations

import pytest

from brl.core.redact import MASK, looks_secret, redact_env, redact_mapping, redact_text

pytestmark = pytest.mark.unit

FAKE_KEY = "sk-abcdef1234567890ABCDEF"
FAKE_BEARER = (
    "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.abcdefghijklmnopqrstuvwxyz.1234567890abcdef"
)


def test_named_key_value_pairs_keep_the_key_and_hide_the_value() -> None:
    out = redact_text(f"connecting with api_key={FAKE_KEY} to vllm")
    assert "api_key=" in out
    assert FAKE_KEY not in out
    assert MASK in out


def test_bearer_and_jwt_shapes_are_hidden() -> None:
    assert FAKE_BEARER not in redact_text(f"header: {FAKE_BEARER}")
    assert "Bearer " in redact_text(f"header: {FAKE_BEARER}")


def test_long_opaque_runs_are_masked_but_colours_survive() -> None:
    blob = "A" * 64
    assert blob not in redact_text(f"digest {blob} end")
    assert "#ffffff" in redact_text("css colour #ffffff is fine")


def test_ordinary_text_is_untouched() -> None:
    prose = "Add the large/blue variant to the cart, then open the cart drawer."
    assert redact_text(prose) == prose


def test_redaction_is_idempotent() -> None:
    once = redact_text(f"token: {FAKE_KEY}")
    assert redact_text(once) == once


def test_mapping_masks_secret_named_keys_recursively() -> None:
    payload = {
        "model": "qwen-8b",
        "headers": {"Authorization": f"Bearer {FAKE_KEY}", "content-type": "application/json"},
        "nested": [{"OPENAI_API_KEY": FAKE_KEY, "timeout_s": 30}],
    }
    out = redact_mapping(payload)
    assert out["model"] == "qwen-8b"
    assert out["headers"]["content-type"] == "application/json"
    assert FAKE_KEY not in repr(out)
    assert out["headers"]["Authorization"] == MASK
    assert out["nested"][0]["OPENAI_API_KEY"] == MASK
    assert out["nested"][0]["timeout_s"] == 30  # non-secret sibling must survive untouched


def test_extra_secret_keys_can_be_supplied() -> None:
    out = redact_mapping({"endpoint_token": "abcdefgh"}, extra_secret_keys=["endpoint_token"])
    assert out["endpoint_token"] == MASK


def test_looks_secret_predicate() -> None:
    for name in ("API_KEY", "aws_secret_access_key", "auth", "set-cookie", "password", "X-Token"):
        assert looks_secret(name), name
    for name in ("model", "timeout_s", "temperature", "base_url", "concurrency", "author"):
        assert not looks_secret(name), name


def test_env_summary_never_leaks_values() -> None:
    env = {"DASHSCOPE_API_KEY": "super-secret-value", "OPENAI_MODEL": "some-model", "PATH": "/bin"}
    summary = redact_env(env)
    assert summary["DASHSCOPE_API_KEY"] == "<set, 18 chars>"
    assert "super-secret-value" not in repr(summary)
    assert summary["OPENAI_MODEL"] == "some-model"


def test_empty_and_none_values_do_not_crash() -> None:
    assert redact_text("") == ""
    assert redact_mapping({"token": ""})["token"] == ""
    assert redact_mapping({"token": None})["token"] is None
