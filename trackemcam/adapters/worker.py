"""Persistent SQLite outbox delivery worker with exponential backoff and destination binding."""

from __future__ import annotations

import logging
import random
import threading
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from trackemcam.config.secrets import resolve_credential
from trackemcam.storage.repositories import Repository

from .http_receiver_v1 import HttpReceiverV1Adapter

logger = logging.getLogger(__name__)


def compute_next_attempt_iso(
    attempt_number: int,
    retry_policy: dict[str, Any],
    *,
    now_dt: datetime | None = None,
    rng: random.Random | None = None,
) -> str:
    base = float(retry_policy.get("initialBackoffSeconds", 2.0))
    cap = float(retry_policy.get("maxBackoffSeconds", 300.0))
    jitter_ratio = float(retry_policy.get("jitterRatio", 0.2))
    delay = min(cap, base * (2 ** max(0, attempt_number - 1)))
    if jitter_ratio > 0:
        r = (rng or random).uniform(-jitter_ratio, jitter_ratio)
        delay = max(0.1, delay * (1.0 + r))
    now = now_dt or datetime.now(timezone.utc)
    return (now + timedelta(seconds=delay)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class OutboxWorker:
    """Pumps queued/retrying delivery_outbox rows bound to their original destination URL."""

    def __init__(
        self,
        repo: Repository,
        *,
        http_adapter: HttpReceiverV1Adapter | None = None,
        poll_interval_seconds: float = 1.0,
        worker_id: str | None = None,
    ) -> None:
        self.repo = repo
        self.http_adapter = http_adapter or HttpReceiverV1Adapter()
        self.poll_interval_seconds = poll_interval_seconds
        self.worker_id = worker_id or f"worker-{uuid4().hex[:8]}"
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._loop, name=self.worker_id, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=3.0)

    def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                processed = self.process_once()
            except Exception:
                logger.exception("Outbox worker iteration failed")
                processed = 0
            wait = 0.05 if processed > 0 else self.poll_interval_seconds
            if self._stop_event.wait(wait):
                break

    def process_once(self, *, limit: int = 10, now_dt: datetime | None = None) -> int:
        claimed = self.repo.claim_due_outbox_items(self.worker_id, limit=limit, now_dt=now_dt)
        for item in claimed:
            attempt_number = item["attempt_count"] + 1
            retry_policy = item["retry_policy"]
            max_attempts = int(retry_policy.get("maxAttempts", 10))
            secret = resolve_credential(item["credential_ref"])
            secrets = (secret,) if secret else ()

            result = self.http_adapter.deliver(
                base_url=item["bound_base_url"],
                payload=item["payload"],
                idempotency_key=item["idempotency_key"],
                timeout_seconds=item["timeout_seconds"],
                credential_ref=item["credential_ref"],
            )

            if result.outcome == "accepted":
                new_status = "accepted"
                next_at = None
            elif result.retryable and (max_attempts == 0 or attempt_number < max_attempts):
                new_status = "retrying"
                next_at = compute_next_attempt_iso(attempt_number, retry_policy, now_dt=now_dt)
            else:
                new_status = "needs_review"
                next_at = None

            self.repo.record_delivery_attempt(
                event_id=item["event_id"],
                destination_id=item["destination_id"],
                attempt_number=attempt_number,
                request_method=result.request_method,
                request_url=result.request_url,
                started_at=result.started_at,
                completed_at=result.completed_at,
                duration_ms=result.duration_ms,
                http_status=result.http_status,
                outcome=result.outcome,
                new_status=new_status,
                next_attempt_at=next_at,
                error_detail=result.error_detail,
                response_snippet=result.response_snippet,
                remote_receipt=result.remote_receipt,
                secrets_to_redact=secrets,
            )
        return len(claimed)
