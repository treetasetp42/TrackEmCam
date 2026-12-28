"""Compatible HTTP Receiver v1 adapter with strict TLS, no redirects, and idempotent 202 semantics."""

from __future__ import annotations

import ssl
import time
from typing import Any

import httpx

from trackemcam.config.schema import utc_now_iso
from trackemcam.config.secrets import redact_text, redact_url, resolve_credential

from .base import DeliveryResult, OutputAdapter

CAPABILITIES_PATH = "/api/v1/camera-observations/capabilities"
OBSERVATIONS_PATH = "/api/v1/camera-observations"


def _join(base_url: str, path: str) -> str:
    return base_url.rstrip("/") + path


def _build_headers(credential_ref: str | None, idempotency_key: str | None = None) -> tuple[dict[str, str], tuple[str, ...]]:
    headers = {"Accept": "application/json", "Content-Type": "application/json"}
    secrets_to_redact: list[str] = []
    if idempotency_key:
        headers["Idempotency-Key"] = idempotency_key
    token = resolve_credential(credential_ref)
    if token:
        headers["Authorization"] = f"Bearer {token}"
        secrets_to_redact.append(token)
    return headers, tuple(secrets_to_redact)


class HttpReceiverV1Adapter(OutputAdapter):
    """HTTP Receiver v1 contract implementation.

    Enforces:
    - Strict TLS certificate verification (``verify=True``)
    - Redirects disabled (``follow_redirects=False``)
    - Durable ``202 Accepted`` expected on ``POST``
    - ``Idempotency-Key: <eventId>`` header on every ``POST``
    - Secret resolution strictly via ``credential_ref`` (never inline config/logs)
    """

    def __init__(self, transport: httpx.BaseTransport | None = None) -> None:
        self._transport = transport

    @property
    def adapter_type(self) -> str:
        return "http_receiver_v1"

    def _client(self, timeout_seconds: float) -> httpx.Client:
        return httpx.Client(
            verify=True,
            follow_redirects=False,
            timeout=httpx.Timeout(timeout_seconds),
            transport=self._transport,
        )

    def probe_capabilities(
        self,
        *,
        base_url: str,
        timeout_seconds: float = 10.0,
        credential_ref: str | None = None,
    ) -> dict[str, Any]:
        url = _join(base_url, CAPABILITIES_PATH)
        headers, secrets = _build_headers(credential_ref)
        t0 = time.monotonic()
        try:
            with self._client(timeout_seconds) as client:
                resp = client.get(url, headers=headers)
            duration_ms = int((time.monotonic() - t0) * 1000)
            if 300 <= resp.status_code < 400:
                return {
                    "ok": False,
                    "url": redact_url(url),
                    "httpStatus": resp.status_code,
                    "durationMs": duration_ms,
                    "error": "Redirect blocked (redirects are disabled for security).",
                }
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else None
            return {
                "ok": 200 <= resp.status_code < 300,
                "url": redact_url(url),
                "httpStatus": resp.status_code,
                "durationMs": duration_ms,
                "capabilities": data,
            }
        except (httpx.RequestError, ssl.SSLError, ValueError) as exc:
            return {
                "ok": False,
                "url": redact_url(url),
                "httpStatus": None,
                "durationMs": int((time.monotonic() - t0) * 1000),
                "error": redact_text(str(exc), secrets),
            }

    def check_receipt(
        self,
        *,
        base_url: str,
        event_id: str,
        timeout_seconds: float = 10.0,
        credential_ref: str | None = None,
    ) -> DeliveryResult:
        url = _join(base_url, f"{OBSERVATIONS_PATH}/{event_id}")
        headers, secrets = _build_headers(credential_ref)
        started_at = utc_now_iso()
        t0 = time.monotonic()
        try:
            with self._client(timeout_seconds) as client:
                resp = client.get(url, headers=headers)
            duration_ms = int((time.monotonic() - t0) * 1000)
            completed_at = utc_now_iso()
            snippet = redact_text(resp.text[:512], secrets)
            if 300 <= resp.status_code < 400:
                return DeliveryResult(
                    request_method="GET",
                    request_url=redact_url(url),
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=duration_ms,
                    http_status=resp.status_code,
                    outcome="redirect_blocked",
                    retryable=False,
                    error_detail="Redirect blocked on receipt lookup.",
                    response_snippet=snippet,
                )
            if 200 <= resp.status_code < 300:
                try:
                    receipt = resp.json()
                except ValueError:
                    receipt = {"raw": snippet}
                return DeliveryResult(
                    request_method="GET",
                    request_url=redact_url(url),
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=duration_ms,
                    http_status=resp.status_code,
                    outcome="receipt_confirmed",
                    retryable=False,
                    response_snippet=snippet,
                    remote_receipt=receipt,
                )
            retryable = resp.status_code >= 500 or resp.status_code == 429
            return DeliveryResult(
                request_method="GET",
                request_url=redact_url(url),
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
                http_status=resp.status_code,
                outcome="retryable_error" if retryable else "permanent_error",
                retryable=retryable,
                error_detail=f"Receipt lookup returned HTTP {resp.status_code}",
                response_snippet=snippet,
            )
        except httpx.TimeoutException as exc:
            return DeliveryResult(
                request_method="GET",
                request_url=redact_url(url),
                started_at=started_at,
                completed_at=utc_now_iso(),
                duration_ms=int((time.monotonic() - t0) * 1000),
                http_status=None,
                outcome="timeout",
                retryable=True,
                error_detail=redact_text(str(exc), secrets),
            )
        except (httpx.ConnectError, httpx.RequestError, ssl.SSLError) as exc:
            msg = redact_text(str(exc), secrets)
            is_tls = "ssl" in msg.lower() or "certificate" in msg.lower() or "tls" in msg.lower()
            return DeliveryResult(
                request_method="GET",
                request_url=redact_url(url),
                started_at=started_at,
                completed_at=utc_now_iso(),
                duration_ms=int((time.monotonic() - t0) * 1000),
                http_status=None,
                outcome="tls_error" if is_tls else "retryable_error",
                retryable=not is_tls,
                error_detail=msg,
            )

    def deliver(
        self,
        *,
        base_url: str,
        payload: dict[str, Any],
        idempotency_key: str,
        timeout_seconds: float,
        credential_ref: str | None,
    ) -> DeliveryResult:
        url = _join(base_url, OBSERVATIONS_PATH)
        headers, secrets = _build_headers(credential_ref, idempotency_key=idempotency_key)
        started_at = utc_now_iso()
        t0 = time.monotonic()

        try:
            with self._client(timeout_seconds) as client:
                resp = client.post(url, json=payload, headers=headers)
            duration_ms = int((time.monotonic() - t0) * 1000)
            completed_at = utc_now_iso()
            snippet = redact_text(resp.text[:512], secrets)

            if 300 <= resp.status_code < 400:
                return DeliveryResult(
                    request_method="POST",
                    request_url=redact_url(url),
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=duration_ms,
                    http_status=resp.status_code,
                    outcome="redirect_blocked",
                    retryable=False,
                    error_detail=f"Redirect ({resp.status_code}) blocked; redirects are disabled.",
                    response_snippet=snippet,
                )

            if resp.status_code == 202:
                try:
                    receipt = resp.json()
                except ValueError:
                    receipt = {"status": "accepted"}
                return DeliveryResult(
                    request_method="POST",
                    request_url=redact_url(url),
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=duration_ms,
                    http_status=202,
                    outcome="accepted",
                    retryable=False,
                    response_snippet=snippet,
                    remote_receipt=receipt,
                )

            if resp.status_code in (408, 429) or resp.status_code >= 500:
                return DeliveryResult(
                    request_method="POST",
                    request_url=redact_url(url),
                    started_at=started_at,
                    completed_at=completed_at,
                    duration_ms=duration_ms,
                    http_status=resp.status_code,
                    outcome="retryable_error",
                    retryable=True,
                    error_detail=f"Receiver returned retryable HTTP {resp.status_code}",
                    response_snippet=snippet,
                )

            # Notably: 200/201/204 is not durable 202 Accepted; flag for review so contract mismatches surface clearly.
            return DeliveryResult(
                request_method="POST",
                request_url=redact_url(url),
                started_at=started_at,
                completed_at=completed_at,
                duration_ms=duration_ms,
                http_status=resp.status_code,
                outcome="permanent_error",
                retryable=False,
                error_detail=(
                    f"Expected HTTP 202 Accepted, got HTTP {resp.status_code}"
                    if 200 <= resp.status_code < 300
                    else f"Receiver rejected observation with HTTP {resp.status_code}"
                ),
                response_snippet=snippet,
            )

        except httpx.TimeoutException as exc:
            return DeliveryResult(
                request_method="POST",
                request_url=redact_url(url),
                started_at=started_at,
                completed_at=utc_now_iso(),
                duration_ms=int((time.monotonic() - t0) * 1000),
                http_status=None,
                outcome="timeout",
                retryable=True,
                error_detail=redact_text(str(exc), secrets),
            )
        except (httpx.ConnectError, httpx.RequestError, ssl.SSLError) as exc:
            msg = redact_text(str(exc), secrets)
            is_tls = "ssl" in msg.lower() or "certificate" in msg.lower() or "tls" in msg.lower()
            return DeliveryResult(
                request_method="POST",
                request_url=redact_url(url),
                started_at=started_at,
                completed_at=utc_now_iso(),
                duration_ms=int((time.monotonic() - t0) * 1000),
                http_status=None,
                outcome="tls_error" if is_tls else "retryable_error",
                retryable=not is_tls,
                error_detail=msg,
            )
