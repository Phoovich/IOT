import os
from dataclasses import dataclass


@dataclass(frozen=True)
class Pins:
    trig: int = 23
    echo: int = 24
    one_wire: int = 4


@dataclass(frozen=True)
class Config:
    mqtt_host: str = os.getenv("MQTT_HOST", "192.168.1.10")
    mqtt_port: int = int(os.getenv("MQTT_PORT", "1883"))
    backend_url: str = os.getenv("BACKEND_URL", "http://192.168.1.10:8000")
    keepalive_s: int = 15
    desk_env_period_s: float = 2.0
    temp_period_s: float = 3.0
    frame_upload_period_s: float = 1.5
    seated_max_cm: float = 90.0
    too_close_cm: float = 40.0
    hc_sr04_max_distance_m: float = 2.0
    camera_size: tuple[int, int] = (640, 480)
    yolo_model_dir: str = os.getenv("YOLO_MODEL_DIR", "yolov8n_ncnn_model")
    yolo_imgsz: int = 320
    yolo_phone_class: int = 67
    phone_conf_confirm: float = 0.60
    phone_conf_ambiguous: float = 0.30
    demo_mode: bool = os.getenv("DEMO_MODE", "1") == "1"
    pins: Pins = Pins()


CONFIG = Config()
