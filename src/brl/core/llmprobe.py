"""Read-only probes against an OpenAI-compatible endpoint.

Lives beside the agent client (Phase 5) rather than inside it, because the questions differ:
Phase 5 needs generation, this needs *identity and throughput* — the two things that must be
known before a grid is designed (Phase 0 §10 of the decision log). It must never raise: a
doctor check that crashes is worse than one that reports "unknown".

Throughput note: a single cold request measures decode speed only coarsely, and vLLM/Ollama
report usage differently. The number is therefore labelled an estimate and used only to decide
whether the concurrency assumption in the runtime model is plausible (>=12 tok/s/stream).
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

_DEFAULT_TIMEOUT_S = 15.0


@dataclass
class LLMProbe:
    configured: bool = False
    base_url: str = ""
    model: str = ""
    reachable: bool = False
    api_key_present: bool | None = None
    models_endpoint_status: int | None = None
    served_models: list[str] = field(default_factory=list)
    model_listed: bool | None = None
    chat_ok: bool | None = None
    completion_tokens: int | None = None
    decode_tok_per_s: float | None = None
    latency_ms: int | None = None
    usage_fields: list[str] = field(default_factory=list)
    server_signature: str | None = None
    error: str | None = None
    note: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return dict(self.__dict__)


def _client(timeout_s: float, api_key: str | None, base_url: str):
    import httpx

    headers = {"User-Agent": "brl-doctor/0.1"}
    if api_key and api_key != "EMPTY":
        headers["Authorization"] = f"Bearer {api_key}"
    return httpx.Client(base_url=base_url, headers=headers, timeout=timeout_s, trust_env=False)


def probe(
    *,
    base_url: str,
    model: str,
    api_key: str | None = None,
    timeout_s: float = _DEFAULT_TIMEOUT_S,
    smoke_completion: bool = False,
) -> LLMProbe:
    """Query ``/models`` and, optionally, one tiny ``/chat/completions`` call."""
    result = LLMProbe(base_url=base_url or "", model=model or "")
    if not base_url:
        result.note = "no llm.base_url configured — skipping (expected on the dev sandbox)"
        return result
    result.configured = True
    result.api_key_present = bool(api_key)

    try:
        import httpx
    except ImportError:  # pragma: no cover - httpx is a base dependency
        result.error = "httpx not importable"
        return result

    url_base = base_url.rstrip("/")
    try:
        with _client(timeout_s, api_key, url_base) as client:
            models_status = None
            models_payload: Any = None
            try:
                response = client.get("/models")
                models_status = response.status_code
                if response.status_code == 200:
                    models_payload = response.json()
            except httpx.TimeoutException:
                result.error = f"GET /models timed out after {timeout_s}s"
                return result
            except (httpx.HTTPError, ValueError) as exc:
                result.error = f"{type(exc).__name__} while reading /models"

            result.models_endpoint_status = models_status
            result.reachable = models_status is not None
            if isinstance(models_payload, dict):
                listed = models_payload.get("data") or models_payload.get("models") or []
                if isinstance(listed, list):
                    result.served_models = [
                        str(item.get("id", item)) if isinstance(item, dict) else str(item)
                        for item in listed
                    ][:40]
            if model and result.served_models:
                result.model_listed = model in result.served_models
                if not result.model_listed:
                    result.note = (
                        f"configured model {model!r} is not in /models — the server may hide it; "
                        "record the exact served id in ADR-0002 before freezing"
                    )

            if smoke_completion:
                _smoke(client, result, model, timeout_s)
    except Exception as exc:
        result.error = f"{type(exc).__name__}: {exc}"
    return result


def _smoke(client: Any, result: LLMProbe, model: str, timeout_s: float) -> None:
    payload = {
        "model": model or "unknown",
        "messages": [{"role": "user", "content": "Reply with exactly: ok"}],
        "max_tokens": 4,
        "temperature": 0.0,
        "stream": False,
    }
    started = time.monotonic()
    try:
        response = client.post("/chat/completions", json=payload)
    except Exception as exc:
        result.chat_ok = False
        result.error = f"chat/completions failed: {type(exc).__name__}"
        return
    elapsed_s = time.monotonic() - started
    result.latency_ms = int(elapsed_s * 1000)
    result.server_signature = response.headers.get("server")
    if response.status_code >= 400:
        result.chat_ok = False
        result.error = f"chat/completions HTTP {response.status_code}: {response.text[:180]}"
        return
    try:
        body = response.json()
    except ValueError:
        result.chat_ok = False
        result.error = "chat/completions returned non-JSON"
        return
    result.chat_ok = True
    usage = body.get("usage") if isinstance(body, dict) else None
    if isinstance(usage, dict):
        result.usage_fields = sorted(usage.keys())
        completion = usage.get("completion_tokens") or usage.get("output_tokens")
        # Sub-millisecond answers are only possible with a fake transport or an absurdly fast
        # local cache, but dividing by a truncated 0 ms latency would corrupt the number, so the
        # float duration is what we divide by.
        if isinstance(completion, int) and completion > 0 and elapsed_s > 0:
            result.completion_tokens = completion
            result.decode_tok_per_s = round(completion / elapsed_s, 2)
    if result.decode_tok_per_s is None:
        result.note = (
            (result.note or "") + " throughput unknown (server did not report completion_tokens); "
            "run a longer probe on the experiment host before fixing concurrency"
        ).strip()
