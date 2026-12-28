"""Pluggable detector interface and literal prefix filter helpers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass(slots=True)
class TagDetection:
    """Normalized marker/code observation in pixel and [0..1] coordinates."""

    detector_type: str
    payload: str
    corners_px: list[tuple[float, float]]
    bbox_norm: tuple[float, float, float, float]  # (x1, y1, x2, y2) in [0..1]
    center_norm: tuple[float, float]  # (cx, cy) in [0..1]


def matches_prefix_filter(payload: str, *, camera_prefix: str | None, global_prefix: str) -> bool:
    """Apply literal prefix filtering (per-camera overrides global; empty accepts all)."""
    effective = global_prefix if camera_prefix is None else camera_prefix
    if not effective:
        return True
    return payload.startswith(effective)


def corners_to_normalized_geometry(
    corners: list[tuple[float, float]], width: int, height: int
) -> tuple[tuple[float, float, float, float], tuple[float, float]]:
    xs = [c[0] for c in corners]
    ys = [c[1] for c in corners]
    x1 = max(0.0, min(1.0, min(xs) / max(width, 1)))
    y1 = max(0.0, min(1.0, min(ys) / max(height, 1)))
    x2 = max(0.0, min(1.0, max(xs) / max(width, 1)))
    y2 = max(0.0, min(1.0, max(ys) / max(height, 1)))
    cx = (x1 + x2) / 2.0
    cy = (y1 + y2) / 2.0
    return (x1, y1, x2, y2), (cx, cy)


class BaseDetector(ABC):
    """Abstract tag detector."""

    @property
    @abstractmethod
    def detector_type(self) -> str: ...

    @abstractmethod
    def detect(self, frame_bgr: np.ndarray) -> list[TagDetection]: ...
