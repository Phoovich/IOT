"""InfluxDB writer and Flux reader (M4). Field types per docs/plan.md §1.5; casts happen here only."""

MEASUREMENTS = {
    "posture_light": {"chair_tilt_deg": float, "motion_rms": float, "ldr_raw": int, "light_ok_int": int},
    "desk_env": {"dist_cm": float, "seated_int": int, "too_close_int": int, "phone_docked_int": int, "temp_c": float},
    "vision_state": {
        "ear": float, "head_pitch_deg": float, "perclos": float, "drowsy_int": int,
        "phone_conf": float, "yolo_active_int": int, "fps": float,
    },
    "posture_state": {"slouch_int": int, "dist_delta_cm": float, "chair_lean_deg": float},
    "actuator_events": {"fan_on_int": int, "phone_distraction_int": int},
}


def write_point(measurement: str, fields: dict, session_id: str, tags: dict | None = None) -> None:
    raise NotImplementedError("M4")


def query_history(session_id: str, window: str) -> list[dict]:
    raise NotImplementedError("M7")
