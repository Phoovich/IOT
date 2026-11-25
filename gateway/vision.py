"""Camera, MediaPipe EAR + head pitch (C1, C2), Hall-gated YOLOv8n (C3), privacy crop (C4)."""

from dataclasses import dataclass

import numpy as np


@dataclass
class VisionState:
    ear: float
    head_pitch_deg: float
    perclos: float
    drowsy_int: int
    phone_conf: float
    yolo_active_int: int
    fps: float


@dataclass
class Calibration:
    ear_open: float
    pitch_neutral: float


class VisionPipeline:
    def __init__(self) -> None:
        self.phone_docked = True
        self.light_ok = True
        self.calibration: Calibration | None = None

    def process(self, frame: np.ndarray) -> tuple[VisionState, np.ndarray]:
        """Return the state and an annotated frame for /api/upload-frame."""
        raise NotImplementedError("C1-C3")

    def privacy_crop(self, frame: np.ndarray, bbox: tuple[int, int, int, int]) -> np.ndarray:
        """Crop bbox +15% padding and blur MediaPipe face regions before any upload."""
        raise NotImplementedError("C4")
