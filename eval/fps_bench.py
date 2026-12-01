
"""Step E4 in docs/plan.md. Writes eval/results/."""

from __future__ import annotations

import argparse
import csv
import math
import platform
import statistics
import sys
import time
from pathlib import Path

import cv2

# Allow importing gateway modules when this script is run from the repo root.
ROOT_DIR = Path(__file__).resolve().parents[1]
GATEWAY_DIR = ROOT_DIR / "gateway"
sys.path.insert(0, str(GATEWAY_DIR))

from config import CONFIG  # noqa: E402
from vision import PhoneDetector, VisionPipeline, is_camera, open_source  # noqa: E402


OUTPUT_FILE = ROOT_DIR / "eval" / "results" / "fps.csv"
MIN_DURATION_S = 60.0
WARMUP_SECONDS = 5.0
FPS_SAMPLE_INTERVAL_S = 1.0


def percentile(values: list[float], percentile_value: float) -> float:
    """Return a percentile using the nearest-rank method."""

    if not values:
        raise ValueError("Cannot calculate percentile from an empty list.")

    ordered = sorted(values)
    rank = math.ceil((percentile_value / 100.0) * len(ordered))
    return ordered[max(0, rank - 1)]


def run_benchmark(
    cap,
    source: str,
    state_name: str,
    yolo_on: bool,
    duration_s: float,
) -> dict:
    """Measure one state using the existing VisionPipeline."""

    print(f"\nPreparing {state_name}...")

    # Load YOLO before measurement so model loading time is not counted.
    phone_detector = PhoneDetector() if yolo_on else None
    pipeline = VisionPipeline(phone=phone_detector)
    pipeline.phone_docked = not yolo_on

    try:
        print(f"Warming up for {WARMUP_SECONDS:.0f} seconds...")

        # Keep one continuous timestamp clock across warm-up and measurement.
        start_time = time.perf_counter()
        frame_count_warmup = 0

        while time.perf_counter() - start_time < WARMUP_SECONDS:
            ok, frame = cap.read()
            if not ok:
                raise RuntimeError("Camera could not provide a frame.")

            ts_ms = int((time.perf_counter() - start_time) * 1000)
            pipeline.process(frame, ts_ms=ts_ms)
            frame_count_warmup += 1

        print(f"Warm-up complete: {frame_count_warmup} frames")

        print(
            f"Measuring {state_name} for at least "
            f"{duration_s:.0f} seconds..."
        )

        measurement_start = time.perf_counter()
        bucket_start = measurement_start

        frame_count = 0
        face_frames = 0
        bucket_frames = 0

        fps_samples: list[float] = []
        process_ms: list[float] = []

        consecutive_read_errors = 0

        while time.perf_counter() - measurement_start < duration_s:
            ok, frame = cap.read()

            if not ok:
                consecutive_read_errors += 1
                if consecutive_read_errors >= 10:
                    raise RuntimeError(
                        "Camera failed to provide 10 consecutive frames."
                    )
                continue

            consecutive_read_errors = 0

            # Timestamp continues from the same clock used during warm-up.
            ts_ms = int((time.perf_counter() - start_time) * 1000)

            # Measure only pipeline processing time, excluding camera.read().
            process_start = time.perf_counter()
            state, _ = pipeline.process(frame, ts_ms=ts_ms)
            process_ms.append(
                (time.perf_counter() - process_start) * 1000.0
            )

            if state.face_found:
                face_frames += 1

            frame_count += 1
            bucket_frames += 1

            now = time.perf_counter()
            bucket_duration = now - bucket_start

            # Store complete approximately one-second FPS samples.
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

        actual_duration = time.perf_counter() - measurement_start

        if actual_duration < MIN_DURATION_S:
            raise RuntimeError(
                f"{state_name} only ran for {actual_duration:.2f}s. "
                f"At least {MIN_DURATION_S:.0f}s is required."
            )

        if not fps_samples:
            raise RuntimeError("No complete FPS sampling intervals collected.")

        if not process_ms:
            raise RuntimeError("No pipeline processing times were collected.")

        mean_fps = statistics.mean(fps_samples)
        std_fps = (
            statistics.stdev(fps_samples)
            if len(fps_samples) > 1
            else 0.0
        )
        overall_fps = frame_count / actual_duration

        process_ms_mean = statistics.mean(process_ms)
        process_ms_p95 = percentile(process_ms, 95)
        face_found_pct = 100.0 * face_frames / frame_count

        width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))

        result = {
            "state": state_name,
            "yolo": "ON" if yolo_on else "OFF",
            "duration_s": round(actual_duration, 2),
            "frames": frame_count,
            "fps_samples": len(fps_samples),
            "mean_fps": round(mean_fps, 2),
            "std_fps": round(std_fps, 2),
            "overall_fps": round(overall_fps, 2),
            "process_ms_mean": round(process_ms_mean, 3),
            "process_ms_p95": round(process_ms_p95, 3),
            "face_found_pct": round(face_found_pct, 2),
            "camera_source": source,
            "resolution": f"{width}x{height}",
            "platform": platform.platform(),
            "yolo_model_dir": CONFIG.yolo_model_dir if yolo_on else "",
        }

        print(f"\n\n{state_name} results:")
        print(f"  Duration:          {actual_duration:.2f} seconds")
        print(f"  Frames:            {frame_count}")
        print(f"  FPS samples:       {len(fps_samples)}")
        print(f"  Mean FPS:          {mean_fps:.2f}")
        print(f"  Std FPS:           {std_fps:.2f}")
        print(f"  Overall FPS:       {overall_fps:.2f}")
        print(f"  Process mean:      {process_ms_mean:.3f} ms")
        print(f"  Process p95:       {process_ms_p95:.3f} ms")
        print(f"  Face found:        {face_found_pct:.2f}%")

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
        "process_ms_mean",
        "process_ms_p95",
        "face_found_pct",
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
    print("\nReminder: Keep the same person seated in front of the camera")
    print("during both docked and lifted measurements.")
    print("Run without --web on the Raspberry Pi.")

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
