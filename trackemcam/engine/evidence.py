"""Local evidence snapshot saver with SHA-256 checksums and expiry sweeping."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import cv2
import numpy as np

from trackemcam.config.schema import EvidenceSettings
from trackemcam.storage.repositories import Repository


class EvidenceStore:
    """Writes JPEG crop/frame evidence files under a bounded directory with SHA-256 hashes."""

    def __init__(self, base_dir: str | Path, settings: EvidenceSettings) -> None:
        self.base_dir = Path(base_dir).resolve()
        self.base_dir.mkdir(parents=True, exist_ok=True)
        self.settings = settings

    def _safe_join(self, relative_path: str) -> Path:
        target = (self.base_dir / relative_path).resolve()
        if self.base_dir not in target.parents and target != self.base_dir:
            raise ValueError(f"Unsafe evidence path: {relative_path!r}")
        return target

    def save_snapshots(
        self,
        frame_bgr: np.ndarray,
        *,
        event_id: str,
        bbox_norm: tuple[float, float, float, float] | None = None,
        now_dt: datetime | None = None,
    ) -> list[dict[str, Any]]:
        """Persist configured crop/frame snapshots and return metadata dicts for SQLite."""
        now = now_dt or datetime.now(timezone.utc)
        expires_at = (
            (now + timedelta(days=self.settings.retentionDays))
            .isoformat(timespec="milliseconds")
            .replace("+00:00", "Z")
        )
        day_dir = now.strftime("%Y-%m-%d")
        items: list[dict[str, Any]] = []
        h, w = frame_bgr.shape[:2]

        if self.settings.captureCrop and bbox_norm is not None:
            x1, y1, x2, y2 = bbox_norm
            pad_x = max(24, int((x2 - x1) * w * 0.35))
            pad_y = max(24, int((y2 - y1) * h * 0.35))
            px1 = max(0, int(x1 * w) - pad_x)
            py1 = max(0, int(y1 * h) - pad_y)
            px2 = min(w, int(x2 * w) + pad_x)
            py2 = min(h, int(y2 * h) + pad_y)
            crop = frame_bgr[py1:py2, px1:px2]
            if crop.size > 0:
                items.append(self._write_jpeg(crop, kind="crop", day_dir=day_dir, event_id=event_id, expires_at=expires_at))

        if self.settings.captureFrame or (self.settings.captureCrop and not items):
            items.append(self._write_jpeg(frame_bgr, kind="frame", day_dir=day_dir, event_id=event_id, expires_at=expires_at))

        return items

    def _write_jpeg(
        self,
        image_bgr: np.ndarray,
        *,
        kind: str,
        day_dir: str,
        event_id: str,
        expires_at: str,
    ) -> dict[str, Any]:
        ev_id = str(uuid4())
        rel_path = f"{day_dir}/{event_id}_{kind}_{ev_id[:8]}.jpg"
        dest = self._safe_join(rel_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        ok, buf = cv2.imencode(".jpg", image_bgr, [int(cv2.IMWRITE_JPEG_QUALITY), 88])
        if not ok:
            raise RuntimeError("Failed to encode JPEG evidence snapshot")
        raw_bytes = buf.tobytes()
        dest.write_bytes(raw_bytes)
        digest = hashlib.sha256(raw_bytes).hexdigest()
        ih, iw = image_bgr.shape[:2]
        return {
            "evidence_id": ev_id,
            "kind": kind,
            "relative_path": rel_path,
            "mime_type": "image/jpeg",
            "byte_size": len(raw_bytes),
            "sha256": digest,
            "width": iw,
            "height": ih,
            "expires_at": expires_at,
        }

    def read_bytes(self, relative_path: str) -> bytes | None:
        dest = self._safe_join(relative_path)
        if not dest.exists():
            return None
        return dest.read_bytes()

    def purge_expired(self, repo: Repository, now_iso: str | None = None) -> int:
        expired = repo.list_expired_evidence(now_iso)
        purged = 0
        for row in expired:
            try:
                dest = self._safe_join(row["relative_path"])
                if dest.exists():
                    dest.unlink()
                repo.mark_evidence_purged(row["evidence_id"])
                purged += 1
            except OSError:
                continue
        return purged
