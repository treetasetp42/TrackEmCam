"""Built-in simulation camera source rendering real scannable QR tags moving across zones."""

from __future__ import annotations

import math
import time
from functools import lru_cache

import cv2
import numpy as np
import qrcode

from trackemcam.config.schema import SimulationSourceConfig, utc_now_iso

from .base import BaseSource, CameraFrame


@lru_cache(maxsize=32)
def _render_qr_card(payload: str, size: int = 160) -> np.ndarray:
    """Generate a high-contrast bordered QR code BGR image for real OpenCV detection."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    pil_img = qr.make_image(fill_color="black", back_color="white").convert("RGB")
    arr = np.array(pil_img)
    bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    resized = cv2.resize(bgr, (size, size), interpolation=cv2.INTER_NEAREST)
    # Add subtle industrial tag frame around the quiet zone so it reads cleanly.
    pad = 8
    card = np.full((size + pad * 2, size + pad * 2, 3), (242, 244, 247), dtype=np.uint8)
    card[pad : pad + size, pad : pad + size] = resized
    cv2.rectangle(card, (0, 0), (card.shape[1] - 1, card.shape[0] - 1), (40, 48, 60), 2)
    return card


class SimulationSource(BaseSource):
    """Generates synthetic industrial bay camera frames with moving scannable QR codes."""

    def __init__(self, camera_id: str, config: SimulationSourceConfig) -> None:
        self.camera_id = camera_id
        self.config = config
        self._frame_index = 0
        self._opened = False
        self._next_frame_at = 0.0
        self._bg: np.ndarray | None = None
        self._cards: list[tuple[str, np.ndarray]] = []

    @property
    def source_type(self) -> str:
        return "simulation"

    def _build_background(self) -> np.ndarray:
        w, h = self.config.width, self.config.height
        bg = np.full((h, w, 3), (20, 24, 30), dtype=np.uint8)
        # Subtle industrial concrete floor perspective gradient.
        for y in range(h):
            shade = int(18 + 16 * (y / max(h - 1, 1)))
            bg[y, :] = (shade + 4, shade + 2, shade)
        # Subtle floor lane reference lines (low contrast so zones stand out clearly).
        grid_color = (34, 41, 50)
        for gx in range(0, w, 160):
            cv2.line(bg, (gx, 0), (gx, h), grid_color, 1)
        for gy in range(0, h, 120):
            cv2.line(bg, (0, gy), (w, gy), grid_color, 1)
        # Soft corner vignette ticks.
        cv2.line(bg, (24, 24), (60, 24), (58, 72, 90), 1)
        cv2.line(bg, (24, 24), (24, 60), (58, 72, 90), 1)
        cv2.line(bg, (w - 24, 24), (w - 60, 24), (58, 72, 90), 1)
        cv2.line(bg, (w - 24, 24), (w - 24, 60), (58, 72, 90), 1)
        return bg

    def open(self) -> None:
        self._bg = self._build_background()
        card_size = max(120, min(self.config.width, self.config.height) // 4)
        payloads = self.config.payloads or ["TAG_00042"]
        self._cards = [(p, _render_qr_card(p, size=card_size)) for p in payloads]
        self._opened = True
        self._next_frame_at = time.monotonic()

    def render_at(self, frame_index: int, timestamp_iso: str | None = None) -> CameraFrame:
        """Render a deterministic frame for a given index (great for unit tests)."""
        if self._bg is None:
            self.open()
        assert self._bg is not None
        frame = self._bg.copy()
        h, w = frame.shape[:2]

        # Move each simulated tag smoothly across the left & right zones in a clear loop.
        cycle_frames = max(60, int(self.config.fps * 12))
        for idx, (payload, card) in enumerate(self._cards):
            ch, cw = card.shape[:2]
            phase = ((frame_index + idx * (cycle_frames // max(len(self._cards), 1))) % cycle_frames) / cycle_frames
            # Horizontal sweep from left edge through Zone A -> gap -> Zone B -> exit.
            cx = int(w * (0.08 + 0.84 * (0.5 - 0.5 * math.cos(phase * 2.0 * math.pi))))
            cy = int(h * (0.50 + 0.08 * math.sin(phase * 2.0 * math.pi + idx)))
            x1 = max(8, min(w - cw - 8, cx - cw // 2))
            y1 = max(36, min(h - ch - 36, cy - ch // 2))
            frame[y1 : y1 + ch, x1 : x1 + cw] = card
            # Label beneath the QR card.
            cv2.putText(
                frame,
                payload,
                (x1 + 4, min(h - 10, y1 + ch + 20)),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                (170, 186, 204),
                1,
                cv2.LINE_AA,
            )

        # Subtle watermark on raw simulated feed so even exported evidence crops stay unmistakably simulated.
        ts = timestamp_iso or utc_now_iso()
        cv2.putText(
            frame,
            f"SIMULATION // {self.camera_id} // {ts}",
            (20, h - 18),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.48,
            (110, 128, 148),
            1,
            cv2.LINE_AA,
        )
        return CameraFrame(image=frame, timestamp_iso=ts, frame_index=frame_index, is_simulated=True)

    def read(self) -> CameraFrame | None:
        if not self._opened:
            self.open()
        interval = 1.0 / max(self.config.fps, 1.0)
        now = time.monotonic()
        if now < self._next_frame_at:
            time.sleep(min(interval, self._next_frame_at - now))
        self._next_frame_at = max(time.monotonic(), self._next_frame_at + interval)
        frame = self.render_at(self._frame_index)
        self._frame_index += 1
        return frame

    def close(self) -> None:
        self._opened = False
