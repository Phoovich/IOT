"""Gateway entry point (M3). Threads: camera/vision loop, desk_env publisher, temperature poller."""

from config import CONFIG


def main() -> None:
    raise NotImplementedError("M3: wire sensors.py, vision.py, mqtt_io.py together")


if __name__ == "__main__":
    main()
