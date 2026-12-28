"""Camera source factory and exports."""

from trackemcam.config.schema import (
    CameraConfig,
    RtspSourceConfig,
    SimulationSourceConfig,
    VideoFileSourceConfig,
    WebcamSourceConfig,
)

from .base import BaseSource, CameraFrame
from .capture import RtspSource, SecretResolver, VideoFileSource, WebcamSource
from .simulation import SimulationSource


def create_source(camera: CameraConfig, *, secret_resolver: SecretResolver | None = None) -> BaseSource:
    src = camera.source
    if isinstance(src, SimulationSourceConfig):
        return SimulationSource(camera.cameraId, src)
    if isinstance(src, RtspSourceConfig):
        return RtspSource(
            camera.cameraId,
            src,
            credential_ref=camera.credentialRef,
            secret_resolver=secret_resolver,
        )
    if isinstance(src, WebcamSourceConfig):
        return WebcamSource(camera.cameraId, src)
    if isinstance(src, VideoFileSourceConfig):
        return VideoFileSource(camera.cameraId, src)
    raise ValueError(f"Unsupported camera source type: {src!r}")


__all__ = [
    "BaseSource",
    "CameraFrame",
    "RtspSource",
    "SimulationSource",
    "VideoFileSource",
    "WebcamSource",
    "create_source",
]
