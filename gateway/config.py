import os
import platform
from dataclasses import dataclass
from pathlib import Path

GATEWAY_DIR = Path(__file__).resolve().parent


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
    hc_sr04_echo_timeout_s: float = 0.030
    hc_sr04_ping_gap_s: float = 0.060  # HC-SR04 measurement cycle, from one ping to the next
    # At 25 °C. The room runs 25-31 °C, where sound is up to 1% faster, so a read is at most ~1 cm short at 100 cm.
    speed_of_sound_m_s: float = 346.0
    camera_size: tuple[int, int] = (640, 480)
    # "picam" (Pi CSI camera, Camera Module 3 via picamera2), a webcam index ("0") or a video file path.
    # Default: picam on the Pi (aarch64), webcam 0 elsewhere.
    camera_source: str = os.getenv("CAMERA_SOURCE", "picam" if platform.machine() == "aarch64" else "0")
    # MediaPipe Tasks FaceLandmarker model (C1). Downloaded on first run; gateway/models/ is gitignored.
    face_model_path: str = os.getenv("FACE_MODEL_PATH", str(GATEWAY_DIR / "models" / "face_landmarker.task"))
    face_model_url: str = (
        "https://storage.googleapis.com/mediapipe-models/face_landmarker/face_landmarker/float16/1/face_landmarker.task"
    )
    face_model_md5: str = "b0e7274907a1644404fef66b28dd6d85"
    # MediaPipe Tasks FaceDetector (C4): finds the faces to redact in a privacy crop, and runs the C4 check.
    face_detector_path: str = os.getenv(
        "FACE_DETECTOR_PATH", str(GATEWAY_DIR / "models" / "blaze_face_short_range.tflite"))
    face_detector_url: str = (
        "https://storage.googleapis.com/mediapipe-models/face_detector/blaze_face_short_range/float16/1/"
        "blaze_face_short_range.tflite"
    )
    face_detector_md5: str = "a3dd6ec31725290770b97cec0cbf94c9"
    # YOLO11n NCNN export (C3; plan §2 X13), made on the laptop with ultralytics and copied here (gitignored).
    yolo_model_dir: str = os.getenv("YOLO_MODEL_DIR", str(GATEWAY_DIR / "models" / "yolo11n_ncnn_model"))
    yolo_phone_class: int = 67
    phone_conf_confirm: float = 0.60
    phone_conf_ambiguous: float = 0.30
    demo_mode: bool = os.getenv("DEMO_MODE", "1") == "1"
    pins: Pins = Pins()


CONFIG = Config()
