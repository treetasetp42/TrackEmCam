"""FastAPI application exposing TrackEmCam REST, MJPEG, WebSocket, and built console UI."""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import threading
import time
from collections import deque
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles

from trackemcam import __version__
from trackemcam.adapters import HttpReceiverV1Adapter, OutboxWorker
from trackemcam.config import (
    CameraConfig,
    DestinationConfig,
    SecretStore,
    TrackEmCamConfig,
    diff_configs,
    dpapi_supported,
    export_config_dict,
    is_dpapi_ref,
    load_config_dict,
    load_config_file,
    make_camera_dpapi_ref,
    redact_text,
    resolve_credential,
    utc_now_iso,
)
from trackemcam.config.schema import GlobalSettings
from trackemcam.config.secrets import RedactingLogFilter, redact_url
from trackemcam.engine import EngineManager, EvidenceStore, find_overlapping_zones
from trackemcam.storage import Database, Repository

DEFAULT_STATIC_DIR = Path(__file__).resolve().parent.parent / "web" / "static"


class RingBufferLogHandler(logging.Handler):
    """Keeps recent redacted log lines in memory for the Diagnostics console."""

    def __init__(self, max_entries: int = 200) -> None:
        super().__init__()
        self._buf: deque[dict[str, str]] = deque(maxlen=max_entries)
        self._lock = threading.Lock()
        self.addFilter(RedactingLogFilter())

    def emit(self, record: logging.LogRecord) -> None:
        msg = redact_text(record.getMessage())
        entry = {
            "timestamp": utc_now_iso(),
            "level": record.levelname,
            "logger": record.name,
            "message": msg,
        }
        with self._lock:
            self._buf.append(entry)

    def entries(self, limit: int = 100) -> list[dict[str, str]]:
        with self._lock:
            return list(self._buf)[-limit:]


class AppState:
    """Runtime container shared across FastAPI route handlers."""

    def __init__(
        self,
        *,
        db_path: Path,
        evidence_dir: Path,
        config_path: Path | None = None,
        auto_start_engine: bool = True,
        start_outbox_worker: bool = True,
        http_adapter: HttpReceiverV1Adapter | None = None,
    ) -> None:
        self.db_path = Path(db_path)
        self.evidence_dir = Path(evidence_dir)
        self.config_path = Path(config_path) if config_path else None
        self.auto_start_engine = auto_start_engine
        self.start_outbox_worker = start_outbox_worker

        self.log_handler = RingBufferLogHandler()
        root_logger = logging.getLogger("trackemcam")
        if not any(isinstance(h, RingBufferLogHandler) for h in root_logger.handlers):
            root_logger.addHandler(self.log_handler)
        root_logger.setLevel(logging.INFO)

        self.db = Database(self.db_path)
        self.repo = Repository(self.db)
        self.secret_store = SecretStore(self.db_path.parent / "secrets.dpapi.json")

        # Seed database from config file on first run (when no cameras/destinations exist).
        existing = self.repo.load_config()
        if not existing.cameras and not existing.destinations and self.config_path and self.config_path.exists():
            seed_cfg = load_config_file(self.config_path)
            self.repo.apply_config(seed_cfg)

        cfg = self.repo.load_config()
        self.evidence_store = EvidenceStore(self.evidence_dir, cfg.settings.evidence)
        self.http_adapter = http_adapter or HttpReceiverV1Adapter()
        self.outbox_worker = OutboxWorker(self.repo, http_adapter=self.http_adapter)
        self._event_subscribers: set[asyncio.Queue[dict[str, Any]]] = set()
        self._loop: asyncio.AbstractEventLoop | None = None
        self.engine = EngineManager(
            self.repo,
            self.evidence_store,
            on_event=self._on_engine_event,
            secret_resolver=self.resolve_secret,
        )
        self.started_at = utc_now_iso()

    def resolve_secret(self, credential_ref: str | None) -> str | None:
        return resolve_credential(credential_ref, secret_store=self.secret_store)

    def credential_status(self, credential_ref: str | None) -> dict[str, Any]:
        if not credential_ref:
            return {"present": False, "backend": "none"}
        backend = "dpapi" if is_dpapi_ref(credential_ref) else "env"
        try:
            present = bool(self.resolve_secret(credential_ref))
        except ValueError:
            present = False
        return {"present": present, "backend": backend}

    def _on_engine_event(self, payload: dict[str, Any]) -> None:
        loop = self._loop
        if loop is None or loop.is_closed():
            return
        for q in list(self._event_subscribers):
            loop.call_soon_threadsafe(self._safe_put, q, payload)

    @staticmethod
    def _safe_put(q: asyncio.Queue[dict[str, Any]], payload: dict[str, Any]) -> None:
        try:
            if q.full():
                q.get_nowait()
            q.put_nowait(payload)
        except asyncio.QueueEmpty:
            pass
        except asyncio.QueueFull:
            pass

    def startup(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop
        self.evidence_store.purge_expired(self.repo)
        if self.start_outbox_worker:
            self.outbox_worker.start()
        if self.auto_start_engine:
            self.engine.start_all()

    def shutdown(self) -> None:
        self.engine.stop_all()
        self.outbox_worker.stop()
        self.db.close()

    def health_snapshot(self) -> dict[str, Any]:
        cfg = self.repo.load_config()
        cams = self.engine.camera_statuses()
        outbox = self.repo.get_outbox_summary()
        disk = shutil.disk_usage(self.db_path.parent)
        load1 = os.getloadavg()[0] if hasattr(os, "getloadavg") else 0.0
        any_webhook = any(d.enabled and d.adapterType == "http_receiver_v1" for d in cfg.destinations)
        any_live_hw = any(c["enabled"] and not c["isSimulated"] for c in cams)
        if any_webhook:
            mode = "WEBHOOK"
        elif any_live_hw:
            mode = "LOCAL"
        else:
            mode = "SIM"

        return {
            "app": "TrackEmCam",
            "version": __version__,
            "mode": mode,
            "configuredMode": cfg.settings.mode,
            "configRevision": self.repo.get_config_revision(),
            "utcNow": utc_now_iso(),
            "startedAt": self.started_at,
            "cameras": {
                "total": len(cams),
                "enabled": sum(1 for c in cams if c["enabled"]),
                "live": sum(1 for c in cams if c["state"] == "live"),
                "degraded": sum(1 for c in cams if c["state"] == "degraded"),
                "error": sum(1 for c in cams if c["state"] == "error"),
                "simulated": sum(1 for c in cams if c["isSimulated"]),
            },
            "outbox": outbox,
            "webhookConfigured": any_webhook,
            "diskFreeGb": round(disk.free / (1024**3), 1),
            "loadAvg1m": round(load1, 2),
        }


def create_app(
    *,
    db_path: str | Path = "data/trackemcam.sqlite3",
    evidence_dir: str | Path = "data/evidence",
    config_path: str | Path | None = "config/config.example.json",
    static_dir: str | Path | None = None,
    auto_start_engine: bool = True,
    start_outbox_worker: bool = True,
    http_adapter: HttpReceiverV1Adapter | None = None,
) -> FastAPI:
    state = AppState(
        db_path=Path(db_path),
        evidence_dir=Path(evidence_dir),
        config_path=Path(config_path) if config_path else None,
        auto_start_engine=auto_start_engine,
        start_outbox_worker=start_outbox_worker,
        http_adapter=http_adapter,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        state.startup(asyncio.get_running_loop())
        try:
            yield
        finally:
            state.shutdown()

    app = FastAPI(title="TrackEmCam", version=__version__, lifespan=lifespan)
    app.state.trackemcam = state

    # ------------------------------------------------------------------
    # Health & Diagnostics
    # ------------------------------------------------------------------
    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        return state.health_snapshot()

    @app.get("/api/diagnostics")
    def api_diagnostics() -> dict[str, Any]:
        cfg = state.repo.load_config()
        cred_checks: list[dict[str, Any]] = []
        for c in cfg.cameras:
            if c.credentialRef:
                st = state.credential_status(c.credentialRef)
                cred_checks.append(
                    {
                        "scope": f"camera:{c.cameraId}",
                        "credentialRef": c.credentialRef,
                        "present": st["present"],
                        "backend": st["backend"],
                    }
                )
        for d in cfg.destinations:
            if d.credentialRef:
                st = state.credential_status(d.credentialRef)
                cred_checks.append(
                    {
                        "scope": f"destination:{d.destinationId}",
                        "credentialRef": d.credentialRef,
                        "present": st["present"],
                        "backend": st["backend"],
                    }
                )
        return {
            "health": state.health_snapshot(),
            "database": state.db.diagnostics(),
            "cameras": state.engine.camera_statuses(),
            "credentials": cred_checks,
            "logs": state.log_handler.entries(limit=120),
        }

    # ------------------------------------------------------------------
    # Config Import / Export (strictly secret-free)
    # ------------------------------------------------------------------
    @app.get("/api/config")
    def api_get_config() -> dict[str, Any]:
        cfg = state.repo.load_config()
        return {
            "configRevision": state.repo.get_config_revision(),
            "config": export_config_dict(cfg),
            "pendingOutboxByDestination": state.repo.pending_outbox_counts_by_destination(),
        }

    @app.post("/api/config/export")
    def api_export_config() -> JSONResponse:
        cfg = state.repo.load_config()
        return JSONResponse(
            content=export_config_dict(cfg),
            headers={"Content-Disposition": 'attachment; filename="trackemcam-config.json"'},
        )

    @app.post("/api/config/diff")
    async def api_diff_config(request: Request) -> dict[str, Any]:
        raw = await request.json()
        try:
            incoming = load_config_dict(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        current = state.repo.load_config()
        return diff_configs(current, incoming, state.repo.pending_outbox_counts_by_destination())

    @app.post("/api/config/import")
    async def api_import_config(request: Request) -> dict[str, Any]:
        raw = await request.json()
        try:
            incoming = load_config_dict(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        current = state.repo.load_config()
        diff = diff_configs(current, incoming, state.repo.pending_outbox_counts_by_destination())
        revision = state.repo.apply_config(incoming)
        state.evidence_store.settings = incoming.settings.evidence
        state.engine.sync_from_db()
        return {"ok": True, "configRevision": revision, "diff": diff}

    @app.put("/api/settings")
    async def api_update_settings(request: Request) -> dict[str, Any]:
        raw = await request.json()
        try:
            incoming_settings = GlobalSettings.model_validate(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        cfg = state.repo.load_config()
        cfg.settings = incoming_settings
        revision = state.repo.apply_config(cfg)
        state.evidence_store.settings = incoming_settings.evidence
        state.engine.sync_from_db()
        return {"ok": True, "configRevision": revision, "settings": incoming_settings.model_dump(mode="json")}

    # ------------------------------------------------------------------
    # Cameras & Zones
    # ------------------------------------------------------------------
    @app.get("/api/cameras")
    def api_list_cameras() -> list[dict[str, Any]]:
        cfg = state.repo.load_config()
        runtime = {s["cameraId"]: s for s in state.engine.camera_statuses()}
        out: list[dict[str, Any]] = []
        for cam in cfg.cameras:
            d = cam.model_dump(mode="json")
            if d["source"]["type"] == "rtsp":
                d["source"]["url"] = redact_url(d["source"]["url"])
            cred = state.credential_status(cam.credentialRef)
            d["credentialPresent"] = cred["present"]
            d["credentialBackend"] = cred["backend"]
            d["dpapiSupported"] = dpapi_supported()
            d["runtime"] = runtime.get(cam.cameraId)
            d["zoneOverlaps"] = find_overlapping_zones(cam.zones)
            out.append(d)
        return out

    @app.put("/api/cameras/{camera_id}/credentials")
    async def api_set_camera_credentials(camera_id: str, request: Request) -> dict[str, Any]:
        if not dpapi_supported():
            raise HTTPException(status_code=501, detail="Local DPAPI credential storage is only supported on Windows.")
        cfg = state.repo.load_config()
        cam = next((c for c in cfg.cameras if c.cameraId == camera_id), None)
        if not cam:
            raise HTTPException(status_code=404, detail="Camera not found")
        raw = await request.json()
        username = str(raw.get("username") or "").strip()
        password = str(raw.get("password") or "")
        if not password:
            raise HTTPException(status_code=400, detail="Password is required.")
        secret_value = f"{username}:{password}" if username else password
        ref = make_camera_dpapi_ref(camera_id)
        try:
            state.secret_store.set_secret(ref, secret_value)
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Failed to protect credential: {exc}") from exc
        cam.credentialRef = ref
        revision = state.repo.upsert_camera(cam)
        state.engine.sync_from_db()
        return {
            "ok": True,
            "cameraId": camera_id,
            "credentialRef": ref,
            "credentialPresent": True,
            "credentialBackend": "dpapi",
            "configRevision": revision,
        }

    @app.delete("/api/cameras/{camera_id}/credentials")
    def api_delete_camera_credentials(camera_id: str) -> dict[str, Any]:
        cfg = state.repo.load_config()
        cam = next((c for c in cfg.cameras if c.cameraId == camera_id), None)
        if not cam:
            raise HTTPException(status_code=404, detail="Camera not found")
        if cam.credentialRef and is_dpapi_ref(cam.credentialRef):
            state.secret_store.delete_secret(cam.credentialRef)
        cam.credentialRef = None
        revision = state.repo.upsert_camera(cam)
        state.engine.sync_from_db()
        return {
            "ok": True,
            "cameraId": camera_id,
            "credentialRef": None,
            "credentialPresent": False,
            "credentialBackend": "none",
            "configRevision": revision,
        }

    @app.post("/api/cameras", status_code=201)
    async def api_create_camera(request: Request) -> dict[str, Any]:
        raw = await request.json()
        try:
            cam = CameraConfig.model_validate(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        revision = state.repo.upsert_camera(cam)
        state.engine.sync_from_db()
        return {"ok": True, "cameraId": cam.cameraId, "configRevision": revision, "zoneOverlaps": find_overlapping_zones(cam.zones)}

    @app.put("/api/cameras/{camera_id}")
    async def api_update_camera(camera_id: str, request: Request) -> dict[str, Any]:
        raw = await request.json()
        raw["cameraId"] = camera_id
        try:
            cam = CameraConfig.model_validate(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        revision = state.repo.upsert_camera(cam)
        state.engine.sync_from_db()
        return {"ok": True, "cameraId": cam.cameraId, "configRevision": revision, "zoneOverlaps": find_overlapping_zones(cam.zones)}

    @app.post("/api/cameras/{camera_id}/clone", status_code=201)
    def api_clone_camera(camera_id: str) -> dict[str, Any]:
        cfg = state.repo.load_config()
        src_cam = next((c for c in cfg.cameras if c.cameraId == camera_id), None)
        if not src_cam:
            raise HTTPException(status_code=404, detail="Camera not found")
        new_id = f"{camera_id}-copy-{uuid4().hex[:4]}"
        cloned = src_cam.model_copy(deep=True)
        cloned.cameraId = new_id
        cloned.name = f"{src_cam.name} (Copy)"
        for z in cloned.zones:
            z.zoneId = str(uuid4())
        revision = state.repo.upsert_camera(cloned)
        state.engine.sync_from_db()
        return {"ok": True, "cameraId": new_id, "configRevision": revision}

    @app.post("/api/cameras/{camera_id}/start")
    def api_start_camera(camera_id: str) -> dict[str, Any]:
        if not state.engine.start_camera(camera_id):
            raise HTTPException(status_code=404, detail="Camera not found")
        return {"ok": True, "cameraId": camera_id, "action": "started"}

    @app.post("/api/cameras/{camera_id}/stop")
    def api_stop_camera(camera_id: str) -> dict[str, Any]:
        if not state.engine.stop_camera(camera_id):
            raise HTTPException(status_code=404, detail="Camera not found")
        return {"ok": True, "cameraId": camera_id, "action": "stopped"}

    @app.post("/api/engine/start")
    def api_start_all() -> dict[str, Any]:
        state.engine.start_all()
        return {"ok": True, "action": "start_all"}

    @app.post("/api/engine/stop")
    def api_stop_all() -> dict[str, Any]:
        state.engine.stop_all()
        return {"ok": True, "action": "stop_all"}

    @app.get("/api/cameras/{camera_id}/frame.jpg")
    def api_camera_frame(camera_id: str) -> Response:
        jpg = state.engine.get_latest_jpeg(camera_id)
        if not jpg:
            raise HTTPException(status_code=404, detail="No frame available yet")
        return Response(content=jpg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    @app.get("/api/cameras/{camera_id}/stream")
    async def api_camera_stream(camera_id: str) -> StreamingResponse:
        async def generate():
            last_sent: bytes | None = None
            while True:
                jpg = state.engine.get_latest_jpeg(camera_id)
                if jpg and jpg is not last_sent:
                    last_sent = jpg
                    yield (
                        b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                        + str(len(jpg)).encode("ascii")
                        + b"\r\n\r\n"
                        + jpg
                        + b"\r\n"
                    )
                await asyncio.sleep(0.08)

        return StreamingResponse(
            generate(),
            media_type="multipart/x-mixed-replace; boundary=frame",
            headers={"Cache-Control": "no-store"},
        )

    # ------------------------------------------------------------------
    # Events & Evidence
    # ------------------------------------------------------------------
    @app.get("/api/events")
    def api_list_events(
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
        cameraId: str | None = None,
        zoneId: str | None = None,
        q: str | None = None,
        deliveryStatus: str | None = None,
    ) -> list[dict[str, Any]]:
        return state.repo.list_events(
            limit=limit,
            offset=offset,
            camera_id=cameraId,
            zone_id=zoneId,
            payload_query=q,
            delivery_status=deliveryStatus,
        )

    @app.get("/api/evidence/{evidence_id}")
    def api_get_evidence(evidence_id: str) -> Response:
        meta = state.repo.get_evidence(evidence_id)
        if not meta:
            raise HTTPException(status_code=404, detail="Evidence not found")
        if meta.get("purged_at"):
            raise HTTPException(status_code=410, detail="Evidence expired and purged")
        data = state.evidence_store.read_bytes(meta["relative_path"])
        if data is None:
            raise HTTPException(status_code=404, detail="Evidence file missing on disk")
        return Response(
            content=data,
            media_type=meta["mime_type"],
            headers={"X-Evidence-Sha256": meta["sha256"], "Cache-Control": "private, max-age=3600"},
        )

    # ------------------------------------------------------------------
    # Destinations & Delivery Outbox
    # ------------------------------------------------------------------
    @app.get("/api/destinations")
    def api_list_destinations() -> list[dict[str, Any]]:
        cfg = state.repo.load_config()
        pending = state.repo.pending_outbox_counts_by_destination()
        out = []
        for d in cfg.destinations:
            item = d.model_dump(mode="json")
            item["pendingCount"] = pending.get(d.destinationId, 0)
            item["credentialPresent"] = bool(resolve_credential(d.credentialRef)) if d.credentialRef else False
            out.append(item)
        return out

    @app.put("/api/destinations/{destination_id}")
    async def api_update_destination(destination_id: str, request: Request) -> dict[str, Any]:
        raw = await request.json()
        raw["destinationId"] = destination_id
        try:
            dest = DestinationConfig.model_validate(raw)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        current = state.repo.load_config()
        old = next((d for d in current.destinations if d.destinationId == destination_id), None)
        pending = state.repo.pending_outbox_counts_by_destination().get(destination_id, 0)
        warnings: list[str] = []
        if old and old.baseUrl != dest.baseUrl and pending > 0:
            warnings.append(
                f"{pending} pending outbox item(s) remain bound to the previous URL ({redact_url(old.baseUrl)})."
            )
        revision = state.repo.upsert_destination(dest)
        return {"ok": True, "destinationId": destination_id, "configRevision": revision, "warnings": warnings}

    @app.post("/api/destinations/{destination_id}/probe")
    def api_probe_destination(destination_id: str) -> dict[str, Any]:
        cfg = state.repo.load_config()
        dest = next((d for d in cfg.destinations if d.destinationId == destination_id), None)
        if not dest:
            raise HTTPException(status_code=404, detail="Destination not found")
        if dest.adapterType != "http_receiver_v1" or not dest.baseUrl:
            return {"ok": True, "adapterType": dest.adapterType, "message": "Local adapter requires no network probe."}
        return state.http_adapter.probe_capabilities(
            base_url=dest.baseUrl,
            timeout_seconds=dest.timeoutSeconds,
            credential_ref=dest.credentialRef,
        )

    @app.get("/api/outbox")
    def api_list_outbox(status: str | None = None, limit: int = Query(default=200, ge=1, le=500)) -> dict[str, Any]:
        return {
            "summary": state.repo.get_outbox_summary(),
            "items": state.repo.list_outbox(status=status, limit=limit),
        }

    @app.get("/api/outbox/{event_id}/{destination_id}/attempts")
    def api_list_attempts(event_id: str, destination_id: str) -> list[dict[str, Any]]:
        return state.repo.list_delivery_attempts(event_id, destination_id)

    @app.post("/api/outbox/{event_id}/{destination_id}/retry")
    def api_retry_outbox(event_id: str, destination_id: str) -> dict[str, Any]:
        if not state.repo.requeue_outbox_item(event_id, destination_id):
            raise HTTPException(status_code=404, detail="Outbox item not in retryable/review state")
        processed = state.outbox_worker.process_once(limit=5)
        return {"ok": True, "processed": processed}

    @app.post("/api/outbox/{event_id}/{destination_id}/review")
    def api_review_outbox(event_id: str, destination_id: str) -> dict[str, Any]:
        if not state.repo.mark_outbox_reviewed(event_id, destination_id):
            raise HTTPException(status_code=404, detail="Outbox item not in reviewable state")
        return {"ok": True}

    @app.post("/api/outbox/{event_id}/{destination_id}/check-receipt")
    def api_check_receipt(event_id: str, destination_id: str) -> dict[str, Any]:
        items = state.repo.list_outbox(limit=500)
        item = next((i for i in items if i["eventId"] == event_id and i["destinationId"] == destination_id), None)
        if not item:
            raise HTTPException(status_code=404, detail="Outbox item not found")
        if item["adapterType"] != "http_receiver_v1":
            raise HTTPException(status_code=400, detail="Receipt check applies only to http_receiver_v1 destinations")
        cfg = state.repo.load_config()
        dest = next((d for d in cfg.destinations if d.destinationId == destination_id), None)
        # Always query the bound URL recorded when the outbox item was enqueued!
        raw_outbox = state.repo.db.read()
        with raw_outbox as conn:
            row = conn.execute(
                "SELECT bound_base_url, attempt_count FROM delivery_outbox WHERE event_id = ? AND destination_id = ?",
                (event_id, destination_id),
            ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Outbox row missing")
        result = state.http_adapter.check_receipt(
            base_url=row["bound_base_url"],
            event_id=event_id,
            timeout_seconds=dest.timeoutSeconds if dest else 10.0,
            credential_ref=dest.credentialRef if dest else None,
        )
        new_status = "accepted" if result.outcome == "receipt_confirmed" else item["status"]
        secret = resolve_credential(dest.credentialRef) if (dest and dest.credentialRef) else None
        state.repo.record_delivery_attempt(
            event_id=event_id,
            destination_id=destination_id,
            attempt_number=int(row["attempt_count"]),
            request_method="GET",
            request_url=result.request_url,
            started_at=result.started_at,
            completed_at=result.completed_at,
            duration_ms=result.duration_ms,
            http_status=result.http_status,
            outcome=result.outcome,
            new_status=new_status,
            error_detail=result.error_detail,
            response_snippet=result.response_snippet,
            remote_receipt=result.remote_receipt,
            secrets_to_redact=(secret,) if secret else (),
        )
        return {
            "ok": result.outcome == "receipt_confirmed",
            "outcome": result.outcome,
            "httpStatus": result.http_status,
            "receipt": result.remote_receipt,
            "error": result.error_detail,
        }

    # ------------------------------------------------------------------
    # Live WebSocket stream (camera telemetry + events + queue summary)
    # ------------------------------------------------------------------
    @app.websocket("/ws/live")
    async def ws_live(websocket: WebSocket) -> None:
        await websocket.accept()
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=50)
        state._event_subscribers.add(q)
        try:
            while True:
                events: list[dict[str, Any]] = []
                while not q.empty():
                    events.append(q.get_nowait())
                await websocket.send_json(
                    {
                        "type": "tick",
                        "health": state.health_snapshot(),
                        "cameras": state.engine.camera_statuses(),
                        "events": events,
                    }
                )
                await asyncio.sleep(0.35)
        except WebSocketDisconnect:
            pass
        finally:
            state._event_subscribers.discard(q)

    # ------------------------------------------------------------------
    # Built Vite + React + Tailwind static bundle
    # ------------------------------------------------------------------
    resolved_static = Path(static_dir) if static_dir else DEFAULT_STATIC_DIR
    if resolved_static.exists() and (resolved_static / "index.html").exists():
        assets_dir = resolved_static / "assets"
        if assets_dir.exists():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/{full_path:path}")
        def serve_spa(full_path: str) -> Response:
            if full_path.startswith("api/") or full_path.startswith("ws/"):
                raise HTTPException(status_code=404, detail="Not found")
            candidate = (resolved_static / full_path).resolve()
            if full_path and resolved_static.resolve() in candidate.parents and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(resolved_static / "index.html"))

    return app
