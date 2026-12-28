"""Tests for polygon/rectangle zone tracking, prefix filtering, and overlap detection."""

from __future__ import annotations

from trackemcam.config import CameraConfig, ZoneConfig
from trackemcam.config.schema import SimulationSourceConfig
from trackemcam.engine import ZoneTracker, find_overlapping_zones, point_in_polygon
from trackemcam.engine.detectors import TagDetection, matches_prefix_filter


def _det(payload: str, cx: float, cy: float) -> TagDetection:
    return TagDetection(
        detector_type="qr",
        payload=payload,
        corners_px=[],
        bbox_norm=(cx - 0.05, cy - 0.05, cx + 0.05, cy + 0.05),
        center_norm=(cx, cy),
    )


def test_prefix_filter_precedence() -> None:
    assert matches_prefix_filter("TAG_001", camera_prefix=None, global_prefix="TAG_") is True
    assert matches_prefix_filter("BOX_001", camera_prefix=None, global_prefix="TAG_") is False
    # Per-camera empty override allows all.
    assert matches_prefix_filter("BOX_001", camera_prefix="", global_prefix="TAG_") is True
    # Per-camera prefix overrides global.
    assert matches_prefix_filter("BOX_001", camera_prefix="BOX_", global_prefix="TAG_") is True
    assert matches_prefix_filter("TAG_001", camera_prefix="BOX_", global_prefix="TAG_") is False


def test_point_in_polygon_and_overlap() -> None:
    z1 = ZoneConfig(
        zoneId="11111111-1111-4111-8111-111111111111",
        name="A",
        geometryType="rectangle",
        points=[[0.1, 0.1], [0.5, 0.1], [0.5, 0.5], [0.1, 0.5]],
    )
    z2 = ZoneConfig(
        zoneId="22222222-2222-4222-8222-222222222222",
        name="B",
        geometryType="rectangle",
        points=[[0.4, 0.4], [0.8, 0.4], [0.8, 0.8], [0.4, 0.8]],
    )
    z3 = ZoneConfig(
        zoneId="33333333-3333-4333-8333-333333333333",
        name="C",
        geometryType="rectangle",
        points=[[0.82, 0.1], [0.95, 0.1], [0.95, 0.3], [0.82, 0.3]],
    )
    assert point_in_polygon(0.25, 0.25, z1.points) is True
    assert point_in_polygon(0.9, 0.9, z1.points) is False

    overlaps = find_overlapping_zones([z1, z2, z3])
    assert len(overlaps) == 1
    assert overlaps[0]["zoneAName"] == "A"
    assert overlaps[0]["zoneBName"] == "B"


def test_zone_entered_exited_and_tracking_lost() -> None:
    cam = CameraConfig(
        cameraId="cam-1",
        name="Cam 1",
        stationId="Area 1",
        source=SimulationSourceConfig(),
        zones=[
            ZoneConfig(
                zoneId="z-stable-uuid",
                name="Drop Zone A",
                geometryType="rectangle",
                points=[[0.1, 0.1], [0.5, 0.1], [0.5, 0.9], [0.1, 0.9]],
            )
        ],
    )
    tracker = ZoneTracker(
        cam,
        config_revision="rev001",
        enter_confirm_frames=2,
        exit_grace_seconds=0.5,
        lost_timeout_seconds=1.5,
    )

    # Frame 1: observed but not yet confirmed.
    assert tracker.process_frame([_det("TAG_1", 0.3, 0.5)], timestamp_iso="2026-12-28T05:00:00.000Z", monotonic_now=1.0) == []

    # Frame 2: confirmed zone.entered with observedAt preserved from frame 1.
    entered = tracker.process_frame([_det("TAG_1", 0.3, 0.5)], timestamp_iso="2026-12-28T05:00:00.200Z", monotonic_now=1.2)
    assert len(entered) == 1
    assert entered[0].event.eventType == "zone.entered"
    assert entered[0].event.observedAt == "2026-12-28T05:00:00.000Z"
    assert entered[0].event.confirmedAt == "2026-12-28T05:00:00.200Z"
    assert entered[0].event.zoneId == "z-stable-uuid"

    # Visible outside zone -> zone.exited after exit_grace_seconds.
    exited = tracker.process_frame([_det("TAG_1", 0.8, 0.5)], timestamp_iso="2026-12-28T05:00:00.900Z", monotonic_now=1.9)
    assert len(exited) == 1
    assert exited[0].event.eventType == "zone.exited"

    # Re-enter and vanish -> tracking.lost after lost_timeout_seconds.
    tracker.process_frame([_det("TAG_2", 0.3, 0.5)], timestamp_iso="2026-12-28T05:00:02.000Z", monotonic_now=3.0)
    tracker.process_frame([_det("TAG_2", 0.3, 0.5)], timestamp_iso="2026-12-28T05:00:02.100Z", monotonic_now=3.1)
    assert tracker.process_frame([], timestamp_iso="2026-12-28T05:00:03.000Z", monotonic_now=4.0) == []
    lost = tracker.process_frame([], timestamp_iso="2026-12-28T05:00:04.800Z", monotonic_now=5.8)
    assert len(lost) == 1
    assert lost[0].event.eventType == "tracking.lost"
    assert lost[0].event.qrPayload == "TAG_2"
