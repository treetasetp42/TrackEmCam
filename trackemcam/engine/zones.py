"""Normalized polygon/rectangle zone geometry, overlap checks, and state machine tracker."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable
from uuid import uuid4

from trackemcam.config.schema import CameraConfig, ObservationEventV1, ZoneConfig

from .detectors.base import TagDetection


def point_in_polygon(x: float, y: float, polygon: list[list[float]]) -> bool:
    """Ray-casting point-in-polygon test in normalized [0..1] coordinates."""
    n = len(polygon)
    if n < 3:
        return False
    inside = False
    j = n - 1
    for i in range(n):
        xi, yi = polygon[i]
        xj, yj = polygon[j]
        intersects = ((yi > y) != (yj > y)) and (x < (xj - xi) * (y - yi) / ((yj - yi) or 1e-12) + xi)
        if intersects:
            inside = not inside
        j = i
    return inside


def _bbox_of_polygon(points: list[list[float]]) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def find_overlapping_zones(zones: list[ZoneConfig]) -> list[dict[str, str]]:
    """Detect pairs of enabled zones whose interiors overlap (via bbox & sampled grid check)."""
    overlaps: list[dict[str, str]] = []
    enabled = [z for z in zones if z.enabled and len(z.points) >= 3]
    for i in range(len(enabled)):
        for j in range(i + 1, len(enabled)):
            a, b = enabled[i], enabled[j]
            ax1, ay1, ax2, ay2 = _bbox_of_polygon(a.points)
            bx1, by1, bx2, by2 = _bbox_of_polygon(b.points)
            ix1, iy1 = max(ax1, bx1), max(ay1, by1)
            ix2, iy2 = min(ax2, bx2), min(ay2, by2)
            if ix1 >= ix2 or iy1 >= iy2:
                continue
            # Sample a 7x7 grid across intersection bbox.
            found = False
            for gx in range(7):
                sx = ix1 + (ix2 - ix1) * (gx + 0.5) / 7.0
                for gy in range(7):
                    sy = iy1 + (iy2 - iy1) * (gy + 0.5) / 7.0
                    if point_in_polygon(sx, sy, a.points) and point_in_polygon(sx, sy, b.points):
                        found = True
                        break
                if found:
                    break
            if found:
                overlaps.append(
                    {
                        "zoneAId": a.zoneId,
                        "zoneAName": a.name,
                        "zoneBId": b.zoneId,
                        "zoneBName": b.name,
                        "message": f"Zones '{a.name}' and '{b.name}' overlap.",
                    }
                )
    return overlaps


@dataclass(slots=True)
class ZoneTransition:
    """Emitted physical zone event together with optional detection metadata for evidence."""

    event: ObservationEventV1
    detector_type: str
    detection: TagDetection | None = None


@dataclass(slots=True)
class _TrackState:
    payload: str
    detector_type: str
    zone_id: str
    zone_name: str
    first_seen_at: str
    last_seen_at: str
    last_seen_mono: float
    consecutive_hits: int = 1
    confirmed_inside: bool = False
    last_detection: TagDetection | None = None


class ZoneTracker:
    """Tracks tag presence across a camera's zones emitting entered/exited/lost events."""

    def __init__(
        self,
        camera: CameraConfig,
        *,
        config_revision: str,
        enter_confirm_frames: int = 2,
        exit_grace_seconds: float = 0.8,
        lost_timeout_seconds: float = 2.5,
    ) -> None:
        self.camera = camera
        self.config_revision = config_revision
        self.enter_confirm_frames = max(1, enter_confirm_frames)
        self.exit_grace_seconds = max(0.0, exit_grace_seconds)
        self.lost_timeout_seconds = max(self.exit_grace_seconds, lost_timeout_seconds)
        self._states: dict[tuple[str, str], _TrackState] = {}  # (zone_id, payload) -> state
        self._last_seen_anywhere: dict[str, float] = {}

    def update_config(self, camera: CameraConfig, config_revision: str) -> None:
        self.camera = camera
        self.config_revision = config_revision
        valid_zones = {z.zoneId for z in camera.zones if z.enabled}
        self._states = {k: v for k, v in self._states.items() if k[0] in valid_zones}

    def active_counts_by_zone(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for (zone_id, _), st in self._states.items():
            if st.confirmed_inside:
                counts[zone_id] = counts.get(zone_id, 0) + 1
        return counts

    def process_frame(
        self,
        detections: Iterable[TagDetection],
        *,
        timestamp_iso: str,
        monotonic_now: float,
    ) -> list[ZoneTransition]:
        transitions: list[ZoneTransition] = []
        active_zones = [z for z in self.camera.zones if z.enabled]
        seen_keys: set[tuple[str, str]] = set()
        seen_payloads: set[str] = set()

        for det in detections:
            seen_payloads.add(det.payload)
            self._last_seen_anywhere[det.payload] = monotonic_now
            cx, cy = det.center_norm
            for zone in active_zones:
                if point_in_polygon(cx, cy, zone.points):
                    key = (zone.zoneId, det.payload)
                    seen_keys.add(key)
                    st = self._states.get(key)
                    if st is None:
                        st = _TrackState(
                            payload=det.payload,
                            detector_type=det.detector_type,
                            zone_id=zone.zoneId,
                            zone_name=zone.name,
                            first_seen_at=timestamp_iso,
                            last_seen_at=timestamp_iso,
                            last_seen_mono=monotonic_now,
                            consecutive_hits=1,
                            confirmed_inside=False,
                            last_detection=det,
                        )
                        self._states[key] = st
                    else:
                        st.zone_name = zone.name
                        st.last_seen_at = timestamp_iso
                        st.last_seen_mono = monotonic_now
                        st.consecutive_hits += 1
                        st.last_detection = det

                    if not st.confirmed_inside and st.consecutive_hits >= self.enter_confirm_frames:
                        st.confirmed_inside = True
                        transitions.append(
                            ZoneTransition(
                                event=ObservationEventV1(
                                    eventId=str(uuid4()),
                                    eventType="zone.entered",
                                    cameraId=self.camera.cameraId,
                                    cameraName=self.camera.name,
                                    stationId=self.camera.stationId,
                                    zoneId=zone.zoneId,
                                    zoneName=zone.name,
                                    qrPayload=det.payload,
                                    observedAt=st.first_seen_at,
                                    confirmedAt=timestamp_iso,
                                    configRevision=self.config_revision,
                                    evidenceReference=None,
                                ),
                                detector_type=det.detector_type,
                                detection=det,
                            )
                        )

        # Check exits and tracking.lost for tracks not currently inside the zone.
        to_delete: list[tuple[str, str]] = []
        for key, st in self._states.items():
            if key in seen_keys:
                continue
            age = monotonic_now - st.last_seen_mono
            if not st.confirmed_inside:
                if age >= self.exit_grace_seconds:
                    to_delete.append(key)
                continue

            payload_visible_elsewhere = key[1] in seen_payloads
            if payload_visible_elsewhere and age >= self.exit_grace_seconds:
                transitions.append(
                    ZoneTransition(
                        event=ObservationEventV1(
                            eventId=str(uuid4()),
                            eventType="zone.exited",
                            cameraId=self.camera.cameraId,
                            cameraName=self.camera.name,
                            stationId=self.camera.stationId,
                            zoneId=st.zone_id,
                            zoneName=st.zone_name,
                            qrPayload=st.payload,
                            observedAt=st.last_seen_at,
                            confirmedAt=timestamp_iso,
                            configRevision=self.config_revision,
                            evidenceReference=None,
                        ),
                        detector_type=st.detector_type,
                        detection=st.last_detection,
                    )
                )
                to_delete.append(key)
            elif not payload_visible_elsewhere and age >= self.lost_timeout_seconds:
                transitions.append(
                    ZoneTransition(
                        event=ObservationEventV1(
                            eventId=str(uuid4()),
                            eventType="tracking.lost",
                            cameraId=self.camera.cameraId,
                            cameraName=self.camera.name,
                            stationId=self.camera.stationId,
                            zoneId=st.zone_id,
                            zoneName=st.zone_name,
                            qrPayload=st.payload,
                            observedAt=st.last_seen_at,
                            confirmedAt=timestamp_iso,
                            configRevision=self.config_revision,
                            evidenceReference=None,
                        ),
                        detector_type=st.detector_type,
                        detection=st.last_detection,
                    )
                )
                to_delete.append(key)

        for key in to_delete:
            self._states.pop(key, None)

        return transitions
