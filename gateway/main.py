"""Gateway entry point (M3). Threads: camera/vision loop (main), desk_env publisher, temperature poller.

Shared data is one `Shared` (the latest temperature), guarded by its lock; the camera loop never touches it. Two
more things cross threads and already carry their own lock: `BackendClient` holds the newest annotated JPEG and the
next-frame and next-crop times (a second copy here would only drift), and `GatewayMqtt` hands paho's thread three
callbacks that each set one flag on the pipeline.
"""

import logging
import signal
import threading
import time
from dataclasses import asdict

import cv2

import topics
from backend_client import BackendClient
from config import CONFIG
from mqtt_io import GatewayMqtt
from sensors import DistanceReader, TemperatureReader, classify
from vision import (FaceDetector, PhoneDetector, VisionPipeline, VisionState, frames, is_camera, open_source)

log = logging.getLogger("gateway")

VISION_PERIOD_S = 1.0
JPEG_QUALITY = 70


class Shared:
    """The latest temperature reading (None = no reading). Written by the temperature thread, read by desk_env."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._temp_c: float | None = None

    @property
    def temp_c(self) -> float | None:
        with self._lock:
            return self._temp_c

    @temp_c.setter
    def temp_c(self, value: float | None) -> None:
        with self._lock:
            self._temp_c = value


def vision_payload(state: VisionState) -> dict:
    """Topic 4 (plan §1.3). ear and head_pitch_deg are already None when no face was found."""
    return {"ear": state.ear, "head_pitch_deg": state.head_pitch_deg, "perclos": state.perclos,
            "drowsy_int": state.drowsy_int, "phone_conf": state.phone_conf,
            "yolo_active_int": state.yolo_active_int, "fps": state.fps}


def read_desk_env(distance: DistanceReader | None, shared: Shared) -> dict:
    """Topic 3. A sensor that cannot start or read gives null for its field."""
    dist_cm = None
    if distance is not None:
        try:
            dist_cm = distance.median_cm()
        except Exception:
            log.exception("distance read failed")
    return asdict(classify(dist_cm, shared.temp_c))


def poll_temp(reader: TemperatureReader, shared: Shared) -> None:
    try:
        shared.temp_c = reader.read_c()
    except Exception:
        log.exception("temperature read failed")
        shared.temp_c = None


def temp_loop(reader: TemperatureReader, shared: Shared, stop: threading.Event) -> None:
    was_ok = True
    while not stop.is_set():
        poll_temp(reader, shared)
        ok = shared.temp_c is not None
        if ok != was_ok:  # one line per change, not one per 3 s
            if ok:
                log.info("temperature: reading back")
            else:
                log.warning("temperature: no DS18B20 reading (is the w1-gpio overlay on?)")
            was_ok = ok
        stop.wait(CONFIG.temp_period_s)


def desk_env_loop(mqtt: GatewayMqtt, distance: DistanceReader | None, shared: Shared, stop: threading.Event) -> None:
    next_at = time.monotonic()
    while not stop.is_set():
        mqtt.publish_json(topics.DESK_ENV, read_desk_env(distance, shared))
        next_at = max(next_at + CONFIG.desk_env_period_s, time.monotonic())  # a deadline, so a 0.3 s read adds no drift
        stop.wait(max(0.0, next_at - time.monotonic()))


def camera_loop(pipe: VisionPipeline, mqtt: GatewayMqtt, client: BackendClient, source: str,
                stop: threading.Event) -> None:
    cap = open_source(source)
    next_state_at = next_crop_try_at = time.monotonic()
    try:
        for frame, ts_ms in frames(cap, live=is_camera(source)):
            if stop.is_set():
                return
            state, annotated = pipe.process(frame, ts_ms)
            now = time.monotonic()
            if now >= next_state_at:
                mqtt.publish_json(topics.VISION_STATE, vision_payload(state))
                next_state_at = max(next_state_at + VISION_PERIOD_S, now)
            if client.want_frame(now):
                ok, buf = cv2.imencode(".jpg", annotated, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
                if ok:
                    client.offer_frame(buf.tobytes(), now)
            if now >= next_crop_try_at and client.want_crop(state.phone_conf, now):
                # Right after process(). The retry gap also covers a None (a face is left): it sends nothing, and
                # BackendClient only spaces crops it was given.
                next_crop_try_at = now + CONFIG.frame_upload_period_s
                crop = pipe.privacy_crop()
                if crop is not None:
                    client.offer_crop(crop, now)
        log.error("camera source %s ended", source)
    finally:
        cap.release()


def _on_sigterm(signum, frame) -> None:
    raise KeyboardInterrupt


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    signal.signal(signal.SIGTERM, _on_sigterm)
    # Both models load now, so a missing one fails at startup, not on the first phone lift.
    pipe = VisionPipeline(phone=PhoneDetector(), face_detector=FaceDetector())

    def set_dock(docked: bool) -> None:
        pipe.phone_docked = docked

    def set_light(ok: bool) -> None:
        pipe.light_ok = ok

    shared, stop = Shared(), threading.Event()
    client = BackendClient().start()
    mqtt = GatewayMqtt(set_dock, set_light, pipe.recalibrate)
    try:
        distance: DistanceReader | None = DistanceReader()
    except Exception:
        log.exception("HC-SR04 failed to start; dist_cm will be null")
        distance = None
    threads = [
        threading.Thread(target=temp_loop, args=(TemperatureReader(), shared, stop), name="temp", daemon=True),
        threading.Thread(target=desk_env_loop, args=(mqtt, distance, shared, stop), name="desk_env", daemon=True),
    ]
    mqtt.start()
    for t in threads:
        t.start()
    log.info("gateway up: camera %s, MQTT %s:%d, backend %s", CONFIG.camera_source, CONFIG.mqtt_host,
             CONFIG.mqtt_port, CONFIG.backend_url)
    try:
        camera_loop(pipe, mqtt, client, CONFIG.camera_source, stop)
    except KeyboardInterrupt:
        log.info("stopping")
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=5)
        mqtt.stop()
        client.close()
        pipe.close()
        if distance is not None:
            distance.close()


if __name__ == "__main__":
    main()
