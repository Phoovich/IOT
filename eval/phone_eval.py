"""E3 (docs/plan.md §4, issue #29): phone detection on 200 labelled frames, YOLO-only vs YOLO + Gemini.

Input
    eval/labels/phone.csv     frame,label,lookalike,yolo_conf    (one row per frame, 200 for the check)
      frame       privacy crop JPEG, relative to --data-dir (default eval/data/e3/, gitignored). Empty when the
                  frame had no crop: YOLO found no box, or privacy_crop() refused it (a face was left).
      label       phone | no_phone   (ground truth: is the person using a phone in this frame)
      lookalike   for no_phone rows the object in hand: calculator, pencil case, notebook, ... ("none" = nothing);
                  empty for phone rows
      yolo_conf   YOLO11n phone_conf of that frame (C3 pipeline, 0.0 if no box)
    `python vision.py e3 ...` on the Pi writes both (crops + rows); see docs/plan.md E3.

Decisions (plan §1, C3/C4/M7: the backend's rule)
    YOLO-only      phone  if yolo_conf > 0.60
    YOLO + Gemini  phone  if yolo_conf > 0.60; no_phone if < 0.30; in 0.30..0.60 Gemini decides on the crop.
                   No crop, or a Gemini error after retries → the YOLO-only answer, as the live system would.
Only privacy crops (phone box + 15 %, faces filled, BlazeFace-gated) are sent; never a raw frame.

Run (backend image: google-genai, GEMINI_API_KEY/GEMINI_MODEL from .env), from server/:
    docker compose --env-file ../.env run --rm --no-deps -v "$(cd .. && pwd):/repo" -w /repo backend \
        python eval/phone_eval.py
Gemini calls are spaced --pace 13 s (free tier: 5 requests/min per model), so 200 frames with ~100 in the band take
~25 min. Verdicts are cached in <data-dir>/gemini_cache.jsonl, so a rerun or a resume after Ctrl-C costs nothing.
--dry-run skips Gemini (validation + YOLO-only). --synthetic marks a harness test; it may not write
eval/results/phone.json.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import dataclasses
import hashlib
import json
import math
import sys
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
LABELS = ROOT / "eval" / "labels" / "phone.csv"
DATA_DIR = ROOT / "eval" / "data" / "e3"
RESULTS = ROOT / "eval" / "results" / "phone.json"
CONFIRM, BAND_LOW = 0.60, 0.30  # gateway CONFIG.phone_conf_confirm / phone_conf_ambiguous
LABEL_VALUES = ("phone", "no_phone")
EXPECTED_ROWS = 200


@dataclasses.dataclass(frozen=True)
class Row:
    line: int
    frame: str
    label: str
    lookalike: str
    yolo_conf: float

    @property
    def truth(self) -> bool:
        return self.label == "phone"

    @property
    def in_band(self) -> bool:
        return BAND_LOW <= self.yolo_conf <= CONFIRM


def read_labels(path: Path, data_dir: Path) -> tuple[list[Row], list[str]]:
    """Rows plus every problem found (bad label, conf out of range, missing crop for a band row, ...)."""
    rows: list[Row] = []
    problems: list[str] = []
    with path.open(newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        missing = {"frame", "label", "lookalike", "yolo_conf"} - set(reader.fieldnames or ())
        if missing:
            return [], [f"{path}: header lacks {sorted(missing)} (want frame,label,lookalike,yolo_conf)"]
        for i, rec in enumerate(reader, start=2):
            frame, label = (rec["frame"] or "").strip(), (rec["label"] or "").strip()
            try:
                conf = float(rec["yolo_conf"])
            except (TypeError, ValueError):
                problems.append(f"line {i}: yolo_conf {rec['yolo_conf']!r} is not a number")
                continue
            if label not in LABEL_VALUES:
                problems.append(f"line {i}: label {label!r} is not phone/no_phone")
                continue
            if not 0.0 <= conf <= 1.0:
                problems.append(f"line {i}: yolo_conf {conf} outside 0..1")
                continue
            if frame and not (data_dir / frame).is_file():
                problems.append(f"line {i}: crop {frame} not found in {data_dir}")
                continue
            rows.append(Row(i, frame, label, (rec["lookalike"] or "").strip(), conf))
    return rows, problems


def metrics(truth: list[bool], pred: list[bool]) -> dict[str, Any]:
    """Phone is the positive class."""
    tp = sum(t and p for t, p in zip(truth, pred))
    tn = sum(not t and not p for t, p in zip(truth, pred))
    fp = sum(not t and p for t, p in zip(truth, pred))
    fn = sum(t and not p for t, p in zip(truth, pred))
    n = tp + tn + fp + fn
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "n": n,
        "accuracy": (tp + tn) / n if n else 0.0,
        "precision": precision,
        "recall": recall,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "confusion_matrix": {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
                             "rows_truth_cols_pred": [[tp, fn], [fp, tn]], "labels": ["phone", "no_phone"]},
    }


def per_lookalike(rows: list[Row], pred: list[bool]) -> dict[str, dict[str, int]]:
    """For no_phone rows: how often each look-alike was called a phone (false positives)."""
    out: dict[str, Counter[str]] = {}
    for row, p in zip(rows, pred):
        if not row.truth:
            c = out.setdefault(row.lookalike or "none", Counter())
            c["n"] += 1
            c["called_phone"] += int(p)
    return {k: dict(v) for k, v in sorted(out.items())}


def percentile(values: list[int], q: float) -> int | None:
    if not values:
        return None
    s = sorted(values)
    return s[max(0, math.ceil(q * len(s)) - 1)]


class GeminiJudge:
    """gemini.ai_verify with pacing, retries and a cache keyed by (crop bytes, model)."""

    def __init__(self, data_dir: Path, pace_s: float, retries: int, timeout_s: float | None, dry_run: bool) -> None:
        sys.path.insert(0, str(ROOT / "server" / "backend"))
        from app import gemini  # noqa: PLC0415 - needs the backend image

        self.gemini = gemini
        if timeout_s is not None:
            gemini.SETTINGS = dataclasses.replace(gemini.SETTINGS, gemini_timeout_s=timeout_s)
        self.model = gemini.SETTINGS.gemini_model
        self.timeout_s = gemini.SETTINGS.gemini_timeout_s
        self.pace_s, self.retries, self.dry_run = pace_s, retries, dry_run
        self.cache_path = data_dir / "gemini_cache.jsonl"
        self.cache: dict[str, dict[str, Any]] = {}
        if self.cache_path.is_file():
            for line in self.cache_path.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    rec = json.loads(line)
                    self.cache[rec["key"]] = rec
        self.calls = 0  # requests actually sent to Gemini this run
        self.errors: Counter[str] = Counter()
        self.latencies: list[int] = []
        self._last_call = -math.inf

    def _key(self, jpeg: bytes) -> str:
        return f"{self.model}:{hashlib.sha256(jpeg).hexdigest()}"

    def judge(self, jpeg: bytes) -> tuple[bool | None, dict[str, Any]]:
        """(using_phone or None on failure, record). Cached verdicts cost nothing."""
        key = self._key(jpeg)
        if key in self.cache:
            rec = self.cache[key]
            return rec["using_phone_int"] == 1, {**rec, "cached": True}
        if self.dry_run:
            return None, {"error": "dry_run"}
        last_error = "unknown"
        for attempt in range(1 + self.retries):
            wait = self._last_call + self.pace_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last_call = time.monotonic()
            self.calls += 1
            try:
                payload = asyncio.run(self.gemini.ai_verify(jpeg))
            except Exception as exc:  # noqa: BLE001 - timeout, 429, 5xx, bad reply: count and retry
                last_error = _error_kind(exc)
                self.errors[last_error] += 1
                if last_error == "rate_limited":
                    self._last_call = time.monotonic() + 30 - self.pace_s  # back off 30 s, like the backend
                continue
            self.latencies.append(payload.latency_ms)
            rec = {"key": key, **payload.model_dump(), "model": self.model, "attempt": attempt + 1}
            self.cache[key] = rec
            with self.cache_path.open("a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
            return payload.using_phone_int == 1, {**rec, "cached": False}
        return None, {"error": last_error}


def _error_kind(exc: Exception) -> str:
    code = getattr(exc, "code", None)
    if isinstance(exc, TimeoutError):
        return "timeout"
    if code == 429:
        return "rate_limited"
    if code is not None:
        return f"api_{code}"
    return type(exc).__name__


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--labels", type=Path, default=LABELS)
    ap.add_argument("--data-dir", type=Path, default=DATA_DIR)
    ap.add_argument("--out", type=Path, default=RESULTS)
    ap.add_argument("--pace", type=float, default=13.0, help="seconds between Gemini requests (free tier 5/min)")
    ap.add_argument("--retries", type=int, default=2, help="retries per crop after a Gemini error")
    ap.add_argument("--timeout", type=float, default=None, help="Gemini timeout s (default: the backend's, 5 s)")
    ap.add_argument("--dry-run", action="store_true", help="no Gemini: validate + YOLO-only (+ cached verdicts)")
    ap.add_argument("--synthetic", action="store_true", help="harness test on synthetic crops, never real results")
    args = ap.parse_args(argv)
    if args.synthetic and args.out.resolve() == RESULTS.resolve():
        ap.error("--synthetic may not write eval/results/phone.json; pass --out")

    rows, problems = read_labels(args.labels, args.data_dir)
    for p in problems:
        print(f"label problem: {p}", flush=True)
    if problems:
        print(f"{len(problems)} label problem(s): fix {args.labels} first", flush=True)
        return 2
    args.data_dir.mkdir(parents=True, exist_ok=True)
    judge = GeminiJudge(args.data_dir, args.pace, args.retries, args.timeout, args.dry_run)
    band = [r for r in rows if r.in_band]
    print(f"E3: {len(rows)} rows ({Counter(r.label for r in rows)}), {len(band)} in the Gemini band "
          f"{BAND_LOW:.2f}..{CONFIRM:.2f} ({sum(1 for r in band if r.frame)} with a crop), model={judge.model} "
          f"timeout={judge.timeout_s:g}s pace={args.pace:g}s{' DRY RUN' if args.dry_run else ''}"
          f"{' SYNTHETIC' if args.synthetic else ''}", flush=True)

    yolo_pred = [r.yolo_conf > CONFIRM for r in rows]
    fused_pred: list[bool] = []
    per_frame: list[dict[str, Any]] = []
    gemini_used = fallback = no_crop = 0
    for row, yolo in zip(rows, yolo_pred):
        decision, source, verdict = yolo, "yolo", None
        if row.in_band:
            if not row.frame:
                no_crop += 1
                source = "yolo (no crop: refused or no box)"
            else:
                using, verdict = judge.judge((args.data_dir / row.frame).read_bytes())
                if using is None:
                    fallback += 1
                    source = f"yolo (gemini failed: {verdict.get('error')})"
                else:
                    gemini_used += 1
                    decision, source = using, "gemini"
                print(f"  line {row.line} {row.frame} conf {row.yolo_conf:.2f} truth {row.label} -> "
                      f"{'phone' if decision else 'no_phone'} via {source}"
                      f"{' (cached)' if verdict and verdict.get('cached') else ''}", flush=True)
        fused_pred.append(decision)
        per_frame.append({"line": row.line, "frame": row.frame, "label": row.label, "lookalike": row.lookalike,
                          "yolo_conf": row.yolo_conf, "yolo_only": "phone" if yolo else "no_phone",
                          "yolo_gemini": "phone" if decision else "no_phone", "decided_by": source,
                          **({"gemini": {k: verdict[k] for k in ("using_phone_int", "object_seen", "latency_ms")
                                         if k in verdict}} if verdict and "error" not in verdict else {})})

    truth = [r.truth for r in rows]
    result = {
        "step": "E3", "issue": 29, "synthetic": args.synthetic, "dry_run": args.dry_run,
        "generated_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "labels_file": str(args.labels.relative_to(ROOT) if args.labels.is_relative_to(ROOT) else args.labels),
        "rows": len(rows), "check_rows": EXPECTED_ROWS,
        "by_label": dict(Counter(r.label for r in rows)),
        "by_lookalike": dict(Counter(r.lookalike or "none" for r in rows if not r.truth)),
        "thresholds": {"yolo_confirm": CONFIRM, "gemini_band": [BAND_LOW, CONFIRM]},
        "positive_class": "phone",
        "yolo_only": {**metrics(truth, yolo_pred), "lookalikes_called_phone": per_lookalike(rows, yolo_pred)},
        "yolo_gemini": {**metrics(truth, fused_pred), "lookalikes_called_phone": per_lookalike(rows, fused_pred)},
        "gemini": {
            "model": judge.model, "timeout_s": judge.timeout_s, "pace_s": args.pace,
            "band_frames": len(band), "band_frames_without_crop": no_crop,
            "frames_decided_by_gemini": gemini_used, "frames_fallback_to_yolo": fallback,
            "call_count": gemini_used + fallback,  # frames the live system would send to Gemini
            "requests_sent_this_run": judge.calls, "errors_this_run": dict(judge.errors),
            "latency_ms_p50": percentile(judge.latencies, 0.50), "latency_ms_p95": percentile(judge.latencies, 0.95),
            "verdicts_from_cache": sum(1 for f in per_frame if f.get("gemini") is not None) - len(judge.latencies),
        },
        "check": {"rows_200": len(rows) == EXPECTED_ROWS, "accuracy_both": True,
                  "gemini_call_count": True, "no_gemini_failures": fallback == 0},
        "frames": per_frame,
    }
    result["check"]["passed"] = (result["check"]["rows_200"] and result["check"]["no_gemini_failures"]
                                 and not args.dry_run and not args.synthetic)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for name in ("yolo_only", "yolo_gemini"):
        m = result[name]
        cm = m["confusion_matrix"]
        print(f"{name:12} acc {m['accuracy']:.3f} prec {m['precision']:.3f} rec {m['recall']:.3f} f1 {m['f1']:.3f} "
              f"tp {cm['tp']} fp {cm['fp']} fn {cm['fn']} tn {cm['tn']}", flush=True)
    g = result["gemini"]
    print(f"gemini: call_count {g['call_count']} (decided {g['frames_decided_by_gemini']}, fell back "
          f"{g['frames_fallback_to_yolo']}), requests sent {g['requests_sent_this_run']}, errors "
          f"{g['errors_this_run']}, latency p50 {g['latency_ms_p50']} p95 {g['latency_ms_p95']} ms", flush=True)
    print(f"check: {result['check']} -> {args.out}", flush=True)
    return 0 if result["check"]["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
