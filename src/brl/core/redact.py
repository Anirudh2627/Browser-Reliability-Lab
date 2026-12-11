"""Secret and payload redaction for logs (design doc §6, "No secrets, ever").

Two rules that must not be confused:

* :func:`redact_text` / :func:`redact_mapping` guard the *logging* path. Everything that goes
  into a log record should pass through them.
* Artifact content (DOM digests, screenshots) is handled separately in Phase 3, where large
  base64 blobs are dropped for size reasons rather than secrecy reasons.

This is defence in depth, not a promise: the benchmark environment is fully synthetic, so the
realistic leak risk is our *own* configuration (endpoints, keys, tokens) reaching a trace that
later becomes a public dataset. Long opaque runs are masked for that reason.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Mapping
from typing import Any

MASK = "***REDACTED***"

_SECRET_NAME_RE = re.compile(
    r"(?:^|[^A-Za-z0-9])"
    r"(api[_-]?key|apikey|access[_-]?token|auth|authorization|token|secret|password|passwd|pwd|"
    r"cookie|set-cookie|credential|private[_-]?key|session[_-]?id)"
    r"(?:[^A-Za-z0-9]|$)",
    re.IGNORECASE,
)

# ``keep`` groups preserve the non-secret part of a match so logs stay diagnosable.
_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)(?P<keep>\bbearer\s+)(?P<secret>[A-Za-z0-9._\-/+=]{8,})"),
    re.compile(r"(?P<secret>\bsk-[A-Za-z0-9_\-]{8,})"),
    # JWT-shaped value: three long dot-separated segments.
    re.compile(r"(?P<secret>\b[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b)"),
    re.compile(
        r"(?i)(?P<keep>[\"']?(?:api[_-]?key|apikey|authorization|access[_-]?token|token|secret|"
        r"password|passwd|cookie|set-cookie)[\"']?\s*[:=]\s*)(?P<secret>[^\s,;\"']{4,})"
    ),
    # Long opaque runs (base64/hex): usually credentials or pasted blobs, never prose.
    re.compile(r"(?P<secret>\b[A-Za-z0-9+/]{40,}={0,2}\b)"),
    re.compile(r"(?P<secret>\b[0-9a-fA-F]{40,}\b)"),
)


def looks_secret(name: str) -> bool:
    """True if an env-var/config/JSON key name suggests a credential."""
    return bool(_SECRET_NAME_RE.search(name))


def _replace(match: re.Match[str]) -> str:
    keep = match.groupdict().get("keep") or ""
    return f"{keep}{MASK}"


def redact_text(text: str) -> str:
    """Mask credential-shaped substrings inside free text."""
    if not text:
        return text
    out = text
    for pattern in _PATTERNS:
        out = pattern.sub(_replace, out)
    return out


def redact_value(value: Any) -> Any:
    """Replace a value whose *key* was judged secret. Type shape is preserved where cheap."""
    if isinstance(value, str):
        return MASK if value else value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return MASK
    if value is None:
        return None
    if isinstance(value, Mapping):
        return MASK if not value else dict.fromkeys(value, MASK)
    if isinstance(value, (list, tuple)):
        return [MASK for _ in value] or MASK
    return MASK


def redact_mapping(obj: Any, *, extra_secret_keys: Iterable[str] = ()) -> Any:
    """Recursively mask values under secret-sounding keys; strings are pattern-scrubbed too."""
    extra = {e.lower() for e in extra_secret_keys}
    if isinstance(obj, Mapping):
        result: dict[Any, Any] = {}
        for key, value in obj.items():
            key_str = str(key)
            if looks_secret(key_str) or key_str.lower() in extra:
                result[key] = redact_value(value)
            else:
                result[key] = redact_mapping(value, extra_secret_keys=extra)
        return result
    if isinstance(obj, (list, tuple)):
        return [redact_mapping(v, extra_secret_keys=extra) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    return obj


def redact_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Safe summary of the environment: names kept, secret-looking values replaced.

    Used by doctor, which must report which platform variables *exist* (a genuine finding)
    without ever emitting their values.
    """
    source = os.environ if env is None else env
    summary: dict[str, str] = {}
    for name, value in sorted(source.items()):
        if looks_secret(name):
            summary[name] = f"<set, {len(value)} chars>"
        else:
            summary[name] = redact_text(value)
    return summary
