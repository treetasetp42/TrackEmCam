"""Tests for http_receiver_v1 adapter, fake HTTP receiver, backoff, URL binding, and redaction."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

import httpx
import pytest

from trackemcam.adapters import HttpReceiverV1Adapter, OutboxWorker
from trackemcam.config import DestinationConfig, ObservationEventV1, RetryPolicyConfig, load_config_file
from trackemcam.storage import Database, Repository


def _make_event() -> ObservationEventV1:
    return ObservationEventV1(
        eventId=str(uuid4()),
        eventType="zone.entered",
        cameraId="cam-sim-01",
        cameraName="Sim Cam",
        stationId="Area 1",
        zoneId="11111111-1111-4111-8111-111111111101",
        zoneName="Drop Zone A",
        qrPayload="TAG_00042",
        observedAt="2026-12-28T05:00:00.000Z",
        confirmedAt="2026-12-28T05:00:00.500Z",
        configRevision="rev123",
    )


def test_http_receiver_v1_retry_receipt_redirect_and_binding(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    secret_token = "super-secret-bearer-token-999"
    monkeypatch.setenv("TRACKEM_TEST_TOKEN", secret_token)

    seen_requests: list[tuple[str, str, str | None, str | None]] = []
    post_attempts: dict[str, int] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append(
            (
                request.method,
                str(request.url),
                request.headers.get("Idempotency-Key"),
                request.headers.get("Authorization"),
            )
        )
        if request.url.path == "/api/v1/camera-observations/capabilities":
            return httpx.Response(200, json={"schema": "trackemcam-observation", "versions": [1]})
        if request.url.path == "/api/v1/camera-observations" and request.method == "POST":
            key = request.headers.get("Idempotency-Key", "")
            post_attempts[key] = post_attempts.get(key, 0) + 1
            if "redirect.example.test" in str(request.url):
                return httpx.Response(302, headers={"Location": "https://evil.example.test/steal"})
            if "non202.example.test" in str(request.url):
                return httpx.Response(200, json={"note": "not durable 202"})
            if post_attempts[key] == 1:
                return httpx.Response(503, text=f"downstream busy {secret_token}")
            return httpx.Response(202, json={"receiptId": f"rcpt-{key[:8]}", "status": "accepted"})
        if request.url.path.startswith("/api/v1/camera-observations/") and request.method == "GET":
            return httpx.Response(200, json={"status": "persisted"})
        return httpx.Response(404)

    adapter = HttpReceiverV1Adapter(transport=httpx.MockTransport(handler))
    db = Database(tmp_path / "outbox.sqlite3")
    repo = Repository(db)
    worker = OutboxWorker(repo, http_adapter=adapter)

    try:
        cfg = load_config_file(Path("config/config.example.json"))
        cfg.destinations = [
            DestinationConfig(
                destinationId="hook-main",
                name="Primary Receiver",
                adapterType="http_receiver_v1",
                baseUrl="https://primary.example.test",
                credentialRef="TRACKEM_TEST_TOKEN",
                retryPolicy=RetryPolicyConfig(maxAttempts=3, initialBackoffSeconds=1.0, maxBackoffSeconds=10.0, jitterRatio=0.0),
            )
        ]
        repo.apply_config(cfg)

        # Capabilities probe succeeds with Bearer token resolved from env.
        cap = adapter.probe_capabilities(base_url="https://primary.example.test", credential_ref="TRACKEM_TEST_TOKEN")
        assert cap["ok"] is True
        assert cap["capabilities"]["versions"] == [1]

        # Record event -> attempt 1 gets 503 -> retrying with backoff; secret redacted!
        ev = _make_event()
        repo.record_event(ev, detector_type="qr")
        t0 = datetime.now(timezone.utc) + timedelta(seconds=1)
        assert worker.process_once(now_dt=t0) == 1

        outbox_rows = repo.list_outbox()
        assert outbox_rows[0]["status"] == "retrying"
        attempts = repo.list_delivery_attempts(ev.eventId, "hook-main")
        assert len(attempts) == 1
        assert secret_token not in (attempts[0]["response_snippet"] or "")

        # Now change destination URL BEFORE retry — pending event MUST remain bound to primary.example.test!
        cfg.destinations[0].baseUrl = "https://changed.example.test"
        repo.apply_config(cfg)

        assert worker.process_once(now_dt=t0 + timedelta(seconds=5)) == 1
        post_urls = [url for method, url, _, _ in seen_requests if method == "POST"]
        assert all(url.startswith("https://primary.example.test/") for url in post_urls)
        assert all(key == ev.eventId for method, _, key, _ in seen_requests if method == "POST")

        outbox_rows = repo.list_outbox()
        assert outbox_rows[0]["status"] == "accepted"
        assert outbox_rows[0]["urlDrifted"] is True
        assert outbox_rows[0]["remoteReceipt"]["status"] == "accepted"

        # Redirects are blocked (never followed) and non-202 200 OK moves to needs_review.
        cfg.destinations.append(
            DestinationConfig(
                destinationId="hook-redir",
                name="Redirect Test",
                adapterType="http_receiver_v1",
                baseUrl="https://redirect.example.test",
            )
        )
        cfg.destinations.append(
            DestinationConfig(
                destinationId="hook-non202",
                name="Non 202 Test",
                adapterType="http_receiver_v1",
                baseUrl="https://non202.example.test",
            )
        )
        repo.apply_config(cfg)
        ev2 = _make_event()
        repo.record_event(ev2, detector_type="qr")
        worker.process_once(now_dt=t0 + timedelta(seconds=10))

        by_dest = {r["destinationId"]: r for r in repo.list_outbox() if r["eventId"] == ev2.eventId}
        assert by_dest["hook-redir"]["status"] == "needs_review"
        assert by_dest["hook-non202"]["status"] == "needs_review"
        assert any(a["outcome"] == "redirect_blocked" for a in repo.list_delivery_attempts(ev2.eventId, "hook-redir"))

        # Receipt GET works against receiver.
        rcpt = adapter.check_receipt(base_url="https://primary.example.test", event_id=ev.eventId)
        assert rcpt.outcome == "receipt_confirmed"
    finally:
        db.close()
