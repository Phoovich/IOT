"""Steps E2 and E2b in docs/plan.md: drowsiness accuracy on the team's own webcam clips.

Record (from the repo root, on a machine with a webcam and the gateway vision stack):
    python eval/clips_eval.py record --member A --label drowsy --n 20
    python eval/clips_eval.py record --member A --label normal --n 20
    python eval/clips_eval.py record --member A --label reading_down --n 5
Each take is 7 s looking straight (calibration), a beep, then --action-s of the action. Clips go to the
gitignored eval/data/e2/ and one row per finished take is appended to eval/labels/clips.csv.

Score:
    python eval/clips_eval.py score
Replays every clip through gateway/vision.py's VisionPipeline (demo PERCLOS window, as in the video) and
calls a clip drowsy when drowsy_int is 1 on any frame after the beep. Writes eval/results/clips.json:
P/R/F1 with drowsy as the positive class, per member and overall, over drowsy and normal clips (E2), and
the false-positive rate on reading_down clips (E2b).
"""

import argparse
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "eval" / "labels" / "clips.csv"
DATA = ROOT / "eval" / "data" / "e2"
RESULT = ROOT / "eval" / "results" / "clips.json"
HEADER = ["clip", "member", "label"]
KINDS = ("drowsy", "normal", "reading_down")
PROMPTS = {  # ASCII: the preview window's font has no Thai
    "drowsy": "ACT SLEEPY: EYES CLOSED OR DROOPING, HEAD MAY NOD",
    "normal": "WORK NORMALLY: LOOK AT SCREEN OR NOTES, BLINK AS USUAL",
    "reading_down": "READ OR WRITE ON THE DESK, HEAD DOWN, EYES OPEN",
}
E2_PER_MEMBER = 20  # plan E2: 4 members x (20 drowsy + 20 normal)
E2B_MIN = 20


def read_labels(path: Path = LABELS) -> list[dict[str, str]]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for i, r in enumerate(rows, start=2):
        if r["label"] not in KINDS or not r["member"] or not r["clip"]:
            raise SystemExit(f"{path}:{i}: bad row {r}")
    return rows


def metrics(truth: list[bool], pred: list[bool]) -> dict[str, Any]:
    """Drowsy is the positive class."""
    tp = sum(t and p for t, p in zip(truth, pred))
    fp = sum(not t and p for t, p in zip(truth, pred))
    fn = sum(t and not p for t, p in zip(truth, pred))
    tn = len(truth) - tp - fp - fn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {"n": len(truth), "accuracy": (tp + tn) / len(truth) if truth else 0.0,
            "precision": precision, "recall": recall,
            "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
            "confusion": {"tp": tp, "fp": fp, "fn": fn, "tn": tn}}


def summarize(rows: list[dict[str, str]], pred: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """rows from clips.csv; pred maps clip -> {"drowsy": bool, "drowsy_frac": float}."""
    e2 = [r for r in rows if r["label"] != "reading_down"]
    rd = [r for r in rows if r["label"] == "reading_down"]
    by_member: dict[str, list[dict[str, str]]] = defaultdict(list)
    for r in e2:
        by_member[r["member"]].append(r)

    def score(rs: list[dict[str, str]]) -> dict[str, Any]:
        return metrics([r["label"] == "drowsy" for r in rs], [pred[r["clip"]]["drowsy"] for r in rs])

    counts = {m: {k: sum(r["label"] == k for r in rs) for k in ("drowsy", "normal")} for m, rs in by_member.items()}
    return {
        "e2": {"overall": score(e2), "per_member": {m: score(rs) for m, rs in sorted(by_member.items())},
               "counts": counts},
        "e2b": {"n": len(rd), "false_positive_clips": sum(pred[r["clip"]]["drowsy"] for r in rd),
                "false_positive_rate": sum(pred[r["clip"]]["drowsy"] for r in rd) / len(rd) if rd else None,
                "drowsy_frame_fraction": (sum(pred[r["clip"]]["drowsy_frac"] for r in rd) / len(rd)) if rd else None},
        "check": {
            "e2_rows": len(e2), "e2_members": len(by_member),
            "e2_passed": len(by_member) >= 4 and all(c == {"drowsy": E2_PER_MEMBER, "normal": E2_PER_MEMBER}
                                                     for c in counts.values()),
            "e2b_passed": len(rd) >= E2B_MIN,
        },
        "clips": {r["clip"]: {**r, **pred[r["clip"]]} for r in rows},
    }


def replay(clip: Path) -> dict[str, Any]:
    from vision import CLIP_STRAIGHT_S, VisionPipeline, frames, open_source

    cap = open_source(str(clip))
    pipe = VisionPipeline()  # demo PERCLOS window and YOLO off (docked), as in the video
    after = []
    try:
        for frame, ts_ms in frames(cap, live=False):
            state, _ = pipe.process(frame, ts_ms, now=ts_ms / 1000)
            if ts_ms / 1000 >= CLIP_STRAIGHT_S:
                after.append(state.drowsy_int)
    finally:
        pipe.close()
        cap.release()
    return {"drowsy": any(after), "drowsy_frac": sum(after) / len(after) if after else 0.0}


def cmd_score(_: argparse.Namespace) -> int:
    rows = read_labels()
    if not rows:
        raise SystemExit(f"{LABELS} has no rows yet: record clips first")
    pred = {}
    for r in rows:
        path = ROOT / r["clip"]
        if not path.exists():
            raise SystemExit(f"missing clip {path} (listed in {LABELS})")
        pred[r["clip"]] = replay(path)
        print(f"{r['clip']}: {r['label']:12} -> drowsy={int(pred[r['clip']]['drowsy'])}", flush=True)
    result = summarize(rows, pred)
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    o, b = result["e2"]["overall"], result["e2b"]
    print(f"E2 n={o['n']} P={o['precision']:.3f} R={o['recall']:.3f} F1={o['f1']:.3f} | "
          f"E2b n={b['n']} FP rate={b['false_positive_rate']} -> {RESULT}")
    return 0


def cmd_record(args: argparse.Namespace) -> int:
    import vision
    from config import CONFIG

    vision.CLIP_ACTION_S = args.action_s  # cmd_record reads it at call time
    vision.CLIP_ACTIONS["e2"] = PROMPTS[args.label]
    DATA.mkdir(parents=True, exist_ok=True)
    if not LABELS.exists() or not LABELS.read_text(encoding="utf-8").strip():
        LABELS.write_text(",".join(HEADER) + "\n", encoding="utf-8")
    done = {r["clip"] for r in read_labels()}
    i = 0
    for _ in range(args.n):
        while (clip := DATA / f"{args.member}_{args.label}_{i:02d}.mp4").relative_to(ROOT).as_posix() in done:
            i += 1
        input(f"\n[{args.member} {args.label}] take {clip.name}: press Enter, look straight until the beep... ")
        code = vision.cmd_record(argparse.Namespace(action="e2", out=str(clip), fps=15.0, prep=3.0,
                                                    source=CONFIG.camera_source, show=True))
        if code != 0 or not clip.exists():
            print(f"take {clip.name} not saved (exit {code}); stopping", file=sys.stderr)
            return 1
        with open(LABELS, "a", newline="", encoding="utf-8") as f:
            csv.writer(f).writerow([clip.relative_to(ROOT).as_posix(), args.member, args.label])
        done.add(clip.relative_to(ROOT).as_posix())
    return 0


def main(argv: list[str] | None = None) -> int:
    sys.path.insert(0, str(ROOT / "gateway"))
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("record", help="record N labelled takes on the webcam")
    r.add_argument("--member", required=True, help="a short member code such as A, B, C, D (no names)")
    r.add_argument("--label", required=True, choices=KINDS)
    r.add_argument("--n", type=int, default=20)
    r.add_argument("--action-s", type=float, default=15.0, help="seconds after the beep (15 s fills the demo window)")
    sub.add_parser("score", help="replay every clip and write eval/results/clips.json")
    args = p.parse_args(argv)
    return {"record": cmd_record, "score": cmd_score}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
