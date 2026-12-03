"""evals/hatejudge/eval_judge.py 테스트 (API 호출 없음, 가짜 태스크 함수 주입).

실행: .venv/bin/python -m unittest discover -s evals/hatejudge -p "test_*.py" -v
"""

import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_judge  # noqa: E402
import hj_common as hc  # noqa: E402
import hj_fakes as fk  # noqa: E402


def row(rid, label):
    return {"id": rid, "source": {"dataset": "K-HATERS 2.0", "split": "val", "orig_id": 1},
            "text": f"댓글 {rid}", "label": label, "targets": [], "offensive_offsets": [], "target_offsets": []}


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (6문항)
#
#  id  정답        예측
#  N1  normal      normal       맞음 (이진도 맞음)
#  N2  normal      offensive    틀림 (이진 틀림)
#  O1  offensive   offensive    맞음 (이진 맞음)
#  H1  L1_hate     L2_hate      틀림 (이진은 둘 다 normal 아님 -> 맞음)
#  H2  L2_hate     (예외) 오류  틀림 (이진 틀림)
#  H3  L2_hate     "hate" -> 허용 등급 아님 -> 오류 (이진 틀림)
#
# accuracy = 2/6, n_errors = 2, binary_acc = 3/6 = 0.5
# normal    TP1 예측1 정답2 -> P1   R0.5 F1 2/3
# offensive TP1 예측2 정답1 -> P0.5 R1   F1 2/3
# L1_hate   TP0 예측0 정답1 -> 0 / L2_hate TP0 예측1 정답2 -> 0
# macro_f1 = (2/3 + 2/3) / 4 = 1/3, weighted_f1 = (2/3*2 + 2/3*1) / 6 = 1/3
# ---------------------------------------------------------------------------
ROWS = [row("N1", "normal"), row("N2", "normal"), row("O1", "offensive"),
        row("H1", "L1_hate"), row("H2", "L2_hate"), row("H3", "L2_hate")]
RESPONSES = {
    "댓글 N1": fk.ok({"basis": "칭찬", "label": "normal"}),
    "댓글 N2": fk.ok({"basis": "비꼼", "label": "offensive"}),
    "댓글 O1": fk.ok({"basis": "욕", "label": "offensive"}),
    "댓글 H1": fk.ok({"basis": "혐오", "label": "L2_hate"}),
    "댓글 H2": ConnectionError("네트워크 끊김"),
    "댓글 H3": fk.ok({"basis": "?", "label": "hate"}),
}


def results_of(rows=ROWS, responses=RESPONSES):
    fn = fk.Recorder(responses)
    return [eval_judge.build_result(r, hc.call_task(lambda r=r: eval_judge.call(fn, r, "v1"))) for r in rows]


def write_rows(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def run_main(argv, responses=RESPONSES):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = eval_judge.main(argv, task_fn=fk.Recorder(responses), fingerprint_fn=lambda t, v: "abcdef123456",
                               model=fk.MODEL, now=fk.FIXED_NOW, versions=fk.VERSIONS)
    return code, out.getvalue()


class MetricsTest(unittest.TestCase):
    def test_metrics_hand_calculated(self):
        results = results_of()
        self.assertEqual([r["pred"] for r in results],
                         ["normal", "offensive", "offensive", "L2_hate", hc.ERROR, hc.ERROR])
        m = eval_judge.compute_metrics(results)
        self.assertEqual((m["n"], m["n_errors"]), (6, 2))
        self.assertAlmostEqual(m["accuracy"], 2 / 6)
        self.assertAlmostEqual(m["binary_acc"], 0.5)
        self.assertAlmostEqual(m["per_label"]["normal"]["f1"], 2 / 3)
        self.assertAlmostEqual(m["per_label"]["offensive"]["f1"], 2 / 3)
        self.assertEqual((m["per_label"]["L1_hate"]["f1"], m["per_label"]["L2_hate"]["f1"]), (0, 0))
        self.assertAlmostEqual(m["macro_f1"], 1 / 3)
        self.assertAlmostEqual(m["weighted_f1"], 1 / 3)
        values = eval_judge.metric_values(m)
        self.assertEqual(list(values), eval_judge.METRIC_COLUMNS)
        self.assertIn("허용되지 않은 등급", results[5]["error"])

    def test_confusion_rows(self):
        rows = eval_judge.confusion_rows(results_of())
        self.assertEqual(rows[0], ["정답\\예측"] + hc.LABELS + [hc.ERROR, "합계"])
        self.assertEqual(rows[1], ["normal", 1, 1, 0, 0, 0, 2])
        self.assertEqual(rows[4], ["L2_hate", 0, 0, 0, 0, 2, 2])

    def test_refusal_counted_as_error(self):
        responses = {"댓글 N1": fk.failed("거절(refusal): 정책")}
        results = results_of([row("N1", "normal")], responses)
        self.assertEqual((results[0]["pred"], results[0]["correct"]), (hc.ERROR, False))
        self.assertEqual(eval_judge.compute_metrics(results)["n_errors"], 1)
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "d.jsonl"
            write_rows(data, [row("N1", "normal")])
            code, _ = run_main(["--data", str(data), "--change", "t", "--results-dir", tmp], responses)
            self.assertEqual(code, 0)


class MainTest(unittest.TestCase):
    def test_main_writes_csv_and_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "d.jsonl"
            write_rows(data, ROWS)
            res = Path(tmp) / "res"
            code, out = run_main(["--data", str(data), "--change", "기준선", "--results-dir", str(res)])
            self.assertEqual(code, 0)
            with open(res / "judge_runs.csv", encoding="utf-8-sig") as f:
                rows = list(csv.reader(f))
            self.assertEqual(rows[0], eval_judge.COLUMNS)
            self.assertEqual(len(rows), 2)
            rec = dict(zip(rows[0], rows[1]))
            self.assertEqual((rec["task"], rec["version"], rec["n"], rec["n_errors"]), ("judge", "v1", "6", "2"))
            self.assertEqual(rec["run_id"], "20261126-090000-abcdef")
            for col in ("confusion_file", "metrics_file", "predictions_file"):
                self.assertTrue((res / rec[col]).is_file(), col)
            preds = [json.loads(line) for line in (res / rec["predictions_file"]).read_text(encoding="utf-8").splitlines()]
            self.assertEqual(preds[0]["input"], {"text": "댓글 H1"})
            self.assertEqual(preds[0]["gold"], {"label": "L1_hate"})

    def test_repeat_and_unknown_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "d.jsonl"
            write_rows(data, ROWS)
            res = Path(tmp) / "res"
            run_main(["--data", str(data), "--change", "t", "--results-dir", str(res), "--repeat", "2"])
            with open(res / "judge_runs.csv", encoding="utf-8-sig") as f:
                names = [r["name"] for r in csv.DictReader(f)]
            self.assertEqual(names, ["r1", "r2"])
            res2 = Path(tmp) / "res2"
            with self.assertRaises(SystemExit):
                run_main(["--data", str(data), "--change", "t", "--results-dir", str(res2), "--version", "v9"])
            self.assertFalse(res2.exists())


if __name__ == "__main__":
    unittest.main()
