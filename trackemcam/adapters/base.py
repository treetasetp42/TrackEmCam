"""Output adapter interface and normalized delivery result."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class DeliveryResult:
    """Outcome of a single delivery or receipt check."""

    request_method: str
    request_url: str
    started_at: str
    completed_at: str
    duration_ms: int
    http_status: int | None
    outcome: str  # accepted | receipt_confirmed | retryable_error | permanent_error | timeout | tls_error | redirect_blocked
    retryable: bool
    error_detail: str | None = None
    response_snippet: str | None = None
    remote_receipt: dict[str, Any] | None = None


class OutputAdapter(ABC):
    """Abstract delivery adapter."""

    @property
    @abstractmethod
    def adapter_type(self) -> str: ...

    @abstractmethod
    def deliver(
        self,
        *,
        base_url: str,
        payload: dict[str, Any],
        idempotency_key: str,
        timeout_seconds: float,
        credential_ref: str | None,
    ) -> DeliveryResult: ...
