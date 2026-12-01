import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Settings:
    mqtt_host: str = os.getenv("MQTT_HOST", "localhost")
    mqtt_port: int = int(os.getenv("MQTT_PORT", "1883"))
    influx_url: str = os.getenv("INFLUX_URL", "http://localhost:8086")
    influx_org: str = os.getenv("INFLUX_ORG", "focusdesk")
    influx_bucket: str = os.getenv("INFLUX_BUCKET", "focusdesk_telemetry")
    influx_token: str = os.getenv("INFLUX_TOKEN", "")
    sqlite_path: str = os.getenv("SQLITE_PATH", "state.db")
    gemini_api_key: str = os.getenv("GEMINI_API_KEY", "")
    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-3.6-flash")
    gemini_timeout_s: float = 5.0
    web_dir: str = os.getenv("WEB_DIR", "web")
    demo_mode: bool = os.getenv("DEMO_MODE", "1") == "1"
    stale_after_s: float = 15.0
    fan_cmd_refresh_s: float = 5.0
    heat_on_c: float = 30.0
    heat_off_c: float = 29.5  # HEAT fan stays on until temp_c drops below this (hysteresis, §1.4)
    # M7
    live_period_s: float = 0.5  # /ws/live sends a snapshot this often (check: >= 1 msg/s)
    max_upload_bytes: int = 2_000_000  # /api/upload-frame and /api/verify-phone JPEG size limit
    gemini_min_interval_s: float = 12.0  # free tier: 5 requests/min per model
    gemini_rate_limit_cooldown_s: float = 30.0  # after Gemini itself answers 429
    phone_conf_confirm: float = 0.60  # YOLO alone confirms phone use above this (md policy table)
    phone_yolo_hold_s: float = 3.0  # a YOLO confirm keeps PHONE_PAUSED this long (conf flickers)
    phone_gemini_hold_s: float = 15.0  # a Gemini confirm holds until the next verify can run (> 12 s)
    phone_event_refresh_s: float = 5.0  # actuator_events.phone_distraction_int on change and this often
    # M6
    calibrate_timeout_s: float = 15.0  # /api/calibrate waits this long for 5 s of unbroken upright readings
    # D3
    coach_timeout_s: float = 8.0  # End Session -> coach text within the 10 s the D3 check allows
    coach_rate_limit_retry_s: float = 30.0  # Retry-After the coach card shows after a Gemini 429


SETTINGS = Settings()
