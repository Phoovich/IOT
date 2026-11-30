from __future__ import annotations

import argparse
import csv
import platform
import statistics
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
GATEWAY_DIR = ROOT_DIR / "gateway"
sys.path.insert(0, str(GATEWAY_DIR))

from config import CONFIG  
from vision import PhoneDetector, VisionPipeline, is_camera, open_source  


OUTPUT_FILE = ROOT_DIR / "eval" / "results" / "fps.csv"
MIN_DURATION_S = 60.0
WARMUP_SECONDS = 5.0
FPS_SAMPLE_INTERVAL_S = 1.0


def run_benchmark(
    cap,
    source: str,
    state_name: str,
    yolo_on: bool,
    duration_s: float,
) -> dict:
    """Measure one state using the existing VisionPipeline."""

    print(f"\nPreparing {state_name}...")

    phone_detector = PhoneDetector() if yolo_on else None
    pipeline = VisionPipeline(phone=phone_detector)
    pipeline.phone_docked = not yolo_on

    try:

        print(f"Warming up for {WARMUP_SECONDS:.0f} seconds...")

        warmup_start = time.monotonic()
        frame_count_warmup = 0

        while time.monotonic() - warmup_start < WARMUP_SECONDS:
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError("Camera could not provide a frame.")

            ts_ms = int((time.monotonic() - warmup_start) * 1000)
            pipeline.process(frame, ts_ms=ts_ms)
            frame_count_warmup += 1

        print(f"Warm-up complete: {frame_count_warmup} frames")

        print(f"Measuring {state_name} for at least {duration_s:.0f} seconds...")

        pipeline_start = time.monotonic()
        measurement_start = pipeline_start
        bucket_start = measurement_start

        frame_count = 0
        bucket_frames = 0
        fps_samples: list[float] = []
        consecutive_read_errors = 0

        while time.monotonic() - measurement_start < duration_s:
            ok, frame = cap.read()

            if not ok:
                consecutive_read_errors += 1
                if consecutive_read_errors >= 10:
                    raise RuntimeError(
                        "Camera failed to provide 10 consecutive frames."
                    )
                continue

            consecutive_read_errors = 0

            now = time.monotonic()
            ts_ms = int((now - pipeline_start) * 1000)

            pipeline.process(frame, ts_ms=ts_ms)

            frame_count += 1
            bucket_frames += 1

            now = time.monotonic()
            bucket_duration = now - bucket_start

            if bucket_duration >= FPS_SAMPLE_INTERVAL_S:
                fps_samples.append(bucket_frames / bucket_duration)
                bucket_start = now
                bucket_frames = 0

            if frame_count % 100 == 0:
                elapsed = now - measurement_start
                print(
                    f"\r{state_name}: {elapsed:.1f}s | "
                    f"{frame_count} frames",
                    end="",
                    flush=True,
                )

        actual_duration = time.monotonic() - measurement_start

        if actual_duration < MIN_DURATION_S:
            raise RuntimeError(
                f"{state_name} only ran for {actual_duration:.2f}s. "
                f"At least {MIN_DURATION_S:.0f}s is required."
            )

        if not fps_samples:
            raise RuntimeError("No complete FPS sampling intervals collected.")

        mean_fps = statistics.mean(fps_samples)
        std_fps = (
            statistics.stdev(fps_samples)
            if len(fps_samples) > 1
            else 0.0
        )
        overall_fps = frame_count / actual_duration

        width = int(cap.get(3))
        height = int(cap.get(4))

        result = {
            "state": state_name,
            "yolo": "ON" if yolo_on else "OFF",
            "duration_s": round(actual_duration, 2),
            "frames": frame_count,
            "fps_samples": len(fps_samples),
            "mean_fps": round(mean_fps, 2),
            "std_fps": round(std_fps, 2),
            "overall_fps": round(overall_fps, 2),
            "camera_source": source,
            "resolution": f"{width}x{height}",
            "platform": platform.platform(),
            "yolo_model_dir": CONFIG.yolo_model_dir if yolo_on else "",
        }

        print(f"\n\n{state_name} results:")
        print(f"  Duration:   {result['duration_s']} seconds")
        print(f"  Frames:     {frame_count}")
        print(f"  FPS samples: {len(fps_samples)}")
        print(f"  Mean FPS:   {mean_fps:.2f}")
        print(f"  Std FPS:    {std_fps:.2f}")
        print(f"  Overall:    {overall_fps:.2f}")

        return result

    finally:
        pipeline.close()


def save_results(results: list[dict]) -> None:
    """Write benchmark results to CSV."""

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    fieldnames = [
        "state",
        "yolo",
        "duration_s",
        "frames",
        "fps_samples",
        "mean_fps",
        "std_fps",
        "overall_fps",
        "camera_source",
        "resolution",
        "platform",
        "yolo_model_dir",
    ]

    with OUTPUT_FILE.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(results)

    print(f"\nResults saved to: {OUTPUT_FILE}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="FocusDesk E4 FPS benchmark: YOLO OFF vs ON."
    )
    parser.add_argument(
        "--source",
        default=CONFIG.camera_source,
        help="Live camera source (default: CONFIG.camera_source).",
    )
    parser.add_argument(
        "--seconds",
        type=float,
        default=MIN_DURATION_S,
        help="Measurement duration per state; must be >= 60 seconds.",
    )

    args = parser.parse_args()

    if args.seconds < MIN_DURATION_S:
        parser.error("--seconds must be at least 60.")

    if not is_camera(args.source):
        parser.error(
            "E4 requires a live camera source, not a video file."
        )

    print("FocusDesk E4 FPS Benchmark")
    print(f"Camera source: {args.source}")
    print(f"Duration per state: {args.seconds:.0f} seconds")
    print(f"Warm-up per state: {WARMUP_SECONDS:.0f} seconds")

    cap = open_source(args.source)
    results = []

    try:
        # State 1: phone docked, YOLO OFF.
        results.append(
            run_benchmark(
                cap=cap,
                source=args.source,
                state_name="docked",
                yolo_on=False,
                duration_s=args.seconds,
            )
        )

        # State 2: phone lifted, YOLO ON.
        results.append(
            run_benchmark(
                cap=cap,
                source=args.source,
                state_name="lifted",
                yolo_on=True,
                duration_s=args.seconds,
            )
        )

    finally:
        cap.release()

    save_results(results)

    print("\nBenchmark completed successfully.")
    print(f"CSV: {OUTPUT_FILE}")


if __name__ == "__main__":
    main()
