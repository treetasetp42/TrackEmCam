"""Camera source abstraction."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

import numpy as np


@dataclass(slots=True)
class CameraFrame:
    """Single BGR image frame emitted by a camera source."""

    image: np.ndarray
    timestamp_iso: str
    frame_index: int
    is_simulated: bool = False


class BaseSource(ABC):
    """Abstract frame source with explicit lifecycle and health reporting."""

    @property
    @abstractmethod
    def source_type(self) -> str: ...

    @property
    def is_simulated(self) -> bool:
        return self.source_type == "simulation"

    @abstractmethod
    def open(self) -> None: ...

    @abstractmethod
    def read(self) -> CameraFrame | None: ...

    @abstractmethod
    def close(self) -> None: ...

    def status_snapshot(self) -> dict[str, object]:
        return {"sourceType": self.source_type, "isSimulated": self.is_simulated}
