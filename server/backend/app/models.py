"""Payload shapes from docs/plan.md §1.3. Every MQTT payload is parsed here and nowhere else."""

from typing import Literal

from pydantic import BaseModel


class PostureLight(BaseModel):
    chair_tilt_deg: float
    motion_rms: float
    ldr_raw: int
    light_ok_int: Literal[0, 1]


class Dock(BaseModel):
    phone_docked_int: Literal[0, 1]


class DeskEnv(BaseModel):
    dist_cm: float | None
    seated_int: Literal[0, 1]
    too_close_int: Literal[0, 1]
    temp_c: float | None


class VisionState(BaseModel):
    ear: float | None  # null when the camera found no face this frame
    head_pitch_deg: float | None
    perclos: float
    drowsy_int: Literal[0, 1]
    phone_conf: float
    yolo_active_int: Literal[0, 1]
    fps: float


class AiVerify(BaseModel):
    using_phone_int: Literal[0, 1]
    object_seen: str
    latency_ms: int


class FanCmd(BaseModel):
    fan_on_int: Literal[0, 1]
    reason: Literal["AWAY", "STALE", "DROWSY", "HEAT", "OFF"]


class LightGate(BaseModel):
    light_ok_int: Literal[0, 1]


LinkStatus = Literal["online", "offline"]
