"""eval/phone_eval.py without Gemini requests: label checks, metrics, the band rule, the cache and --dry-run.

Run in the backend image (app.gemini needs google-genai), from the repo root:
    python -m pytest eval/tests -p no:cacheprovider
"""

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval"))

import phone_eval  # noqa: E402
from phone_eval import Row, main, metrics, per_lookalike, percentile, read_labels  # noqa: E402

FIXTURE = Path(__file__).parent / "fixtures" / "phone_synthetic.csv"
CROPS = ROOT / "server" / "backend" / "tests" / "fixtures" / "crops"


def _csv(tmp_path: Path, body: str) -> Path:
    p = tmp_path / "labels.csv"
    p.write_text("frame,label,lookalike,yolo_conf\n" + body, encoding="utf-8")
    return p


def test_synthetic_fixture_reads_clean() -> None:
    rows, problems = read_labels(FIXTURE, CROPS)
    assert problems == [] and len(rows) == 12
    assert [r.line for r in rows if r.in_band] == [3, 4, 6, 7, 8, 9, 11]


@pytest.mark.parametrize(("body", "problem"), [
    ("a.jpg,maybe,,0.5\n", "not phone/no_phone"),
    ("a.jpg,phone,,1.5\n", "outside 0..1"),
    ("a.jpg,phone,,high\n", "not a number"),
    ("missing.jpg,phone,,0.5\n", "not found"),
])
def test_label_problems(tmp_path: Path, body: str, problem: str) -> None:
    rows, problems = read_labels(_csv(tmp_path, body), tmp_path)
    assert rows == [] and len(problems) == 1 and problem in problems[0]


def test_old_header_is_rejected(tmp_path: Path) -> None:
    p = tmp_path / "labels.csv"
    p.write_text("frame,label,lookalike\n", encoding="utf-8")
    assert "header lacks ['yolo_conf']" in read_labels(p, tmp_path)[1][0]


def test_band_edges() -> None:
    def row(conf: float) -> Row:
        return Row(2, "f.jpg", "phone", "", conf)

    assert [row(c).in_band for c in (0.29, 0.30, 0.60, 0.61)] == [False, True, True, False]


def test_metrics_phone_is_positive() -> None:
    m = metrics([True, True, False, False, False], [True, False, True, False, False])
    assert m["confusion_matrix"]["tp"] == 1 and m["confusion_matrix"]["fn"] == 1
    assert m["confusion_matrix"]["fp"] == 1 and m["confusion_matrix"]["tn"] == 2
    assert m["accuracy"] == pytest.approx(0.6) and m["precision"] == 0.5 and m["recall"] == 0.5
    assert m["confusion_matrix"]["rows_truth_cols_pred"] == [[1, 1], [1, 2]]
    assert metrics([], [])["accuracy"] == 0.0


def test_per_lookalike_and_percentile() -> None:
    rows = [Row(2, "", "no_phone", "calculator", 0.5), Row(3, "", "no_phone", "calculator", 0.1),
            Row(4, "", "phone", "", 0.9)]
    assert per_lookalike(rows, [True, False, True]) == {"calculator": {"n": 2, "called_phone": 1}}
    assert percentile([5, 1, 3], 0.95) == 5 and percentile([], 0.5) is None


def test_dry_run_on_the_synthetic_fixture(tmp_path: Path) -> None:
    out = tmp_path / "phone.json"
    code = main(["--labels", str(FIXTURE), "--data-dir", str(tmp_path / "data"), "--out", str(out), "--dry-run",
                 "--synthetic"])
    # --data-dir has no crops, so read_labels flags every named frame
    assert code == 2 and not out.exists()


def test_dry_run_uses_yolo_only_for_the_band(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    for p in CROPS.glob("*.jpg"):
        (data / p.name).write_bytes(p.read_bytes())
    out = tmp_path / "phone.json"
    assert main(["--labels", str(FIXTURE), "--data-dir", str(data), "--out", str(out), "--dry-run",
                 "--synthetic"]) == 1
    result = json.loads(out.read_text())
    assert result["synthetic"] is True and result["rows"] == 12 and result["check"]["passed"] is False
    assert result["yolo_only"]["confusion_matrix"] == result["yolo_gemini"]["confusion_matrix"]
    assert result["yolo_only"]["confusion_matrix"]["tp"] == 1  # only phone_1 is above 0.60
    g = result["gemini"]
    assert g["band_frames"] == 7 and g["band_frames_without_crop"] == 1 and g["requests_sent_this_run"] == 0
    assert g["call_count"] == 6 and g["frames_fallback_to_yolo"] == 6


def test_cached_verdicts_cost_no_request(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    for p in CROPS.glob("*.jpg"):
        (data / p.name).write_bytes(p.read_bytes())
    from app import gemini

    model = gemini.SETTINGS.gemini_model
    with (data / "gemini_cache.jsonl").open("w", encoding="utf-8") as f:
        for name in ("phone_2", "phone_3", "phone_5", "calculator", "notebook", "eraser"):
            key = f"{model}:{hashlib.sha256((data / f'{name}.jpg').read_bytes()).hexdigest()}"
            using = int(name.startswith("phone"))
            f.write(json.dumps({"key": key, "using_phone_int": using, "object_seen": name, "latency_ms": 1000}) + "\n")
    out = tmp_path / "phone.json"
    main(["--labels", str(FIXTURE), "--data-dir", str(data), "--out", str(out), "--synthetic"])
    result = json.loads(out.read_text())
    g = result["gemini"]
    assert g["requests_sent_this_run"] == 0 and g["frames_decided_by_gemini"] == 6 and g["verdicts_from_cache"] == 6
    # Gemini fixes phone_2/3/5 (band phones) and keeps calculator/notebook/eraser negative
    assert result["yolo_gemini"]["confusion_matrix"] == {**result["yolo_gemini"]["confusion_matrix"],
                                                        "tp": 4, "fp": 0, "fn": 2, "tn": 6}
    assert result["yolo_only"]["accuracy"] == pytest.approx(7 / 12)
    assert result["yolo_gemini"]["accuracy"] == pytest.approx(10 / 12)


def test_synthetic_may_not_write_the_real_results(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        main(["--labels", str(FIXTURE), "--data-dir", str(CROPS), "--synthetic", "--dry-run"])
    assert "may not write eval/results/phone.json" in capsys.readouterr().err
    assert phone_eval.RESULTS.name == "phone.json"
