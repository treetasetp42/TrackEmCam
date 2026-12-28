"""Detector factory and exports."""

from trackemcam.config.schema import DetectorConfig

from .aruco import ArucoMarkerDetector
from .base import BaseDetector, TagDetection, matches_prefix_filter
from .qr import QrDetector


def build_detectors(configs: list[DetectorConfig]) -> list[BaseDetector]:
    detectors: list[BaseDetector] = []
    for cfg in configs:
        if not cfg.enabled:
            continue
        if cfg.type == "qr":
            detectors.append(QrDetector())
        elif cfg.type == "aruco":
            detectors.append(
                ArucoMarkerDetector(
                    dictionary_name=cfg.dictionary,
                    payload_prefix=cfg.payloadPrefix,
                    detect_inverted=cfg.detectInverted,
                )
            )
    return detectors


__all__ = [
    "ArucoMarkerDetector",
    "BaseDetector",
    "QrDetector",
    "TagDetection",
    "build_detectors",
    "matches_prefix_filter",
]
