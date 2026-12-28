"""OpenCV QR code detector."""

from __future__ import annotations

import cv2
import numpy as np

from .base import BaseDetector, TagDetection, corners_to_normalized_geometry


class QrDetector(BaseDetector):
    """Detects one or more QR codes per frame via OpenCV QRCodeDetector."""

    def __init__(self) -> None:
        self._detector = cv2.QRCodeDetector()

    @property
    def detector_type(self) -> str:
        return "qr"

    def detect(self, frame_bgr: np.ndarray) -> list[TagDetection]:
        h, w = frame_bgr.shape[:2]
        detections: list[TagDetection] = []

        try:
            ok, decoded_info, points, _ = self._detector.detectAndDecodeMulti(frame_bgr)
        except cv2.error:
            ok, decoded_info, points = False, (), None

        if ok and decoded_info is not None and points is not None:
            for payload, pts in zip(decoded_info, points):
                if not payload:
                    continue
                corners = [(float(p[0]), float(p[1])) for p in pts]
                bbox_norm, center_norm = corners_to_normalized_geometry(corners, w, h)
                detections.append(
                    TagDetection(
                        detector_type="qr",
                        payload=payload,
                        corners_px=corners,
                        bbox_norm=bbox_norm,
                        center_norm=center_norm,
                    )
                )
        if not detections:
            try:
                payload, pts, _ = self._detector.detectAndDecode(frame_bgr)
            except cv2.error:
                return []
            if payload and pts is not None and len(pts) > 0:
                corners = [(float(p[0]), float(p[1])) for p in pts[0]]
                bbox_norm, center_norm = corners_to_normalized_geometry(corners, w, h)
                detections.append(
                    TagDetection(
                        detector_type="qr",
                        payload=payload,
                        corners_px=corners,
                        bbox_norm=bbox_norm,
                        center_norm=center_norm,
                    )
                )
        return detections
