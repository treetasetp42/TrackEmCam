"""Normalized SQLite repositories for TrackEmCam."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from trackemcam.config.io import compute_config_revision
from trackemcam.config.schema import (
    CameraConfig,
    DestinationConfig,
    GlobalSettings,
    ObservationEventV1,
    TrackEmCamConfig,
    ZoneConfig,
    utc_now_iso,
)
from trackemcam.config.secrets import redact_text, redact_url

from .db import Database


class Repository:
    """Single facade over normalized TrackEmCam SQLite tables."""

    def __init__(self, db: Database) -> None:
        self.db = db

    # ------------------------------------------------------------------
    # Config sync & export
    # ------------------------------------------------------------------
    def apply_config(self, config: TrackEmCamConfig, *, remove_missing: bool = False) -> str:
        """Persist non-secret configuration into SQLite without touching immutable history."""
        revision = compute_config_revision(config)
        now = utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO app_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                ("global_settings", json.dumps(config.settings.model_dump(mode="json")), now),
            )
            conn.execute(
                """
                INSERT INTO app_settings (key, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at
                """,
                ("config_revision", json.dumps(revision), now),
            )

            incoming_cam_ids = [c.cameraId for c in config.cameras]
            for cam in config.cameras:
                self._upsert_camera_in_tx(conn, cam, revision, now)

            if remove_missing and incoming_cam_ids:
                placeholders = ",".join("?" for _ in incoming_cam_ids)
                conn.execute(f"DELETE FROM cameras WHERE camera_id NOT IN ({placeholders})", incoming_cam_ids)

            for dest in config.destinations:
                self._upsert_destination_in_tx(conn, dest, revision, now)

        return revision

    def _upsert_camera_in_tx(self, conn: sqlite3.Connection, cam: CameraConfig, revision: str, now: str) -> None:
        source_json = json.dumps(cam.source.model_dump(mode="json"))
        detectors_json = json.dumps([d.model_dump(mode="json") for d in cam.detectors])
        conn.execute(
            """
            INSERT INTO cameras (
                camera_id, name, station_id, enabled, source_type, source_config_json,
                detectors_json, prefix_filter, credential_ref, config_revision, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(camera_id) DO UPDATE SET
                name = excluded.name,
                station_id = excluded.station_id,
                enabled = excluded.enabled,
                source_type = excluded.source_type,
                source_config_json = excluded.source_config_json,
                detectors_json = excluded.detectors_json,
                prefix_filter = excluded.prefix_filter,
                credential_ref = excluded.credential_ref,
                config_revision = excluded.config_revision,
                updated_at = excluded.updated_at
            """,
            (
                cam.cameraId,
                cam.name,
                cam.stationId,
                1 if cam.enabled else 0,
                cam.source.type,
                source_json,
                detectors_json,
                cam.prefixFilter,
                cam.credentialRef,
                revision,
                now,
                now,
            ),
        )
        zone_ids = [z.zoneId for z in cam.zones]
        for idx, z in enumerate(cam.zones):
            conn.execute(
                """
                INSERT INTO zones (
                    zone_id, camera_id, name, geometry_type, points_json, color_hex,
                    metadata_json, enabled, sort_order, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(zone_id) DO UPDATE SET
                    camera_id = excluded.camera_id,
                    name = excluded.name,
                    geometry_type = excluded.geometry_type,
                    points_json = excluded.points_json,
                    color_hex = excluded.color_hex,
                    metadata_json = excluded.metadata_json,
                    enabled = excluded.enabled,
                    sort_order = excluded.sort_order,
                    updated_at = excluded.updated_at
                """,
                (
                    z.zoneId,
                    cam.cameraId,
                    z.name,
                    z.geometryType,
                    json.dumps(z.points),
                    z.colorHex,
                    json.dumps(z.metadata),
                    1 if z.enabled else 0,
                    idx,
                    now,
                    now,
                ),
            )
        if zone_ids:
            placeholders = ",".join("?" for _ in zone_ids)
            conn.execute(
                f"DELETE FROM zones WHERE camera_id = ? AND zone_id NOT IN ({placeholders})",
                [cam.cameraId, *zone_ids],
            )
        else:
            conn.execute("DELETE FROM zones WHERE camera_id = ?", (cam.cameraId,))

    def _upsert_destination_in_tx(
        self, conn: sqlite3.Connection, dest: DestinationConfig, revision: str, now: str
    ) -> None:
        conn.execute(
            """
            INSERT INTO destinations (
                destination_id, name, adapter_type, base_url, enabled, tls_verify,
                allow_redirects, timeout_seconds, retry_policy_json, credential_ref,
                config_json, config_revision, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(destination_id) DO UPDATE SET
                name = excluded.name,
                adapter_type = excluded.adapter_type,
                base_url = excluded.base_url,
                enabled = excluded.enabled,
                tls_verify = excluded.tls_verify,
                allow_redirects = excluded.allow_redirects,
                timeout_seconds = excluded.timeout_seconds,
                retry_policy_json = excluded.retry_policy_json,
                credential_ref = excluded.credential_ref,
                config_json = excluded.config_json,
                config_revision = excluded.config_revision,
                updated_at = excluded.updated_at
            """,
            (
                dest.destinationId,
                dest.name,
                dest.adapterType,
                dest.baseUrl,
                1 if dest.enabled else 0,
                1,
                0,
                dest.timeoutSeconds,
                json.dumps(dest.retryPolicy.model_dump(mode="json")),
                dest.credentialRef,
                json.dumps(dest.config),
                revision,
                now,
                now,
            ),
        )

    def load_config(self) -> TrackEmCamConfig:
        with self.db.read() as conn:
            settings_row = conn.execute(
                "SELECT value_json FROM app_settings WHERE key = 'global_settings'"
            ).fetchone()
            settings = GlobalSettings.model_validate(json.loads(settings_row["value_json"])) if settings_row else GlobalSettings()

            cam_rows = conn.execute("SELECT * FROM cameras ORDER BY camera_id").fetchall()
            zone_rows = conn.execute("SELECT * FROM zones ORDER BY sort_order, zone_id").fetchall()
            dest_rows = conn.execute("SELECT * FROM destinations ORDER BY destination_id").fetchall()

        zones_by_cam: dict[str, list[ZoneConfig]] = {}
        for z in zone_rows:
            zones_by_cam.setdefault(z["camera_id"], []).append(
                ZoneConfig(
                    zoneId=z["zone_id"],
                    name=z["name"],
                    geometryType=z["geometry_type"],
                    points=json.loads(z["points_json"]),
                    colorHex=z["color_hex"],
                    enabled=bool(z["enabled"]),
                    metadata=json.loads(z["metadata_json"]),
                )
            )

        cameras = [
            CameraConfig.model_validate(
                {
                    "cameraId": c["camera_id"],
                    "name": c["name"],
                    "stationId": c["station_id"],
                    "enabled": bool(c["enabled"]),
                    "source": json.loads(c["source_config_json"]),
                    "detectors": json.loads(c["detectors_json"]),
                    "prefixFilter": c["prefix_filter"],
                    "credentialRef": c["credential_ref"],
                    "zones": [z.model_dump(mode="json") for z in zones_by_cam.get(c["camera_id"], [])],
                }
            )
            for c in cam_rows
        ]

        destinations = [
            DestinationConfig.model_validate(
                {
                    "destinationId": d["destination_id"],
                    "name": d["name"],
                    "adapterType": d["adapter_type"],
                    "baseUrl": d["base_url"],
                    "enabled": bool(d["enabled"]),
                    "tlsVerify": bool(d["tls_verify"]),
                    "allowRedirects": bool(d["allow_redirects"]),
                    "timeoutSeconds": d["timeout_seconds"],
                    "retryPolicy": json.loads(d["retry_policy_json"]),
                    "credentialRef": d["credential_ref"],
                    "config": json.loads(d["config_json"]),
                }
            )
            for d in dest_rows
        ]

        return TrackEmCamConfig(settings=settings, cameras=cameras, destinations=destinations)

    def get_config_revision(self) -> str:
        with self.db.read() as conn:
            row = conn.execute("SELECT value_json FROM app_settings WHERE key = 'config_revision'").fetchone()
        return json.loads(row["value_json"]) if row else compute_config_revision(self.load_config())

    def upsert_camera(self, cam: CameraConfig) -> str:
        cfg = self.load_config()
        replaced = False
        new_cams = []
        for existing in cfg.cameras:
            if existing.cameraId == cam.cameraId:
                new_cams.append(cam)
                replaced = True
            else:
                new_cams.append(existing)
        if not replaced:
            new_cams.append(cam)
        cfg.cameras = new_cams
        return self.apply_config(cfg)

    def upsert_destination(self, dest: DestinationConfig) -> str:
        cfg = self.load_config()
        replaced = False
        new_dests = []
        for existing in cfg.destinations:
            if existing.destinationId == dest.destinationId:
                new_dests.append(dest)
                replaced = True
            else:
                new_dests.append(existing)
        if not replaced:
            new_dests.append(dest)
        cfg.destinations = new_dests
        return self.apply_config(cfg)

    def pending_outbox_counts_by_destination(self) -> dict[str, int]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT destination_id, COUNT(*) AS cnt
                FROM delivery_outbox
                WHERE status IN ('queued', 'retrying', 'needs_review')
                GROUP BY destination_id
                """
            ).fetchall()
        return {r["destination_id"]: int(r["cnt"]) for r in rows}

    # ------------------------------------------------------------------
    # Immutable events, evidence, and atomic outbox enqueue
    # ------------------------------------------------------------------
    def record_event(
        self,
        event: ObservationEventV1,
        *,
        detector_type: str,
        evidence_items: list[dict[str, Any]] | None = None,
    ) -> list[str]:
        """Atomically persist an immutable observation event, its evidence rows, and outbox entries."""
        now = utc_now_iso()
        payload_json = json.dumps(event.to_wire_dict(), separators=(",", ":"), ensure_ascii=False)
        enqueued_dests: list[str] = []

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO events (
                    event_id, schema_name, schema_version, event_type,
                    camera_id, camera_name, station_id, zone_id, zone_name,
                    qr_payload, detector_type, observed_at, confirmed_at,
                    config_revision, evidence_reference, payload_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.eventId,
                    event.schema_,
                    event.schemaVersion,
                    event.eventType,
                    event.cameraId,
                    event.cameraName,
                    event.stationId,
                    event.zoneId,
                    event.zoneName,
                    event.qrPayload,
                    detector_type,
                    event.observedAt,
                    event.confirmedAt,
                    event.configRevision,
                    event.evidenceReference,
                    payload_json,
                    now,
                ),
            )

            for item in evidence_items or []:
                conn.execute(
                    """
                    INSERT INTO evidence (
                        evidence_id, event_id, kind, relative_path, mime_type,
                        byte_size, sha256, width, height, created_at, expires_at, purged_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        item["evidence_id"],
                        event.eventId,
                        item["kind"],
                        item["relative_path"],
                        item["mime_type"],
                        item["byte_size"],
                        item["sha256"],
                        item["width"],
                        item["height"],
                        now,
                        item.get("expires_at"),
                    ),
                )

            dest_rows = conn.execute(
                "SELECT destination_id, adapter_type, base_url FROM destinations WHERE enabled = 1"
            ).fetchall()
            for d in dest_rows:
                dest_id = d["destination_id"]
                if d["adapter_type"] == "local_only":
                    # Local-only destinations record completion immediately as accepted/local.
                    conn.execute(
                        """
                        INSERT INTO delivery_outbox (
                            event_id, destination_id, bound_base_url, idempotency_key,
                            status, attempt_count, next_attempt_at, accepted_at, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, 'accepted', 0, NULL, ?, ?, ?)
                        """,
                        (event.eventId, dest_id, "local://sqlite", event.eventId, now, now, now),
                    )
                else:
                    bound_url = d["base_url"] or ""
                    conn.execute(
                        """
                        INSERT INTO delivery_outbox (
                            event_id, destination_id, bound_base_url, idempotency_key,
                            status, attempt_count, next_attempt_at, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, 'queued', 0, ?, ?, ?)
                        """,
                        (event.eventId, dest_id, bound_url, event.eventId, now, now, now),
                    )
                    enqueued_dests.append(dest_id)

        return enqueued_dests

    def list_events(
        self,
        *,
        limit: int = 100,
        offset: int = 0,
        camera_id: str | None = None,
        zone_id: str | None = None,
        payload_query: str | None = None,
        delivery_status: str | None = None,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if camera_id:
            clauses.append("e.camera_id = ?")
            params.append(camera_id)
        if zone_id:
            clauses.append("e.zone_id = ?")
            params.append(zone_id)
        if payload_query:
            clauses.append("e.qr_payload LIKE ?")
            params.append(f"%{payload_query}%")
        if delivery_status:
            clauses.append(
                "EXISTS (SELECT 1 FROM delivery_outbox o WHERE o.event_id = e.event_id AND o.status = ?)"
            )
            params.append(delivery_status)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT e.*
            FROM events e
            {where}
            ORDER BY e.confirmed_at DESC, e.event_id DESC
            LIMIT ? OFFSET ?
        """
        params.extend([limit, offset])

        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
            event_ids = [r["event_id"] for r in rows]
            evidence_map: dict[str, list[dict[str, Any]]] = {}
            outbox_map: dict[str, list[dict[str, Any]]] = {}
            if event_ids:
                ph = ",".join("?" for _ in event_ids)
                for ev in conn.execute(f"SELECT * FROM evidence WHERE event_id IN ({ph})", event_ids).fetchall():
                    evidence_map.setdefault(ev["event_id"], []).append(dict(ev))
                for ob in conn.execute(
                    f"""
                    SELECT o.*, d.name AS destination_name, d.adapter_type
                    FROM delivery_outbox o
                    JOIN destinations d ON d.destination_id = o.destination_id
                    WHERE o.event_id IN ({ph})
                    """,
                    event_ids,
                ).fetchall():
                    outbox_map.setdefault(ob["event_id"], []).append(
                        {
                            "destinationId": ob["destination_id"],
                            "destinationName": ob["destination_name"],
                            "adapterType": ob["adapter_type"],
                            "boundBaseUrl": redact_url(ob["bound_base_url"]),
                            "status": ob["status"],
                            "attemptCount": ob["attempt_count"],
                            "lastHttpStatus": ob["last_http_status"],
                            "lastError": ob["last_error"],
                            "acceptedAt": ob["accepted_at"],
                            "nextAttemptAt": ob["next_attempt_at"],
                        }
                    )

        results: list[dict[str, Any]] = []
        for r in rows:
            eid = r["event_id"]
            results.append(
                {
                    "event": json.loads(r["payload_json"]),
                    "detectorType": r["detector_type"],
                    "evidence": evidence_map.get(eid, []),
                    "deliveries": outbox_map.get(eid, []),
                }
            )
        return results

    def get_evidence(self, evidence_id: str) -> dict[str, Any] | None:
        with self.db.read() as conn:
            row = conn.execute("SELECT * FROM evidence WHERE evidence_id = ?", (evidence_id,)).fetchone()
        return dict(row) if row else None

    def list_expired_evidence(self, now_iso: str | None = None) -> list[dict[str, Any]]:
        cutoff = now_iso or utc_now_iso()
        with self.db.read() as conn:
            rows = conn.execute(
                "SELECT * FROM evidence WHERE purged_at IS NULL AND expires_at IS NOT NULL AND expires_at <= ?",
                (cutoff,),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_evidence_purged(self, evidence_id: str, purged_at: str | None = None) -> None:
        ts = purged_at or utc_now_iso()
        with self.db.transaction() as conn:
            conn.execute("UPDATE evidence SET purged_at = ? WHERE evidence_id = ?", (ts, evidence_id))

    # ------------------------------------------------------------------
    # Outbox worker & operator queue management
    # ------------------------------------------------------------------
    def claim_due_outbox_items(
        self,
        worker_id: str,
        *,
        limit: int = 10,
        lease_seconds: int = 30,
        now_dt: datetime | None = None,
    ) -> list[dict[str, Any]]:
        now = now_dt or datetime.now(timezone.utc)
        now_iso = now.isoformat(timespec="milliseconds").replace("+00:00", "Z")
        lease_until = (now + timedelta(seconds=lease_seconds)).isoformat(timespec="milliseconds").replace("+00:00", "Z")

        with self.db.transaction() as conn:
            rows = conn.execute(
                """
                SELECT o.event_id, o.destination_id, o.bound_base_url, o.idempotency_key,
                       o.status, o.attempt_count, e.payload_json,
                       d.adapter_type, d.timeout_seconds, d.retry_policy_json, d.credential_ref
                FROM delivery_outbox o
                JOIN events e ON e.event_id = o.event_id
                JOIN destinations d ON d.destination_id = o.destination_id
                WHERE o.status IN ('queued', 'retrying')
                  AND d.adapter_type != 'local_only'
                  AND (o.next_attempt_at IS NULL OR o.next_attempt_at <= ?)
                  AND (o.locked_until IS NULL OR o.locked_until <= ?)
                ORDER BY o.created_at ASC
                LIMIT ?
                """,
                (now_iso, now_iso, limit),
            ).fetchall()

            claimed: list[dict[str, Any]] = []
            for r in rows:
                conn.execute(
                    """
                    UPDATE delivery_outbox
                    SET locked_by = ?, locked_until = ?, updated_at = ?
                    WHERE event_id = ? AND destination_id = ?
                    """,
                    (worker_id, lease_until, now_iso, r["event_id"], r["destination_id"]),
                )
                claimed.append(
                    {
                        "event_id": r["event_id"],
                        "destination_id": r["destination_id"],
                        "bound_base_url": r["bound_base_url"],
                        "idempotency_key": r["idempotency_key"],
                        "status": r["status"],
                        "attempt_count": int(r["attempt_count"]),
                        "payload": json.loads(r["payload_json"]),
                        "adapter_type": r["adapter_type"],
                        "timeout_seconds": float(r["timeout_seconds"]),
                        "retry_policy": json.loads(r["retry_policy_json"]),
                        "credential_ref": r["credential_ref"],
                    }
                )
            return claimed

    def record_delivery_attempt(
        self,
        *,
        event_id: str,
        destination_id: str,
        attempt_number: int,
        request_method: str,
        request_url: str,
        started_at: str,
        completed_at: str,
        duration_ms: int,
        http_status: int | None,
        outcome: str,
        new_status: str,
        next_attempt_at: str | None = None,
        error_detail: str | None = None,
        response_snippet: str | None = None,
        remote_receipt: dict[str, Any] | None = None,
        secrets_to_redact: tuple[str, ...] = (),
    ) -> None:
        safe_url = redact_url(request_url)
        safe_err = redact_text(error_detail, secrets_to_redact) if error_detail else None
        safe_snippet = redact_text(response_snippet[:512], secrets_to_redact) if response_snippet else None
        accepted_at = completed_at if new_status == "accepted" else None

        with self.db.transaction() as conn:
            conn.execute(
                """
                INSERT INTO delivery_attempts (
                    event_id, destination_id, attempt_number, request_method, request_url,
                    started_at, completed_at, duration_ms, http_status, outcome, error_detail, response_snippet
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event_id,
                    destination_id,
                    attempt_number,
                    request_method,
                    safe_url,
                    started_at,
                    completed_at,
                    duration_ms,
                    http_status,
                    outcome,
                    safe_err,
                    safe_snippet,
                ),
            )
            conn.execute(
                """
                UPDATE delivery_outbox
                SET status = ?,
                    attempt_count = CASE WHEN ? = 'POST' THEN attempt_count + 1 ELSE attempt_count END,
                    next_attempt_at = ?,
                    last_http_status = ?,
                    last_error = ?,
                    remote_receipt_json = COALESCE(?, remote_receipt_json),
                    accepted_at = COALESCE(?, accepted_at),
                    locked_by = NULL,
                    locked_until = NULL,
                    updated_at = ?
                WHERE event_id = ? AND destination_id = ?
                """,
                (
                    new_status,
                    request_method,
                    next_attempt_at,
                    http_status,
                    safe_err,
                    json.dumps(remote_receipt) if remote_receipt is not None else None,
                    accepted_at,
                    completed_at,
                    event_id,
                    destination_id,
                ),
            )

    def requeue_outbox_item(self, event_id: str, destination_id: str) -> bool:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE delivery_outbox
                SET status = 'queued', next_attempt_at = ?, locked_by = NULL, locked_until = NULL, updated_at = ?
                WHERE event_id = ? AND destination_id = ? AND status IN ('retrying', 'needs_review')
                """,
                (now, now, event_id, destination_id),
            )
        return cur.rowcount > 0

    def mark_outbox_reviewed(self, event_id: str, destination_id: str) -> bool:
        now = utc_now_iso()
        with self.db.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE delivery_outbox
                SET status = 'skipped', next_attempt_at = NULL, locked_by = NULL, locked_until = NULL, updated_at = ?
                WHERE event_id = ? AND destination_id = ? AND status IN ('needs_review', 'retrying')
                """,
                (now, event_id, destination_id),
            )
        return cur.rowcount > 0

    def list_outbox(self, *, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        clauses = ["o.status = ?"] if status else []
        params: list[Any] = [status] if status else []
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"""
            SELECT o.*, d.name AS destination_name, d.adapter_type, d.base_url AS current_base_url,
                   e.camera_id, e.zone_name, e.qr_payload, e.confirmed_at
            FROM delivery_outbox o
            JOIN destinations d ON d.destination_id = o.destination_id
            JOIN events e ON e.event_id = o.event_id
            {where}
            ORDER BY o.updated_at DESC
            LIMIT ?
        """
        params.append(limit)
        with self.db.read() as conn:
            rows = conn.execute(sql, params).fetchall()
        return [
            {
                "eventId": r["event_id"],
                "destinationId": r["destination_id"],
                "destinationName": r["destination_name"],
                "adapterType": r["adapter_type"],
                "boundBaseUrl": redact_url(r["bound_base_url"]),
                "currentBaseUrl": redact_url(r["current_base_url"]),
                "urlDrifted": bool(
                    r["adapter_type"] != "local_only" and (r["current_base_url"] or "") != r["bound_base_url"]
                ),
                "idempotencyKey": r["idempotency_key"],
                "status": r["status"],
                "attemptCount": r["attempt_count"],
                "nextAttemptAt": r["next_attempt_at"],
                "lastHttpStatus": r["last_http_status"],
                "lastError": r["last_error"],
                "remoteReceipt": json.loads(r["remote_receipt_json"]) if r["remote_receipt_json"] else None,
                "acceptedAt": r["accepted_at"],
                "cameraId": r["camera_id"],
                "zoneName": r["zone_name"],
                "qrPayload": r["qr_payload"],
                "confirmedAt": r["confirmed_at"],
                "updatedAt": r["updated_at"],
            }
            for r in rows
        ]

    def get_outbox_summary(self) -> dict[str, int]:
        counts = {"queued": 0, "retrying": 0, "accepted": 0, "needs_review": 0, "skipped": 0}
        with self.db.read() as conn:
            for r in conn.execute("SELECT status, COUNT(*) AS cnt FROM delivery_outbox GROUP BY status").fetchall():
                counts[r["status"]] = int(r["cnt"])
        return counts

    def list_delivery_attempts(self, event_id: str, destination_id: str) -> list[dict[str, Any]]:
        with self.db.read() as conn:
            rows = conn.execute(
                """
                SELECT * FROM delivery_attempts
                WHERE event_id = ? AND destination_id = ?
                ORDER BY attempt_id ASC
                """,
                (event_id, destination_id),
            ).fetchall()
        return [dict(r) for r in rows]
