"""eval/clips_eval.py scoring without a camera or the vision stack: label checks, metrics and the E2/E2b summary.

From the repo root: python -m pytest eval/tests/test_clips_eval.py -p no:cacheprovider
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from clips_eval import metrics, read_labels, summarize  # noqa: E402


def test_metrics_drowsy_is_positive() -> None:
    m = metrics([True, True, False, False], [True, False, True, False])
    assert m["confusion"] == {"tp": 1, "fp": 1, "fn": 1, "tn": 1}
    assert (m["precision"], m["recall"], m["f1"], m["accuracy"]) == (0.5, 0.5, 0.5, 0.5)
    assert metrics([], [])["f1"] == 0.0


def test_read_labels_rejects_an_unknown_label(tmp_path: Path) -> None:
    p = tmp_path / "clips.csv"
    p.write_text("clip,member,label\neval/data/e2/A_x.mp4,A,sleepy\n", encoding="utf-8")
    with pytest.raises(SystemExit, match="bad row"):
        read_labels(p)


def _rows(member: str, n: int) -> list[dict[str, str]]:
    return ([{"clip": f"{member}_d{i}", "member": member, "label": "drowsy"} for i in range(n)]
            + [{"clip": f"{member}_n{i}", "member": member, "label": "normal"} for i in range(n)])


def test_summary_scores_e2_per_member_and_reading_down_separately() -> None:
    rows = _rows("A", 2) + _rows("B", 2) + [{"clip": "A_r0", "member": "A", "label": "reading_down"},
                                            {"clip": "A_r1", "member": "A", "label": "reading_down"}]
    pred = {r["clip"]: {"drowsy": r["label"] == "drowsy", "drowsy_frac": 0.5 if r["label"] == "drowsy" else 0.0}
            for r in rows}
    pred["B_n0"] = {"drowsy": True, "drowsy_frac": 0.2}  # one false alarm for member B
    pred["A_r1"] = {"drowsy": True, "drowsy_frac": 0.4}  # one reading-down false alarm
    s = summarize(rows, pred)
    assert s["e2"]["overall"]["confusion"] == {"tp": 4, "fp": 1, "fn": 0, "tn": 3}
    assert s["e2"]["per_member"]["A"]["f1"] == 1.0
    assert s["e2"]["per_member"]["B"]["precision"] == pytest.approx(2 / 3)
    assert s["e2b"] == {"n": 2, "false_positive_clips": 1, "false_positive_rate": 0.5, "drowsy_frame_fraction": 0.2}
    assert s["check"] == {"e2_rows": 8, "e2_members": 2, "e2_passed": False, "e2b_passed": False}


def test_full_plan_counts_pass_the_check() -> None:
    rows = [r for m in "ABCD" for r in _rows(m, 20)]
    rows += [{"clip": f"r{i}", "member": "A", "label": "reading_down"} for i in range(20)]
    pred = {r["clip"]: {"drowsy": False, "drowsy_frac": 0.0} for r in rows}
    check = summarize(rows, pred)["check"]
    assert check["e2_rows"] == 160 and check["e2_passed"] and check["e2b_passed"]
