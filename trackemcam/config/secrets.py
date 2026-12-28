"""Credential reference resolution and log/URL redaction helpers."""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Iterable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .secret_store import SecretStore, is_dpapi_ref

_SENSITIVE_QUERY_KEYS = frozenset(
    {"token", "access_token", "api_key", "apikey", "key", "secret", "password", "passwd", "sig", "signature", "auth"}
)
_URL_PATTERN = re.compile(r"\b((?:rtsp|rtsps|http|https|mqtt|mqtts)://[^\s\"'<>]+)", re.IGNORECASE)
_HEADER_SECRET_PATTERN = re.compile(
    r"(?i)(authorization|x-api-key|proxy-authorization)(\s*[:=]\s*)(bearer\s+|basic\s+)?([^\s,;\"']+)"
)
_KV_SECRET_PATTERN = re.compile(
    r"(?i)\b(password|passwd|secret|api_?key|access_?token|auth_?token)(\s*[:=]\s*)([^\s&,;\"']+)"
)


def resolve_credential(credential_ref: str | None, *, secret_store: SecretStore | None = None) -> str | None:
    """Resolve a named credential reference from environment variables or local DPAPI store.

    Supports ``env:VAR_NAME``, bare ``VAR_NAME``, and ``dpapi:KEY_NAME``.
    Never accepts inline secret values.
    """
    if not credential_ref:
        return None
    ref = credential_ref.strip()
    if not ref:
        return None
    if is_dpapi_ref(ref):
        if secret_store is None:
            return None
        return secret_store.get_secret(ref)
    if ref.lower().startswith("env:"):
        var_name = ref[4:].strip()
    else:
        var_name = ref
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", var_name):
        raise ValueError(f"Invalid credential reference name: {var_name!r}")
    value = os.environ.get(var_name)
    if value is None or value == "":
        return None
    return value


def has_inline_secret_in_url(url: str | None) -> bool:
    """Return True if a URL embeds credentials in userinfo or sensitive query params."""
    if not url:
        return False
    try:
        parts = urlsplit(url)
    except ValueError:
        return False
    if parts.username is not None or parts.password is not None:
        return True
    for k, _ in parse_qsl(parts.query, keep_blank_values=True):
        if k.lower() in _SENSITIVE_QUERY_KEYS:
            return True
    return False


def redact_url(url: str | None) -> str:
    """Strip userinfo and sensitive query parameters from a URL."""
    if not url:
        return ""
    try:
        parts = urlsplit(url)
    except ValueError:
        return "<invalid-url>"
    if not parts.scheme or not parts.netloc:
        return url

    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port_str = f":{parts.port}" if parts.port is not None else ""
    if parts.username is not None or parts.password is not None:
        netloc = f"***@{host}{port_str}"
    else:
        netloc = parts.netloc

    if parts.query:
        query_items = [
            (k, "***" if k.lower() in _SENSITIVE_QUERY_KEYS else v)
            for k, v in parse_qsl(parts.query, keep_blank_values=True)
        ]
        query = urlencode(query_items)
    else:
        query = ""

    return urlunsplit((parts.scheme, netloc, parts.path, query, parts.fragment))


def redact_text(text: str, extra_secrets: Iterable[str] = ()) -> str:
    """Redact credentials, tokens, and sensitive URL components from text."""
    if not text:
        return text
    result = _URL_PATTERN.sub(lambda m: redact_url(m.group(1)), text)
    result = _HEADER_SECRET_PATTERN.sub(lambda m: f"{m.group(1)}{m.group(2)}{m.group(3) or ''}***", result)
    result = _KV_SECRET_PATTERN.sub(lambda m: f"{m.group(1)}{m.group(2)}***", result)
    for secret in extra_secrets:
        if secret and len(secret) >= 4:
            result = result.replace(secret, "***")
    return result


class RedactingLogFilter(logging.Filter):
    """Logging filter that strips inline credentials and configured secret values."""

    def __init__(self, extra_secrets: Iterable[str] = ()) -> None:
        super().__init__()
        self._extra_secrets = tuple(s for s in extra_secrets if s and len(s) >= 4)

    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        sanitized = redact_text(msg, self._extra_secrets)
        if sanitized != msg:
            record.msg = sanitized
            record.args = ()
        return True
