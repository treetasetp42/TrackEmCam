"""Background camera engine manager orchestrating sources, detectors, zones, and evidence."""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any, Callable

import cv2

from trackemcam.config.schema import CameraConfig, TrackEmCamConfig, utc_now_iso
from trackemcam.storage.repositories import Repository

from .detectors import BaseDetector, TagDetection, build_detectors, matches_prefix_filter
from .evidence import EvidenceStore
from .sources import BaseSource, create_source
from .zones import ZoneTracker

logger = logging.getLogger(__name__)


@dataclass
class CameraRuntimeState:
    camera_id: str
    running: bool = False
    state: str = "idle"  # idle | live | degraded | error | disabled
    is_simulated: bool = False
    fps: float = 0.0
    latency_ms: float = 0.0
    active_tags: int = 0
    last_frame_at: str | None = None
    last_error: str | None = None
    latest_jpeg: bytes | None = None
    latest_detections: list[dict[str, Any]] = field(default_factory=list)
    latest_filtered: list[dict[str, str]] = field(default_factory=list)
    active_zone_counts: dict[str, int] = field(default_factory=dict)
    zone_pulse_at: dict[str, float] = field(default_factory=dict)


class CameraRunner:
    """Runs a single camera pipeline on a background thread."""

    def __init__(
        self,
        camera: CameraConfig,
        *,
        global_prefix: str,
        config_revision: str,
        repo: Repository,
        evidence_store: EvidenceStore,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        secret_resolver: Callable[[str | None], str | None] | None = None,
    ) -> None:
        self.camera = camera
        self.global_prefix = global_prefix
        self.config_revision = config_revision
        self.repo = repo
        self.evidence_store = evidence_store
        self.on_event = on_event
        self.secret_resolver = secret_resolver

        self._lock = threading.RLock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._source: BaseSource | None = None
        self._detectors: list[BaseDetector] = build_detectors(camera.detectors)
        self._tracker = ZoneTracker(camera, config_revision=config_revision)
        self.state = CameraRuntimeState(
            camera_id=camera.cameraId,
            state="disabled" if not camera.enabled else "idle",
            is_simulated=(camera.source.type == "simulation"),
        )

    def start(self) -> None:
        with self._lock:
            if not self.camera.enabled:
                self.state.state = "disabled"
                return
            if self._thread and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._source = create_source(self.camera, secret_resolver=self.secret_resolver)
            self._thread = threading.Thread(
                target=self._run_loop, name=f"cam-{self.camera.cameraId}", daemon=True
            )
            self.state.running = True
            self.state.state = "live"
            self._thread.start()

    def stop(self) -> None:
        with self._lock:
            self._stop_event.set()
            thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=3.0)
        with self._lock:
            if self._source is not None:
                self._source.close()
                self._source = None
            self.state.running = False
            self.state.state = "disabled" if not self.camera.enabled else "idle"
            self.state.fps = 0.0
            self.state.active_tags = 0

    def update_config(self, camera: CameraConfig, *, global_prefix: str, config_revision: str) -> None:
        with self._lock:
            source_changed = (
                self.camera.source.model_dump(mode="json") != camera.source.model_dump(mode="json")
                or self.camera.credentialRef != camera.credentialRef
            )
            self.camera = camera
            self.global_prefix = global_prefix
            self.config_revision = config_revision
            self._detectors = build_detectors(camera.detectors)
            self._tracker.update_config(camera, config_revision)
            self.state.is_simulated = camera.source.type == "simulation"
            was_running = self.state.running
        if was_running and (source_changed or not camera.enabled):
            self.stop()
            if camera.enabled:
                self.start()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            now_mono = time.monotonic()
            pulsing_zones = [
                zid for zid, ts in self.state.zone_pulse_at.items() if now_mono - ts < 1.8
            ]
            return {
                "cameraId": self.camera.cameraId,
                "name": self.camera.name,
                "stationId": self.camera.stationId,
                "enabled": self.camera.enabled,
                "running": self.state.running,
                "state": self.state.state,
                "sourceType": self.camera.source.type,
                "isSimulated": self.state.is_simulated,
                "fps": round(self.state.fps, 1),
                "latencyMs": round(self.state.latency_ms, 1),
                "activeTags": self.state.active_tags,
                "lastFrameAt": self.state.last_frame_at,
                "lastError": self.state.last_error,
                "detections": list(self.state.latest_detections),
                "filteredDetections": list(self.state.latest_filtered),
                "activeZoneCounts": dict(self.state.active_zone_counts),
                "pulsingZones": pulsing_zones,
            }

    def latest_jpeg(self) -> bytes | None:
        with self._lock:
            return self.state.latest_jpeg

    def _run_loop(self) -> None:
        assert self._source is not None
        try:
            self._source.open()
        except Exception as exc:
            with self._lock:
                self.state.state = "error"
                self.state.last_error = str(exc)
            logger.exception("[%s] failed to open source", self.camera.cameraId)
            return

        frame_times: deque[float] = deque(maxlen=30)
        while not self._stop_event.is_set():
            t0 = time.monotonic()
            frame = self._source.read()
            if frame is None:
                with self._lock:
                    self.state.state = "degraded"
                    snap = self._source.status_snapshot() if self._source else {}
                    self.state.last_error = str(snap.get("lastError") or "Waiting for frame")
                if self._stop_event.wait(0.1):
                    break
                continue

            detections: list[TagDetection] = []
            filtered_out: list[dict[str, str]] = []
            with self._lock:
                detectors = list(self._detectors)
                cam_prefix = self.camera.prefixFilter
                glob_prefix = self.global_prefix
            for det in detectors:
                for item in det.detect(frame.image):
                    if matches_prefix_filter(item.payload, camera_prefix=cam_prefix, global_prefix=glob_prefix):
                        detections.append(item)
                    else:
                        filtered_out.append({"detectorType": item.detector_type, "payload": item.payload})

            mono_now = time.monotonic()
            transitions = self._tracker.process_frame(
                detections, timestamp_iso=frame.timestamp_iso, monotonic_now=mono_now
            )

            for tr in transitions:
                bbox = tr.detection.bbox_norm if tr.detection else None
                ev_items = self.evidence_store.save_snapshots(
                    frame.image, event_id=tr.event.eventId, bbox_norm=bbox
                )
                if ev_items:
                    tr.event.evidenceReference = ev_items[0]["evidence_id"]
                self.repo.record_event(tr.event, detector_type=tr.detector_type, evidence_items=ev_items)
                if tr.event.eventType == "zone.entered":
                    with self._lock:
                        self.state.zone_pulse_at[tr.event.zoneId] = mono_now
                if self.on_event is not None:
                    self.on_event(
                        {
                            "event": tr.event.to_wire_dict(),
                            "detectorType": tr.detector_type,
                            "evidence": ev_items,
                        }
                    )

            ok, jpg_buf = cv2.imencode(".jpg", frame.image, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
            jpg_bytes = jpg_buf.tobytes() if ok else None

            t1 = time.monotonic()
            frame_times.append(t1)
            fps = 0.0
            if len(frame_times) >= 2:
                span = frame_times[-1] - frame_times[0]
                if span > 0:
                    fps = (len(frame_times) - 1) / span

            with self._lock:
                self.state.state = "live"
                self.state.fps = fps
                self.state.latency_ms = (t1 - t0) * 1000.0
                self.state.active_tags = len(detections)
                self.state.last_frame_at = frame.timestamp_iso
                self.state.last_error = None
                if jpg_bytes is not None:
                    self.state.latest_jpeg = jpg_bytes
                self.state.active_zone_counts = self._tracker.active_counts_by_zone()
                self.state.latest_filtered = filtered_out
                self.state.latest_detections = [
                    {
                        "detectorType": d.detector_type,
                        "payload": d.payload,
                        "bbox": list(d.bbox_norm),
                        "center": list(d.center_norm),
                    }
                    for d in detections
                ]


class EngineManager:
    """Manages all configured camera runners."""

    def __init__(
        self,
        repo: Repository,
        evidence_store: EvidenceStore,
        *,
        on_event: Callable[[dict[str, Any]], None] | None = None,
        secret_resolver: Callable[[str | None], str | None] | None = None,
    ) -> None:
        self.repo = repo
        self.evidence_store = evidence_store
        self.on_event = on_event
        self.secret_resolver = secret_resolver
        self._lock = threading.RLock()
        self._runners: dict[str, CameraRunner] = {}
        self.sync_from_db()

    def sync_from_db(self) -> None:
        cfg = self.repo.load_config()
        rev = self.repo.get_config_revision()
        self._apply_config(cfg, rev)

    def _apply_config(self, cfg: TrackEmCamConfig, rev: str) -> None:
        with self._lock:
            seen: set[str] = set()
            for cam in cfg.cameras:
                seen.add(cam.cameraId)
                if cam.cameraId in self._runners:
                    self._runners[cam.cameraId].update_config(
                        cam, global_prefix=cfg.settings.globalPrefixFilter, config_revision=rev
                    )
                else:
                    self._runners[cam.cameraId] = CameraRunner(
                        cam,
                        global_prefix=cfg.settings.globalPrefixFilter,
                        config_revision=rev,
                        repo=self.repo,
                        evidence_store=self.evidence_store,
                        on_event=self.on_event,
                        secret_resolver=self.secret_resolver,
                    )
            for stale_id in list(self._runners.keys() - seen):
                self._runners[stale_id].stop()
                del self._runners[stale_id]

    def start_all(self) -> None:
        with self._lock:
            runners = list(self._runners.values())
        for r in runners:
            r.start()

    def stop_all(self) -> None:
        with self._lock:
            runners = list(self._runners.values())
        for r in runners:
            r.stop()

    def start_camera(self, camera_id: str) -> bool:
        with self._lock:
            runner = self._runners.get(camera_id)
        if not runner:
            return False
        runner.start()
        return True

    def stop_camera(self, camera_id: str) -> bool:
        with self._lock:
            runner = self._runners.get(camera_id)
        if not runner:
            return False
        runner.stop()
        return True

    def camera_statuses(self) -> list[dict[str, Any]]:
        with self._lock:
            runners = list(self._runners.values())
        return [r.snapshot() for r in runners]

    def get_latest_jpeg(self, camera_id: str) -> bytes | None:
        with self._lock:
            runner = self._runners.get(camera_id)
        if not runner:
            return None
        return runner.latest_jpeg()
