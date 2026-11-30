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


SETTINGS = Settings()
