"""evals/hatejudge/eval_ext.py 테스트 (API 호출 없음, 가짜 태스크 함수 주입).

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
import eval_ext  # noqa: E402
import hj_common as hc  # noqa: E402
import hj_fakes as fk  # noqa: E402

TEXT = "군대도 안간 놈 이 주둥아리 는 씽씽하네..보수 놈 들..군대는 안가고 애국이냐..#@이름#,#@이름#,"


def row(rid, text, label, targets, off=(), tgt=()):
    return {"id": rid, "source": {"dataset": "K-HATERS 2.0", "split": "val", "orig_id": 1}, "text": text,
            "label": label, "targets": list(targets), "offensive_offsets": [list(o) for o in off],
            "target_offsets": [list(t) for t in tgt]}


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (3문항)
#
#  E1 (README 예시 문장, L1_hate)
#     정답 targets {political, others}, 예측 {political}
#     정답 offensive [[7,8],[11,15]] -> {7,11,12,13,14}, 예측 ["주둥아리", "없는말"] -> {11..14}, 못 찾음 3글자
#     정답 target [[24,26]] -> {24,25}, 예측 ["보수"] -> {24,25}
#  E2 정답 {individual} 예측 {individual}, 정답 구간 없음 -> 구간 지표에서 빠짐
#  E3 정답 {gender}, 예측 targets ["hate"] -> 오류
#
# target_exact = 1/3 (E2)
# 대상 micro: TP 2 (E1 political, E2 individual), FP 0, FN 2 (E1 others, E3 gender) -> P 1.0, R 0.5, F1 2/3
# off_span (E1만): tp 4, fp 3 (못 찾음), fn 1 (7) -> P 4/7, R 4/5, F1 2/3
# tgt_span (E1만): tp 2, fp 0, fn 0 -> F1 1.0
# span_missing_rate = 못 찾은 span 1 / 예측 span 3 = 1/3
# ---------------------------------------------------------------------------
ROWS = [row("E1", TEXT, "L1_hate", ["political", "others"], off=[[7, 8], [11, 15]], tgt=[[24, 26]]),
        row("E2", "댓글 E2", "offensive", ["individual"]),
        row("E3", "댓글 E3", "L2_hate", ["gender"])]
RESPONSES = {
    TEXT: fk.ok({"targets": ["political"], "offensive_spans": ["주둥아리", "없는말"], "target_spans": ["보수"]}),
    "댓글 E2": fk.ok({"targets": ["individual"], "offensive_spans": [], "target_spans": []}),
    "댓글 E3": fk.ok({"targets": ["hate"], "offensive_spans": [], "target_spans": []}),
}


def results_of(rows=ROWS, responses=RESPONSES):
    fn = fk.Recorder(responses)
    return [eval_ext.build_result(r, hc.call_task(lambda r=r: eval_ext.call(fn, r, "v1"))) for r in rows]


class MetricsTest(unittest.TestCase):
    def test_call_passes_label(self):
        fn = fk.Recorder(RESPONSES)
        eval_ext.call(fn, ROWS[0], "v1")
        self.assertEqual(fn.calls, [(TEXT, ("L1_hate",), "v1")])

    def test_target_metrics(self):
        results = results_of()
        self.assertIn("허용되지 않은 대상 유형", results[2]["error"])
        m = eval_ext.compute_metrics(results)
        self.assertEqual((m["n"], m["n_errors"]), (3, 1))
        self.assertAlmostEqual(m["target_exact"], 1 / 3)
        self.assertAlmostEqual(m["target_precision"], 1.0)
        self.assertAlmostEqual(m["target_recall"], 0.5)
        self.assertAlmostEqual(m["target_micro_f1"], 2 / 3)

    def test_span_metrics(self):
        m = eval_ext.compute_metrics(results_of())
        self.assertEqual((m["n_off_span_rows"], m["n_tgt_span_rows"]), (1, 1))
        self.assertAlmostEqual(m["off_span_f1"], 2 / 3)
        self.assertAlmostEqual(m["tgt_span_f1"], 1.0)
        self.assertAlmostEqual(m["span_missing_rate"], 1 / 3)
        without_e1 = eval_ext.compute_metrics(results_of(ROWS[1:]))
        self.assertEqual((without_e1["n_off_span_rows"], without_e1["off_span_f1"], without_e1["tgt_span_f1"]),
                         (0, None, None))
        self.assertIsNone(without_e1["span_missing_rate"])  # 예측 span 이 하나도 없으면 빈 칸
        self.assertEqual(list(eval_ext.metric_values(m)), eval_ext.METRIC_COLUMNS)

    def test_error_row_spans_count_as_missed(self):
        rows = [row("E4", TEXT, "L1_hate", ["political"], off=[[11, 15]], tgt=[[24, 26]])]
        m = eval_ext.compute_metrics(results_of(rows, {TEXT: ConnectionError("끊김")}))
        self.assertEqual((m["n_errors"], m["n_off_span_rows"]), (1, 1))
        self.assertEqual(m["off_span_f1"], 0)
        self.assertEqual(m["target_micro_f1"], 0)

    def test_confusion_rows(self):
        rows = eval_ext.confusion_rows(results_of())
        self.assertEqual(rows[0], ["대상 유형", "TP", "FP", "FN", "support"])
        self.assertEqual(len(rows), 1 + len(hc.TARGETS))
        by = {r[0]: r[1:] for r in rows[1:]}
        self.assertEqual(by["political"], [1, 0, 0, 1])
        self.assertEqual(by["others"], [0, 0, 1, 1])
        self.assertEqual(by["gender"], [0, 0, 1, 1])

    def test_validate_rows(self):
        bad = [row("X", "짧음", "L1_hate", ["hate"], off=[[0, 9]])]
        errors = eval_ext.validate_rows(bad)
        self.assertTrue(any("targets" in e for e in errors), errors)
        self.assertTrue(any("offensive_offsets" in e for e in errors), errors)
        self.assertEqual(eval_ext.validate_rows(ROWS), [])


class MainTest(unittest.TestCase):
    def test_main_writes_csv(self):
        with tempfile.TemporaryDirectory() as tmp:
            data = Path(tmp) / "d.jsonl"
            data.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in ROWS), encoding="utf-8")
            res = Path(tmp) / "res"
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                code = eval_ext.main(["--data", str(data), "--change", "기준선", "--results-dir", str(res)],
                                     task_fn=fk.Recorder(RESPONSES), fingerprint_fn=lambda t, v: "abcdef123456",
                                     model=fk.MODEL, now=fk.FIXED_NOW, versions=fk.VERSIONS)
            self.assertEqual(code, 0)
            with open(res / "ext_runs.csv", encoding="utf-8-sig") as f:
                rows = list(csv.DictReader(f))
            self.assertEqual(len(rows), 1)
            self.assertEqual(list(rows[0]), eval_ext.COLUMNS)
            self.assertEqual((rows[0]["task"], rows[0]["n_errors"], rows[0]["n_off_span_rows"]), ("ext", "1", "1"))


if __name__ == "__main__":
    unittest.main()
