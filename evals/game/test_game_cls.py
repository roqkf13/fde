"""evals/game/eval_cls.py 테스트 (API 호출 없음, 가짜 태스크 함수 주입).

실행: .venv/bin/python -m unittest discover -s evals/game -p "test_*.py" -v
"""

import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_cls  # noqa: E402
import game_fakes as fk  # noqa: E402

ABUSE, TROLL, AFK, CHEAT, BOOST, ETC, UNKNOWN = eval_cls.LABELS


def row(rid, label, difficulty):
    return {"id": rid, "report": f"신고 {rid}", "label": label, "difficulty": difficulty, "tags": [], "rationale": ""}


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (6문항)
#
#  id  난이도  정답        예측
#  C1  easy    욕설·비하   욕설·비하      맞음
#  C2  easy    욕설·비하   고의 트롤      틀림
#  C3  easy    고의 트롤   고의 트롤      맞음
#  C4  medium  탈주·잠수   (예외) 오류
#  C5  hard    판단 불가   "스팸" -> 허용 유형 아님 -> 오류
#  C6  hard    기타        기타           맞음
#
# accuracy = 3/6 = 0.5, n_errors = 2 (C4, C5)
# 유형별: 욕설·비하 TP1 예측1 정답2 -> P1 R0.5 F1 2/3 / 고의 트롤 TP1 예측2 정답1 -> P0.5 R1 F1 2/3
#         탈주·잠수 0 / 불법 프로그램 0 / 대리 게임 0 / 기타 P1 R1 F1 1 / 판단 불가 0
# macro_f1 = (2/3 + 2/3 + 1) / 7 = 1/3, weighted_f1 = (2/3*2 + 2/3*1 + 0 + 1*1 + 0) / 6 = 0.5
# 난이도별: easy 2/3, medium 0/1, hard 1/2
# 토큰: 응답이 있는 5문항(C5 포함) x (100, 20, 10, 5) -> 500, 100, 50, 25
#   비용 (500*0.10 + 100*0.50 + 50*0.01 + 25*0.125) / 1e6 = 103.625e-6 -> 0.000104, 문항당 /6 -> 0.000017
# ---------------------------------------------------------------------------
ROWS = [row("C1", ABUSE, "easy"), row("C2", ABUSE, "easy"), row("C3", TROLL, "easy"),
        row("C4", AFK, "medium"), row("C5", UNKNOWN, "hard"), row("C6", ETC, "hard")]
RESPONSES = {
    "신고 C1": fk.ok({"basis": "욕설", "category": ABUSE}),
    "신고 C2": fk.ok({"basis": "트롤", "category": TROLL}),
    "신고 C3": fk.ok({"basis": "트롤", "category": TROLL}),
    "신고 C4": ConnectionError("네트워크 끊김"),
    "신고 C5": fk.ok({"basis": "?", "category": "스팸"}),
    "신고 C6": fk.ok({"basis": "닉네임", "category": ETC}),
}


def results_of(rows=ROWS):
    fn = fk.Recorder(RESPONSES)
    import game_common as gc
    return [eval_cls.build_result(r, gc.call_task(lambda r=r: eval_cls.call(fn, r, "v1"))) for r in rows]


class MetricsTest(unittest.TestCase):
    def test_hand_computed(self):
        m = eval_cls.compute_metrics(results_of())
        self.assertEqual((m["n"], m["n_errors"]), (6, 2))
        self.assertAlmostEqual(m["accuracy"], 0.5)
        self.assertAlmostEqual(m["macro_f1"], 1 / 3)
        self.assertAlmostEqual(m["weighted_f1"], 0.5)
        pl = m["per_label"]
        self.assertEqual((pl[ABUSE]["precision"], pl[ABUSE]["recall"]), (1.0, 0.5))
        self.assertAlmostEqual(pl[ABUSE]["f1"], 2 / 3)
        self.assertEqual((pl[TROLL]["precision"], pl[TROLL]["recall"]), (0.5, 1.0))
        self.assertEqual(pl[ETC]["f1"], 1.0)
        for label in (AFK, CHEAT, BOOST, UNKNOWN):
            self.assertEqual(pl[label]["f1"], 0.0, label)
        self.assertEqual((pl[AFK]["support"], pl[CHEAT]["support"]), (1, 0))
        d = m["acc_by_difficulty"]
        self.assertAlmostEqual(d["easy"], 2 / 3)
        self.assertEqual((d["medium"], d["hard"]), (0.0, 0.5))

    def test_invalid_category_is_error(self):
        r = results_of()[4]
        self.assertEqual(r["pred"], "오류")
        self.assertIn("허용되지 않은 유형", r["error"])
        self.assertIsNotNone(r["raw_excerpt"])  # 원인 확인용 응답 앞부분
        self.assertIsNone(results_of()[0]["raw_excerpt"])

    def test_confusion(self):
        rows = eval_cls.confusion_rows(results_of())
        self.assertEqual(rows[0], ["정답\\예측"] + eval_cls.LABELS + ["오류", "합계"])
        self.assertEqual(len(rows), 8)  # 헤더 + 7유형
        body = {r[0]: r[1:] for r in rows[1:]}
        self.assertEqual(body[ABUSE], [1, 1, 0, 0, 0, 0, 0, 0, 2])
        self.assertEqual(body[AFK], [0, 0, 0, 0, 0, 0, 0, 1, 1])
        self.assertEqual(body[UNKNOWN], [0, 0, 0, 0, 0, 0, 0, 1, 1])
        self.assertEqual(body[CHEAT], [0] * 9)

    def test_no_difficulty_items_is_none(self):
        m = eval_cls.compute_metrics(results_of(ROWS[:3]))
        self.assertIsNone(m["acc_by_difficulty"]["hard"])


class ValidationTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(eval_cls.validate_rows(ROWS), [])

    def test_bad_label(self):
        errs = eval_cls.validate_rows([row("X1", "스팸", "easy")])
        self.assertEqual(len(errs), 1)
        self.assertTrue(errs[0].startswith("X1: label"))


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / "cls.jsonl"
        self.results = self.dir / "results"
        fk.write_jsonl(self.data, ROWS)
        self.fn = fk.Recorder(RESPONSES)

    def main(self, extra, **kw):
        argv = ["--data", str(self.data), "--results-dir", str(self.results), "--workers", "3"] + extra
        kw.setdefault("task_fn", self.fn)
        kw.setdefault("fingerprint_fn", fk.fake_fingerprint)
        kw.setdefault("model", fk.MODEL)
        kw.setdefault("versions", fk.VERSIONS)
        kw.setdefault("now", fk.FIXED_NOW)
        return fk.run_main(eval_cls, argv, **kw)

    def runs(self):
        return fk.read_csv(self.results / "cls_runs.csv")

    def test_full_flow(self):
        code, out = self.main(["--change", "첫 실험", "--name", "기본"])
        self.assertEqual(code, 0)
        (run,) = self.runs()
        self.assertEqual(list(run), eval_cls.COLUMNS)
        self.assertEqual((run["task"], run["name"], run["change"], run["version"], run["model"]),
                         ("cls", "기본", "첫 실험", "v1", fk.MODEL))  # 버전 기본값 = 주입한 목록의 첫 번째
        self.assertEqual(run["prompt_sha"], fk.fake_fingerprint("cls", "v1"))
        self.assertTrue(run["run_id"].startswith("20261124-093000-" + run["prompt_sha"][:6]))
        self.assertEqual((run["date"], run["datetime"]), ("2026-11-24", "2026-11-24T09:30:00"))
        self.assertEqual((run["n"], run["n_errors"]), ("6", "2"))
        self.assertEqual((run["accuracy"], run["macro_f1"], run["weighted_f1"]), ("0.5", "0.3333", "0.5"))
        self.assertEqual((run["f1_욕설·비하"], run["f1_고의트롤"], run["f1_기타"], run["f1_판단불가"]),
                         ("0.6667", "0.6667", "1.0", "0.0"))
        self.assertEqual((run["acc_easy"], run["acc_medium"], run["acc_hard"]), ("0.6667", "0.0", "0.5"))
        self.assertEqual((run["input_tokens"], run["output_tokens"], run["cache_read_tokens"],
                          run["cache_write_tokens"]), ("500", "100", "50", "25"))
        self.assertEqual((run["cost_usd"], run["cost_per_item_usd"]), ("0.000104", "0.000017"))
        self.assertEqual(run["pricing"], "claude-haiku-5-5@2026-11-21")
        self.assertEqual(len(self.fn.calls), 6)
        self.assertEqual(self.fn.calls[0][1], {"version": "v1"})

        conf = fk.read_rows(self.results / run["confusion_file"])
        self.assertEqual(len(conf), 8)
        self.assertEqual(conf[1], [ABUSE, "1", "1", "0", "0", "0", "0", "0", "0", "2"])
        detail = json.loads((self.results / run["metrics_file"]).read_text(encoding="utf-8"))
        self.assertEqual(detail["per_label"][ABUSE]["precision"], 1.0)  # P/R 은 지표 상세 파일에 저장
        self.assertEqual(detail["per_label"][TROLL]["recall"], 1.0)
        preds = {p["id"]: p for p in fk.read_jsonl(self.results / run["predictions_file"])}
        self.assertEqual(list(preds), ["C1", "C2", "C3", "C4", "C5", "C6"])
        self.assertEqual(preds["C2"]["input"], {"report": "신고 C2"})
        self.assertEqual((preds["C2"]["gold"], preds["C2"]["pred"]["category"], preds["C2"]["correct"]),
                         ({"label": ABUSE}, TROLL, False))
        self.assertIn("ConnectionError", preds["C4"]["error"])
        self.assertEqual(preds["C4"]["pred"]["category"], "오류")
        for key in ("latency_sec", "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
                    "cost_usd", "error", "raw_excerpt"):
            self.assertIn(key, preds["C1"])
        self.assertAlmostEqual(preds["C1"]["cost_usd"], (100 * 0.10 + 20 * 0.50 + 10 * 0.01 + 5 * 0.125) / 1e6)
        self.assertIn("[혼동 행렬]", out)
        self.assertIn("C2: 욕설·비하 -> 고의 트롤", out)
        self.assertIn("[속도와 비용]", out)

    def test_version_option_and_unknown_version(self):
        self.main(["--change", "v2", "--version", "v2"])
        self.assertEqual(self.runs()[0]["version"], "v2")
        self.assertEqual(self.runs()[0]["prompt_sha"], fk.fake_fingerprint("cls", "v2"))
        calls = len(self.fn.calls)
        with self.assertRaises(SystemExit) as cm:
            self.main(["--change", "x", "--version", "v9"])
        self.assertIn("v9", str(cm.exception))
        self.assertEqual(len(self.fn.calls), calls)

    def test_repeat_produces_n_rows_and_summary(self):
        code, out = self.main(["--change", "반복", "--name", "실험", "--repeat", "3"])
        self.assertEqual(code, 0)
        runs = self.runs()
        self.assertEqual([r["name"] for r in runs], ["실험-r1", "실험-r2", "실험-r3"])
        self.assertEqual(len({r["run_id"] for r in runs}), 3)
        self.assertEqual(runs[1]["run_id"], runs[0]["run_id"] + "-2")
        self.assertEqual(len(self.fn.calls), 18)
        for r in runs:
            self.assertTrue((self.results / r["predictions_file"]).is_file())
        self.assertIn("[반복 3회 요약]", out)
        summary = out.split("[반복 3회 요약]")[1]
        self.assertRegex(summary, r"accuracy\s+0\.5000 ± 0\.0000\s+0\.5000\s+0\.5000\s+0\.5000")
        self.assertIn("macro_f1", summary)
        self.assertRegex(summary, r"cost_usd\s+0\.000104 ± 0\.000000")
        self.assertIn("avg_latency_sec", summary)

    def test_repeat_without_name(self):
        self.main(["--change", "반복", "--repeat", "2"])
        self.assertEqual([r["name"] for r in self.runs()], ["r1", "r2"])

    def test_invalid_data_exits_before_calls(self):
        fk.write_jsonl(self.data, ROWS + [row("C1", "스팸", "쉬움")])
        with self.assertRaises(SystemExit) as cm:
            self.main(["--change", "x"])
        self.assertIn("C1", str(cm.exception))
        self.assertEqual(self.fn.calls, [])
        self.assertFalse(self.results.exists())

    def test_missing_data_file(self):
        with self.assertRaises(SystemExit):
            self.main(["--change", "x", "--data", str(self.dir / "없음.jsonl")])
        self.assertEqual(self.fn.calls, [])

    def test_unknown_model_exits_before_calls(self):
        with self.assertRaises(SystemExit) as cm:
            self.main(["--change", "x"], model="no-such-model")
        self.assertIn("no-such-model", str(cm.exception))
        self.assertEqual(self.fn.calls, [])
        self.assertFalse(self.results.exists())

    def test_header_mismatch_refused(self):
        self.results.mkdir()
        csv_path = self.results / "cls_runs.csv"
        csv_path.write_text("a,b\n1,2\n", encoding="utf-8")
        with self.assertRaises(SystemExit) as cm:
            self.main(["--change", "x"])
        self.assertIn("헤더", str(cm.exception))
        self.assertEqual(self.fn.calls, [])
        self.assertEqual(csv_path.read_text(encoding="utf-8"), "a,b\n1,2\n")
        self.assertEqual(sorted(p.name for p in self.results.iterdir()), ["cls_runs.csv"])

    def test_append_keeps_bom_and_header(self):
        self.main(["--change", "첫번째", "--ids", "C3,C1,C2", "--limit", "2"])
        self.main(["--change", "두번째"])
        raw = (self.results / "cls_runs.csv").read_bytes()
        self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
        self.assertEqual(raw.count(b"\xef\xbb\xbf"), 1)
        runs = self.runs()
        self.assertEqual([r["n"] for r in runs], ["2", "6"])  # --ids 를 먼저 적용(C1, C2, C3) 후 앞 2개
        self.assertEqual(runs[1]["run_id"], runs[0]["run_id"] + "-2")

    def test_change_required_and_repeat_positive(self):
        for extra in ([], ["--change", "  "], ["--change", "x", "--repeat", "0"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                self.main(extra)
        self.assertEqual(self.fn.calls, [])

    def test_history(self):
        code, out = fk.run_main(eval_cls, ["--history", "--results-dir", str(self.results)])
        self.assertEqual(code, 0)
        self.assertIn("실행 기록이 없습니다", out)
        self.main(["--change", "기록 확인용", "--name", "이름1"])
        code, out = fk.run_main(eval_cls, ["--history", "--results-dir", str(self.results)])
        self.assertEqual(code, 0)
        self.assertIn("기록 확인용", out)
        self.assertIn("이름1", out)
        self.assertIn("accuracy", out)
        self.assertIn("최근 1개 실행", out)

    def test_history_header_mismatch(self):
        self.results.mkdir()
        (self.results / "cls_runs.csv").write_text("a,b\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            fk.run_main(eval_cls, ["--history", "--results-dir", str(self.results)])


if __name__ == "__main__":
    unittest.main()
