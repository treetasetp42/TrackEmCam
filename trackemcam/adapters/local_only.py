"""Default local-only output adapter (no outbound network calls)."""

from __future__ import annotations

from typing import Any

from trackemcam.config.schema import utc_now_iso

from .base import DeliveryResult, OutputAdapter


class LocalOnlyAdapter(OutputAdapter):
    """Records locally without touching the network."""

    @property
    def adapter_type(self) -> str:
        return "local_only"

    def deliver(
        self,
        *,
        base_url: str,
        payload: dict[str, Any],
        idempotency_key: str,
        timeout_seconds: float,
        credential_ref: str | None,
    ) -> DeliveryResult:
        now = utc_now_iso()
        return DeliveryResult(
            request_method="POST",
            request_url="local://sqlite",
            started_at=now,
            completed_at=now,
            duration_ms=0,
            http_status=None,
            outcome="accepted",
            retryable=False,
            remote_receipt={"mode": "local_only"},
        )
