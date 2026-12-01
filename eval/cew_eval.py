
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

import cv2

PROJECT_ROOT = Path(__file__).resolve().parent.parent
GATEWAY_DIR = PROJECT_ROOT / "gateway"

sys.path.insert(0, str(GATEWAY_DIR))

from vision import FaceMesh, ear_from_landmarks

# ============================================================
# Evaluation settings
# ============================================================

DATASET_DIR = (
    PROJECT_ROOT
    / "eval"
    / "data"
    / "cew"
    / "dataset_B_FacialImages"
)

OUTPUT_FILE = PROJECT_ROOT / "eval" / "results" / "cew.json"

EAR_THRESHOLD = 0.22

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".bmp"}


def get_images(folder: Path):
    """Find all images recursively inside a folder."""
    return sorted(
        path
        for path in folder.rglob("*")
        if path.is_file()
        and path.suffix.lower() in IMAGE_EXTENSIONS
    )


def calculate_metrics(tp, tn, fp, fn):
    """Calculate classification metrics. Closed eye is the positive class."""

    total = tp + tn + fp + fn

    accuracy = (tp + tn) / total if total else 0.0
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0

    f1 = (
        2 * precision * recall / (precision + recall)
        if (precision + recall)
        else 0.0
    )

    return {
        "accuracy": accuracy,
        "precision": precision,
        "recall": recall,
        "f1": f1,
    }


def main():
    closed_dir = DATASET_DIR / "ClosedFace"
    open_dir = DATASET_DIR / "OpenFace"

    if not closed_dir.exists() or not open_dir.exists():
        raise FileNotFoundError(
            f"Dataset folders not found. Expected:\n"
            f"{closed_dir}\n{open_dir}"
        )

    closed_images = get_images(closed_dir)
    open_images = get_images(open_dir)

    print("=" * 60)
    print("FocusDesk - CEW Static Baseline (E1)")
    print("=" * 60)
    print(f"Closed images: {len(closed_images)}")
    print(f"Open images:   {len(open_images)}")
    print(f"Total images:  {len(closed_images) + len(open_images)}")
    print(f"EAR threshold: {EAR_THRESHOLD}")
    print()

    # Confusion matrix:
    # Actual Closed / Predicted Closed = TP
    # Actual Closed / Predicted Open   = FN
    # Actual Open   / Predicted Closed = FP
    # Actual Open   / Predicted Open   = TN

    tp = tn = fp = fn = 0

    detected_by_class = Counter()
    no_face_by_class = Counter()
    unreadable_by_class = Counter()

    ear_values = []

    face_mesh = FaceMesh(video=False)

    try:
        datasets = [
            ("closed", closed_images),
            ("open", open_images),
        ]

        for actual_label, image_paths in datasets:

            print(f"\nProcessing {actual_label.upper()} images...")

            for index, image_path in enumerate(image_paths, start=1):

                image = cv2.imread(str(image_path))

                if image is None:
                    unreadable_by_class[actual_label] += 1
                    continue

                height, width = image.shape[:2]

                landmarks = face_mesh.detect(image)

                if landmarks is None:
                    no_face_by_class[actual_label] += 1
                    continue

                ear = ear_from_landmarks(
                    landmarks,
                    width,
                    height
                )

                if ear is None:
                    no_face_by_class[actual_label] += 1
                    continue

                predicted_label = (
                    "closed" if ear < EAR_THRESHOLD else "open"
                )

                detected_by_class[actual_label] += 1
                ear_values.append(ear)

                if actual_label == "closed":
                    if predicted_label == "closed":
                        tp += 1
                    else:
                        fn += 1

                else:
                    if predicted_label == "closed":
                        fp += 1
                    else:
                        tn += 1

                if index % 100 == 0:
                    print(
                        f"  Processed {index}/{len(image_paths)}"
                    )

    finally:
        face_mesh.close()

    metrics = calculate_metrics(tp, tn, fp, fn)

    total_images = len(closed_images) + len(open_images)
    detected_total = tp + tn + fp + fn

    no_face_total = (
        no_face_by_class["closed"]
        + no_face_by_class["open"]
    )

    unreadable_total = (
        unreadable_by_class["closed"]
        + unreadable_by_class["open"]
    )

    # ========================================================
    # JSON result
    # ========================================================

    result = {
        "dataset": "CEW",
        "ear_threshold": EAR_THRESHOLD,
        "positive_class": "closed",
        "total_images": total_images,

        "n": detected_total,

        "accuracy": metrics["accuracy"],
        "precision": metrics["precision"],
        "recall": metrics["recall"],
        "f1": metrics["f1"],

        "detected_faces": {
            "closed": detected_by_class["closed"],
            "open": detected_by_class["open"],
            "total": detected_total
        },

        "no_face": {
            "closed": no_face_by_class["closed"],
            "open": no_face_by_class["open"],
            "total": no_face_total
        },

        "unreadable": {
            "closed": unreadable_by_class["closed"],
            "open": unreadable_by_class["open"],
            "total": unreadable_total
        },

        "metrics": metrics,

        "confusion_matrix": {
            "labels": ["closed", "open"],
            "matrix": [
                [tp, fn],
                [fp, tn]
            ],
            "true_positive": tp,
            "false_negative": fn,
            "false_positive": fp,
            "true_negative": tn
        },

        "ear_statistics": {
            "mean": (
                sum(ear_values) / len(ear_values)
                if ear_values else None
            ),
            "min": min(ear_values) if ear_values else None,
            "max": max(ear_values) if ear_values else None
        }
    }

    OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)

    with OUTPUT_FILE.open("w", encoding="utf-8") as file:
        json.dump(
            result,
            file,
            indent=4,
            ensure_ascii=False
        )

    print("\n" + "=" * 60)
    print("CEW EVALUATION RESULTS")
    print("=" * 60)

    print(f"Total images:       {total_images}")
    print(f"Detected faces (n): {detected_total}")
    print(f"No face:            {no_face_total}")
    print(f"Unreadable:         {unreadable_total}")

    print("\nConfusion Matrix:")
    print("                 Predicted")
    print("                 Closed   Open")
    print(f"Actual Closed    {tp:6d}   {fn:6d}")
    print(f"Actual Open      {fp:6d}   {tn:6d}")

    print("\nMetrics:")
    print(f"Accuracy:  {metrics['accuracy']:.4f}")
    print(f"Precision: {metrics['precision']:.4f}")
    print(f"Recall:    {metrics['recall']:.4f}")
    print(f"F1:        {metrics['f1']:.4f}")

    print(f"\nSaved result: {OUTPUT_FILE}")
    print("=" * 60)


if __name__ == "__main__":
    main()
