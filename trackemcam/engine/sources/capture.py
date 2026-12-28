"""OpenCV-backed RTSP, webcam, and video file sources with credential redaction."""

from __future__ import annotations

import logging
import time
from typing import Callable
from urllib.parse import quote, urlsplit, urlunsplit

import cv2

from trackemcam.config.schema import RtspSourceConfig, VideoFileSourceConfig, WebcamSourceConfig, utc_now_iso
from trackemcam.config.secrets import redact_url, resolve_credential

from .base import BaseSource, CameraFrame

logger = logging.getLogger(__name__)

SecretResolver = Callable[[str | None], str | None]


def _inject_rtsp_credential(
    url: str,
    credential_ref: str | None,
    *,
    secret_resolver: SecretResolver | None = None,
) -> str:
    """Optionally inject resolved credentials into an RTSP URL in memory only."""
    if not credential_ref:
        return url
    resolver = secret_resolver or resolve_credential
    secret = resolver(credential_ref)
    if not secret:
        return url
    parts = urlsplit(url)
    if parts.username or parts.password:
        return url
    if ":" in secret:
        user, pwd = secret.split(":", 1)
        userinfo = f"{quote(user, safe='')}:{quote(pwd, safe='')}"
    else:
        userinfo = quote(secret, safe="")
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    port_str = f":{parts.port}" if parts.port is not None else ""
    return urlunsplit((parts.scheme, f"{userinfo}@{host}{port_str}", parts.path, parts.query, parts.fragment))


class RtspSource(BaseSource):
    """RTSP stream source with bounded exponential backoff reconnection and redacted logging."""

    def __init__(
        self,
        camera_id: str,
        config: RtspSourceConfig,
        credential_ref: str | None = None,
        *,
        secret_resolver: SecretResolver | None = None,
    ) -> None:
        self.camera_id = camera_id
        self.config = config
        self.credential_ref = credential_ref
        self._secret_resolver = secret_resolver or resolve_credential
        self._safe_url = redact_url(config.url)
        self._cap: cv2.VideoCapture | None = None
        self._frame_index = 0
        self._backoff = config.reconnectInitialSeconds
        self._last_error: str | None = None
        self._reconnects = 0

    @property
    def source_type(self) -> str:
        return "rtsp"

    def open(self) -> None:
        full_url = _inject_rtsp_credential(
            self.config.url, self.credential_ref, secret_resolver=self._secret_resolver
        )
        cap = cv2.VideoCapture(full_url)
        if not cap.isOpened():
            cap.release()
            cred_note = ""
            if self.credential_ref and not self._secret_resolver(self.credential_ref):
                cred_note = f" (credential missing for {self.credential_ref})"
            self._last_error = f"Failed to open RTSP stream {self._safe_url}{cred_note}"
            logger.warning("[%s] %s", self.camera_id, self._last_error)
            return
        self._cap = cap
        self._backoff = self.config.reconnectInitialSeconds
        self._last_error = None
        logger.info("[%s] Connected RTSP stream %s", self.camera_id, self._safe_url)

    def read(self) -> CameraFrame | None:
        if self._cap is None or not self._cap.isOpened():
            self._reconnects += 1
            time.sleep(min(self._backoff, self.config.reconnectMaxSeconds))
            self._backoff = min(self._backoff * 2.0, self.config.reconnectMaxSeconds)
            self.open()
            return None
        ok, img = self._cap.read()
        if not ok or img is None:
            self._last_error = f"Lost frame on RTSP stream {self._safe_url}"
            logger.warning("[%s] %s; reconnecting", self.camera_id, self._last_error)
            self.close()
            return None
        idx = self._frame_index
        self._frame_index += 1
        return CameraFrame(image=img, timestamp_iso=utc_now_iso(), frame_index=idx, is_simulated=False)

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None

    def status_snapshot(self) -> dict[str, object]:
        return {
            "sourceType": self.source_type,
            "isSimulated": False,
            "url": self._safe_url,
            "reconnects": self._reconnects,
            "lastError": self._last_error,
        }


class WebcamSource(BaseSource):
    """Local USB/built-in webcam source."""

    def __init__(self, camera_id: str, config: WebcamSourceConfig) -> None:
        self.camera_id = camera_id
        self.config = config
        self._cap: cv2.VideoCapture | None = None
        self._frame_index = 0

    @property
    def source_type(self) -> str:
        return "webcam"

    def open(self) -> None:
        cap = cv2.VideoCapture(self.config.deviceIndex)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.config.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.config.height)
        cap.set(cv2.CAP_PROP_FPS, self.config.fps)
        self._cap = cap if cap.isOpened() else None

    def read(self) -> CameraFrame | None:
        if self._cap is None:
            return None
        ok, img = self._cap.read()
        if not ok or img is None:
            return None
        idx = self._frame_index
        self._frame_index += 1
        return CameraFrame(image=img, timestamp_iso=utc_now_iso(), frame_index=idx, is_simulated=False)

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None


class VideoFileSource(BaseSource):
    """Deterministic video file playback source."""

    def __init__(self, camera_id: str, config: VideoFileSourceConfig) -> None:
        self.camera_id = camera_id
        self.config = config
        self._cap: cv2.VideoCapture | None = None
        self._frame_index = 0

    @property
    def source_type(self) -> str:
        return "video_file"

    def open(self) -> None:
        cap = cv2.VideoCapture(self.config.path)
        self._cap = cap if cap.isOpened() else None

    def read(self) -> CameraFrame | None:
        if self._cap is None:
            return None
        ok, img = self._cap.read()
        if not ok or img is None:
            if self.config.loop:
                self._cap.set(cv2.CAP_PROP_POS_FRAMES, 0)
                ok, img = self._cap.read()
            if not ok or img is None:
                return None
        idx = self._frame_index
        self._frame_index += 1
        time.sleep(1.0 / max(self.config.fpsCap, 1.0))
        return CameraFrame(image=img, timestamp_iso=utc_now_iso(), frame_index=idx, is_simulated=False)

    def close(self) -> None:
        if self._cap is not None:
            self._cap.release()
            self._cap = None
