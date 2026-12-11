"""Tests for brl.core.llmprobe — endpoint identity and throughput, with no sockets.

Why this matters beyond plumbing: ADR-0002 (which model, which quantisation, what throughput) is
decided from exactly these numbers, and the probe runs on a machine nobody can debug interactively.
The behaviours that matter are therefore *never raise* and *report unknown instead of guessing*.
"""

from __future__ import annotations

import httpx
import pytest

from brl.core import llmprobe

pytestmark = pytest.mark.unit

MODELS = {"data": [{"id": "qwen3-8b-instruct"}, {"id": "llama-3.1-8b-instruct"}]}


def test_unconfigured_endpoint_skips_cleanly() -> None:
    result = llmprobe.probe(base_url="", model="").as_dict()
    assert result["configured"] is False
    assert result["reachable"] is False
    assert "no llm.base_url" in result["note"]


def test_models_endpoint_lists_models_and_confirms_identity(
    stub_http_client, fake_response
) -> None:
    FakeResponse, _ = fake_response
    client = stub_http_client({"GET /models": FakeResponse(200, MODELS)})
    result = llmprobe.probe(
        base_url="http://127.0.0.1:8000/v1", model="qwen3-8b-instruct"
    ).as_dict()

    assert result["configured"] is True and result["reachable"] is True
    assert result["served_models"] == ["qwen3-8b-instruct", "llama-3.1-8b-instruct"]
    assert result["model_listed"] is True
    assert result["error"] is None
    assert client.closed is True, "the probe must not leak a live client"


def test_missing_model_is_flagged_not_fatal(stub_http_client, fake_response) -> None:
    FakeResponse, _ = fake_response
    stub_http_client({"GET /models": FakeResponse(200, MODELS)})
    result = llmprobe.probe(base_url="http://h:8000/v1", model="unlisted-model").as_dict()
    assert result["model_listed"] is False
    assert "not in /models" in result["note"]


def test_api_key_presence_is_reported_without_logging_it(stub_http_client, fake_response) -> None:
    FakeResponse, _ = fake_response
    stub_http_client({"GET /models": FakeResponse(200, {"data": []})})
    result = llmprobe.probe(
        base_url="http://h:8000/v1", model="m", api_key="sk-supersecretvalue123456789"
    ).as_dict()
    assert result["api_key_present"] is True
    assert "supersecret" not in repr(result)


def test_smoke_completion_computes_throughput(stub_http_client, fake_response) -> None:
    FakeResponse, _ = fake_response
    stub_http_client(
        {
            "GET /models": FakeResponse(200, MODELS),
            "POST /chat/completions": FakeResponse(
                200,
                {
                    "choices": [{"message": {"content": "ok"}}],
                    "usage": {"prompt_tokens": 18, "completion_tokens": 4, "total_tokens": 22},
                },
                headers={"server": "python/3.11 uvicorn"},
            ),
        }
    )
    result = llmprobe.probe(
        base_url="http://h:8000/v1", model="qwen3-8b-instruct", smoke_completion=True
    ).as_dict()
    assert result["chat_ok"] is True
    assert result["completion_tokens"] == 4
    assert result["decode_tok_per_s"] is not None and result["decode_tok_per_s"] > 0
    assert result["usage_fields"] == ["completion_tokens", "prompt_tokens", "total_tokens"]
    assert result["server_signature"] == "python/3.11 uvicorn"
    assert result["latency_ms"] is not None


def test_server_without_usage_fields_reports_unknown_throughput(
    stub_http_client, fake_response
) -> None:
    FakeResponse, _ = fake_response
    stub_http_client(
        {
            "GET /models": FakeResponse(200, {"data": []}),
            "POST /chat/completions": FakeResponse(
                200, {"choices": [{"message": {"content": "ok"}}]}
            ),
        }
    )
    result = llmprobe.probe(base_url="http://h/v1", model="m", smoke_completion=True).as_dict()
    assert result["chat_ok"] is True
    assert result["decode_tok_per_s"] is None
    assert "throughput unknown" in result["note"]


def test_http_error_on_completion_is_captured(stub_http_client, fake_response) -> None:
    FakeResponse, _ = fake_response
    stub_http_client(
        {
            "GET /models": FakeResponse(200, {"data": []}),
            "POST /chat/completions": FakeResponse(500, {}, text="internal error"),
        }
    )
    result = llmprobe.probe(base_url="http://h/v1", model="m", smoke_completion=True).as_dict()
    assert result["chat_ok"] is False
    assert "HTTP 500" in result["error"]


def test_timeout_on_models_is_reported_as_unreachable(stub_http_client) -> None:
    stub_http_client({"GET /models": httpx.TimeoutException("slow")})
    result = llmprobe.probe(base_url="http://h/v1", model="m").as_dict()
    assert result["reachable"] is False
    assert "timed out" in result["error"]


def test_models_endpoint_404_still_counts_as_reachable(stub_http_client, fake_response) -> None:
    FakeResponse, _ = fake_response
    """A server that answers but has no /models listing is reachable; identity stays unknown."""
    stub_http_client({"GET /models": FakeResponse(404, {})})
    result = llmprobe.probe(base_url="http://h/v1", model="m").as_dict()
    assert result["reachable"] is True
    assert result["model_listed"] is None


def test_non_json_body_does_not_raise(stub_http_client, fake_response) -> None:
    FakeResponse, _ = fake_response

    class BadJson(FakeResponse):
        def json(self):
            raise ValueError("not json")

    stub_http_client({"GET /models": BadJson(200, None)})
    result = llmprobe.probe(base_url="http://h/v1", model="m").as_dict()
    assert result["reachable"] is True
    assert result["served_models"] == []


def test_http_error_exception_path_is_captured(stub_http_client) -> None:
    stub_http_client({"GET /models": httpx.ConnectError("connection refused")})
    result = llmprobe.probe(base_url="http://h/v1", model="m").as_dict()
    assert result["reachable"] is False
    assert "ConnectError" in result["error"]


def test_probe_never_raises_even_on_internal_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    def explode(*_a, **_k):
        raise RuntimeError("internal probe bug")

    monkeypatch.setattr(llmprobe, "_client", explode)
    result = llmprobe.probe(base_url="http://h/v1", model="m").as_dict()
    assert result["reachable"] is False
    assert "RuntimeError" in result["error"]
