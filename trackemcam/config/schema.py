"""Pydantic schema models for TrackEmCam config and v1 observation events."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Annotated, Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SourceType = Literal["rtsp", "webcam", "video_file", "simulation"]
GeometryType = Literal["polygon", "rectangle"]
DetectorType = Literal["qr", "aruco"]
AdapterType = Literal["local_only", "http_receiver_v1", "generic_webhook", "mqtt"]
EventType = Literal["zone.entered", "zone.exited", "tracking.lost"]
OutboxStatus = Literal["queued", "retrying", "accepted", "needs_review", "skipped"]

_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def utc_now_iso() -> str:
    """Return current UTC timestamp formatted with millisecond precision and trailing Z."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class EvidenceSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    captureCrop: bool = True
    captureFrame: bool = False
    retentionDays: int = Field(default=14, ge=1, le=3650)
    storagePath: str = "data/evidence"


class GlobalSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["simulation", "local", "webhook"] = "simulation"
    globalPrefixFilter: str = ""
    evidence: EvidenceSettings = Field(default_factory=EvidenceSettings)


class SimulationSourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["simulation"] = "simulation"
    width: int = Field(default=1280, ge=320, le=3840)
    height: int = Field(default=720, ge=240, le=2160)
    fps: float = Field(default=15.0, ge=1.0, le=60.0)
    scenario: str = "gate_pass_demo"
    payloads: list[str] = Field(default_factory=lambda: ["TAG_00042", "TAG_00088"])


class RtspSourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["rtsp"] = "rtsp"
    url: str = Field(..., min_length=8)
    reconnectInitialSeconds: float = Field(default=1.0, ge=0.2, le=60.0)
    reconnectMaxSeconds: float = Field(default=30.0, ge=1.0, le=300.0)
    fpsCap: float = Field(default=15.0, ge=1.0, le=60.0)


class WebcamSourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["webcam"] = "webcam"
    deviceIndex: int = Field(default=0, ge=0, le=64)
    width: int = Field(default=1280, ge=320, le=3840)
    height: int = Field(default=720, ge=240, le=2160)
    fps: float = Field(default=15.0, ge=1.0, le=60.0)


class VideoFileSourceConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["video_file"] = "video_file"
    path: str = Field(..., min_length=1)
    loop: bool = True
    fpsCap: float = Field(default=15.0, ge=1.0, le=60.0)


SourceConfig = Annotated[
    SimulationSourceConfig | RtspSourceConfig | WebcamSourceConfig | VideoFileSourceConfig,
    Field(discriminator="type"),
]


class DetectorConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: DetectorType
    enabled: bool = True
    dictionary: str = "DICT_4X4_50"
    payloadPrefix: str = "ARUCO_"
    detectInverted: bool = True


class ZoneConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zoneId: str = Field(default_factory=lambda: str(uuid4()))
    name: str = Field(..., min_length=1, max_length=120)
    geometryType: GeometryType = "polygon"
    points: list[list[float]] = Field(..., min_length=3, max_length=64)
    colorHex: str = "#38bdf8"
    enabled: bool = True
    metadata: dict[str, Any] = Field(default_factory=dict)

    @field_validator("colorHex")
    @classmethod
    def validate_color(cls, v: str) -> str:
        if not _HEX_COLOR_RE.match(v):
            raise ValueError("colorHex must be a #RRGGBB hex string")
        return v.lower()

    @field_validator("points")
    @classmethod
    def validate_points(cls, pts: list[list[float]]) -> list[list[float]]:
        for pt in pts:
            if len(pt) != 2:
                raise ValueError("Each zone point must have exactly [x, y]")
            x, y = pt
            if not (0.0 <= x <= 1.0 and 0.0 <= y <= 1.0):
                raise ValueError("Zone points must be normalized within [0.0, 1.0]")
        return pts

    @model_validator(mode="after")
    def validate_rect_points(self) -> "ZoneConfig":
        if self.geometryType == "rectangle" and len(self.points) < 4:
            raise ValueError("Rectangle zones must define 4 corner points")
        return self


class CameraConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    cameraId: str = Field(..., min_length=1, max_length=80)
    name: str = Field(..., min_length=1, max_length=120)
    stationId: str = ""
    enabled: bool = True
    source: SourceConfig
    detectors: list[DetectorConfig] = Field(default_factory=lambda: [DetectorConfig(type="qr")])
    prefixFilter: str | None = None
    credentialRef: str | None = None
    zones: list[ZoneConfig] = Field(default_factory=list)


class RetryPolicyConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    maxAttempts: int = Field(default=10, ge=0, le=100)
    initialBackoffSeconds: float = Field(default=2.0, ge=0.1, le=300.0)
    maxBackoffSeconds: float = Field(default=300.0, ge=0.5, le=3600.0)
    jitterRatio: float = Field(default=0.2, ge=0.0, le=0.5)


class DestinationConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")

    destinationId: str = Field(..., min_length=1, max_length=80)
    name: str = Field(..., min_length=1, max_length=120)
    adapterType: AdapterType = "local_only"
    baseUrl: str | None = None
    enabled: bool = True
    tlsVerify: Literal[True] = True
    allowRedirects: Literal[False] = False
    timeoutSeconds: float = Field(default=10.0, ge=0.5, le=120.0)
    retryPolicy: RetryPolicyConfig = Field(default_factory=RetryPolicyConfig)
    credentialRef: str | None = None
    config: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_url_for_http(self) -> "DestinationConfig":
        if self.adapterType == "http_receiver_v1":
            if not self.baseUrl or not self.baseUrl.startswith(("https://", "http://")):
                raise ValueError("http_receiver_v1 destination requires an http(s) baseUrl")
        return self


class TrackEmCamConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_: Literal["trackemcam-config"] = Field(default="trackemcam-config", alias="schema")
    schemaVersion: Literal[1] = 1
    settings: GlobalSettings = Field(default_factory=GlobalSettings)
    cameras: list[CameraConfig] = Field(default_factory=list)
    destinations: list[DestinationConfig] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_unique_ids(self) -> "TrackEmCamConfig":
        cam_ids: set[str] = set()
        zone_ids: set[str] = set()
        dest_ids: set[str] = set()
        for cam in self.cameras:
            if cam.cameraId in cam_ids:
                raise ValueError(f"Duplicate cameraId: {cam.cameraId}")
            cam_ids.add(cam.cameraId)
            for z in cam.zones:
                if z.zoneId in zone_ids:
                    raise ValueError(f"Duplicate zoneId: {z.zoneId}")
                zone_ids.add(z.zoneId)
        for dest in self.destinations:
            if dest.destinationId in dest_ids:
                raise ValueError(f"Duplicate destinationId: {dest.destinationId}")
            dest_ids.add(dest.destinationId)
        return self


class ObservationEventV1(BaseModel):
    """Neutral v1 observation event schema."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    schema_: Literal["trackemcam-observation"] = Field(default="trackemcam-observation", alias="schema")
    schemaVersion: Literal[1] = 1
    eventId: str
    eventType: EventType
    cameraId: str
    cameraName: str
    stationId: str
    zoneId: str
    zoneName: str
    qrPayload: str
    observedAt: str
    confirmedAt: str
    configRevision: str
    evidenceReference: str | None = None

    def to_wire_dict(self) -> dict[str, Any]:
        return self.model_dump(by_alias=True)
