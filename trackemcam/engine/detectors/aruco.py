"""OpenCV ArUco marker detector."""

from __future__ import annotations

import cv2
import numpy as np

from .base import BaseDetector, TagDetection, corners_to_normalized_geometry


class ArucoMarkerDetector(BaseDetector):
    """Detects ArUco fiducial markers using cv2.aruco.ArucoDetector."""

    def __init__(
        self,
        dictionary_name: str = "DICT_4X4_50",
        *,
        payload_prefix: str = "ARUCO_",
        detect_inverted: bool = True,
    ) -> None:
        self.dictionary_name = dictionary_name
        self.payload_prefix = payload_prefix
        self.detect_inverted = detect_inverted
        dict_id = getattr(cv2.aruco, dictionary_name, cv2.aruco.DICT_4X4_50)
        self._dictionary = cv2.aruco.getPredefinedDictionary(dict_id)
        self._params = cv2.aruco.DetectorParameters()
        self._params.detectInvertedMarker = bool(detect_inverted)
        self._detector = cv2.aruco.ArucoDetector(self._dictionary, self._params)

    @property
    def detector_type(self) -> str:
        return "aruco"

    def detect(self, frame_bgr: np.ndarray) -> list[TagDetection]:
        h, w = frame_bgr.shape[:2]
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        corners_list, ids, _ = self._detector.detectMarkers(gray)
        if ids is None or len(ids) == 0:
            return []
        detections: list[TagDetection] = []
        for marker_corners, marker_id in zip(corners_list, ids.flatten()):
            pts = marker_corners[0]
            corners = [(float(p[0]), float(p[1])) for p in pts]
            bbox_norm, center_norm = corners_to_normalized_geometry(corners, w, h)
            detections.append(
                TagDetection(
                    detector_type="aruco",
                    payload=f"{self.payload_prefix}{int(marker_id)}",
                    corners_px=corners,
                    bbox_norm=bbox_norm,
                    center_norm=center_norm,
                )
            )
        return detections
