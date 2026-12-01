"""E5: replay recorded failure clips through gateway/vision.py into a per-frame CSV and an annotated MP4.

Usage (repo root): python eval/failures/replay.py <clip.mp4> [<clip.mp4> ...] [--yolo]
"""
import csv
import sys
from pathlib import Path

import cv2

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "gateway"))

from vision import PhoneDetector, VisionPipeline, frames, open_source  # noqa: E402

HEADER = ["t_s", "face_found", "ear", "head_pitch_deg", "perclos", "drowsy_int", "phone_conf", "yolo_active_int"]


def replay(clip: Path, yolo: bool) -> str:
    csv_path = ROOT / "eval" / "failures" / f"{clip.stem}.csv"
    mp4_path = ROOT / "eval" / "data" / "e5" / f"{clip.stem}_annotated.mp4"
    mp4_path.parent.mkdir(parents=True, exist_ok=True)
    cap = open_source(str(clip))
    pipe = VisionPipeline(phone=PhoneDetector() if yolo else None)
    if yolo:
        pipe.phone_docked = False
    writer = None
    rows = []
    try:
        fps = cap.get(cv2.CAP_PROP_FPS) or 15.0
        for frame, ts_ms in frames(cap, live=False):
            state, annotated = pipe.process(frame, ts_ms, now=ts_ms / 1000)  # fps from video time, not replay speed
            if writer is None:
                h, w = annotated.shape[:2]
                writer = cv2.VideoWriter(str(mp4_path), cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
            writer.write(annotated)
            rows.append([ts_ms / 1000, int(state.face_found), state.ear, state.head_pitch_deg, state.perclos,
                         state.drowsy_int, state.phone_conf, state.yolo_active_int])
    finally:
        pipe.close()
        cap.release()
        if writer is not None:
            writer.release()
    with open(csv_path, "w", newline="") as f:
        out = csv.writer(f)
        out.writerow(HEADER)
        out.writerows(["" if v is None else v for v in r] for r in rows)
    n = len(rows) or 1
    return (f"{clip.name}: {len(rows)} frames, face found {100 * sum(r[1] for r in rows) / n:.1f}%, "
            f"drowsy {100 * sum(r[5] for r in rows) / n:.1f}%, max PERCLOS {max((r[4] for r in rows), default=0):.2f}, "
            f"max phone_conf {max((r[6] for r in rows), default=0):.2f}, csv {csv_path}, video {mp4_path}")


def main() -> None:
    args = sys.argv[1:]
    yolo = "--yolo" in args
    clips = [a for a in args if a != "--yolo"]
    if not clips:
        raise SystemExit(__doc__)
    for clip in clips:
        print(replay(Path(clip), yolo), flush=True)


if __name__ == "__main__":
    main()
