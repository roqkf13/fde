"""evals/game/eval_inv.py 테스트 (API 호출 없음, 가짜 태스크 함수와 작은 DB 주입).

실행: .venv/bin/python -m unittest discover -s evals/game -p "test_*.py" -v
"""

import copy
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_inv  # noqa: E402
import game_common as gc  # noqa: E402
import game_fakes as fk  # noqa: E402

REPORT, LOOKUP, UNKNOWN = "신고문", "조회", "특정 불가"


def row(rid, difficulty, game_id, source, sources, account="1"):
    return {"id": rid, "report": f"신고 {rid}", "reporter_account": account,
            "upstream": {"category": "욕설·비하", "extraction": {"game_id": None, "targets": [], "content": {}}},
            "gold": {"game_id": game_id, "game_id_source": source, "target_nicknames": list(sources),
                     "target_sources": dict(sources)},
            "difficulty": difficulty, "tags": [], "rationale": ""}


def res(game_id, source, targets, calls, rounds):
    output = {"game_id": game_id, "game_id_source": source,
              "targets": [{"nickname": n, "source": s} for n, s in targets], "unresolved": [], "note": "요약"}
    return fk.ok(output, meta={"tool_calls": [{"name": f"tool{i}"} for i in range(calls)], "rounds": rounds})


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (5문항)
#
#  id  난이도  정답 game / source / 대상(source)                    예측                                         도구/라운드
#  I1  easy    G-100001 / 신고문 / 악당(신고문)                     전부 일치                                      1 / 2
#  I2  easy    G-100001 / 조회 / Big Boss(조회), 보통이(신고문)      게임·source 일치, bigboss(조회), 보통이(조회)    3 / 3
#  I3  medium  null / 특정 불가 / 없음                              null / 특정 불가 / 없음                         1 / 2
#  I4  medium  G-100002 / 조회 / 기각맨(조회)                       G-100001 / 조회 / 깨끗(신고문)                  2 / 2
#  I5  hard    G-100002 / 신고문 / 깨끗(신고문)                     TaskResult.error (meta 는 있음)                 4 / 5
#
# game_id_acc = I1,I2,I3 -> 3/5 = 0.6, game_source_acc = I1~I4 -> 0.8, target_set_exact_acc = I1,I2,I3 -> 0.6
# target_source_acc: 예측된 정답 대상 쌍 = I1 악당(맞음), I2 bigboss(맞음), I2 보통이(틀림) -> 2/3
# item_exact_acc = I1, I3 -> 0.4, avg_tool_calls = (1+3+1+2+4)/5 = 2.2, avg_rounds = (2+3+2+2+5)/5 = 2.8
# 난이도별: easy 1/2, medium 1/2, hard 0/1
# ---------------------------------------------------------------------------
ROWS = [
    row("I1", "easy", "G-100001", REPORT, {"악당": REPORT}),
    row("I2", "easy", "G-100001", LOOKUP, {"Big Boss": LOOKUP, "보통이": REPORT}),
    row("I3", "medium", None, UNKNOWN, {}),
    row("I4", "medium", "G-100002", LOOKUP, {"기각맨": LOOKUP}),
    row("I5", "hard", "G-100002", REPORT, {"깨끗": REPORT}),
]
RESPONSES = {
    "신고 I1": res("G-100001", REPORT, [("악당", REPORT)], 1, 2),
    "신고 I2": res("G-100001", LOOKUP, [("bigboss", LOOKUP), ("보통이", LOOKUP)], 3, 3),
    "신고 I3": res(None, UNKNOWN, [], 1, 2),
    "신고 I4": res("G-100001", LOOKUP, [("깨끗", REPORT)], 2, 2),
    "신고 I5": fk.failed("도구 호출 한도 초과", meta={"tool_calls": [{"name": "x"}] * 4, "rounds": 5}),
}


def results_of(rows=ROWS, responses=RESPONSES):
    fn = fk.Recorder(responses)
    return [eval_inv.build_result(r, gc.call_task(lambda r=r: eval_inv.call(fn, r, "v1"))) for r in rows]


class MetricsTest(unittest.TestCase):
    def test_hand_computed(self):
        m = eval_inv.compute_metrics(results_of())
        self.assertEqual((m["n"], m["n_errors"]), (5, 1))
        self.assertEqual((m["game_id_acc"], m["game_source_acc"], m["target_set_exact_acc"]), (0.6, 0.8, 0.6))
        self.assertAlmostEqual(m["target_source_acc"], 2 / 3)
        self.assertEqual(m["item_exact_acc"], 0.4)
        self.assertAlmostEqual(m["avg_tool_calls"], 2.2)
        self.assertAlmostEqual(m["avg_rounds"], 2.8)
        self.assertEqual(m["acc_by_difficulty"], {"easy": 0.5, "medium": 0.5, "hard": 0.0})

    def test_flags(self):
        rs = results_of()
        self.assertEqual(rs[1]["source_pairs"], {"bigboss": True, "보통이": False})
        self.assertTrue(rs[1]["correct"]["target_set"])
        self.assertFalse(rs[1]["correct"]["target_sources"])
        self.assertEqual(rs[3]["source_pairs"], {})  # 정답 대상(기각맨)을 예측하지 못함
        self.assertEqual(rs[4]["source_state"], "오류")
        self.assertEqual(len(rs[4]["tool_calls"]), 4)  # 오류여도 meta 의 도구 호출은 센다

    def test_no_pairs_is_none(self):
        m = eval_inv.compute_metrics(results_of([ROWS[2]]))
        self.assertIsNone(m["target_source_acc"])

    def test_invalid_output_is_error(self):
        bad = {"신고 I1": fk.ok({"game_id": "G-100001", "game_id_source": "추측", "targets": []})}
        (r,) = results_of([ROWS[0]], bad)
        self.assertIn("출력 형식 오류", r["error"])
        self.assertEqual(r["source_state"], "오류")
        empty_id = {"신고 I3": fk.ok({"game_id": "", "game_id_source": UNKNOWN, "targets": [], "unresolved": [],
                                     "note": ""})}
        (r2,) = results_of([ROWS[2]], empty_id)  # 빈 문자열 game_id 는 null 로 본다
        self.assertIsNone(r2["error"])
        self.assertTrue(r2["correct"]["item"])

    def test_confusion(self):
        rows = eval_inv.confusion_rows(results_of())
        self.assertEqual(rows, [
            ["정답\\예측", REPORT, LOOKUP, UNKNOWN, "오류", "합계"],
            [REPORT, 1, 0, 0, 1, 2],
            [LOOKUP, 0, 2, 0, 0, 2],
            [UNKNOWN, 0, 0, 1, 0, 1],
        ])


class ValidationTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(eval_inv.validate_rows(ROWS, fk.DB), [])

    def test_db_and_consistency_problems(self):
        rows = [
            row("V1", "easy", "G-100099", REPORT, {"악당": REPORT}),  # DB 에 없는 게임
            row("V2", "easy", "G-100002", REPORT, {"악당": REPORT}),  # 참가자가 아님
            row("V3", "easy", None, REPORT, {}),  # 특정 불가가 아닌데 game_id null
            row("V4", "easy", "G-100001", REPORT, {"악당": "추측"}, account="9"),  # source 값, 없는 계정
        ]
        rows.append(copy.deepcopy(ROWS[0]))
        rows[-1]["id"] = "V5"
        rows[-1]["gold"]["target_nicknames"] = ["악당", "깨끗"]  # target_sources 와 닉네임이 다름
        errs = eval_inv.validate_rows(rows, fk.DB)
        joined = "\n".join(errs)
        self.assertIn("V1: gold.game_id 'G-100099'가 DB 매치에 없습니다", joined)
        self.assertIn("V2: gold의 대상 '악당'이(가) G-100002 참가자가 아닙니다", joined)
        self.assertIn("V3: gold.game_id는", joined)
        self.assertIn("V4: reporter_account '9'", joined)
        self.assertIn("V4: gold.target_sources 값", joined)
        self.assertIn("V5: gold.target_sources의 닉네임", joined)


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / "inv.jsonl"
        self.results = self.dir / "results"
        fk.write_jsonl(self.data, ROWS)
        self.fn = fk.Recorder(RESPONSES)

    def main(self, extra, db=fk.DB):
        argv = ["--data", str(self.data), "--results-dir", str(self.results)] + extra
        return fk.run_main(eval_inv, argv, task_fn=self.fn, fingerprint_fn=fk.fake_fingerprint, model=fk.MODEL,
                           versions=fk.VERSIONS, now=fk.FIXED_NOW, db=db)

    def test_full_flow(self):
        code, out = self.main(["--change", "조회 테스트"])
        self.assertEqual(code, 0)
        (run,) = fk.read_csv(self.results / "inv_runs.csv")
        self.assertEqual(list(run), eval_inv.COLUMNS)
        expect = {"task": "inv", "n": "5", "n_errors": "1", "game_id_acc": "0.6", "game_source_acc": "0.8",
                  "target_set_exact_acc": "0.6", "target_source_acc": "0.6667", "item_exact_acc": "0.4",
                  "avg_tool_calls": "2.2", "avg_rounds": "2.8", "acc_easy": "0.5", "acc_medium": "0.5",
                  "acc_hard": "0.0"}
        self.assertEqual({k: run[k] for k in expect}, expect)
        args, kwargs = next(c for c in self.fn.calls if c[0][0] == "신고 I1")  # 병렬이라 순서 무관
        self.assertEqual(args, ("신고 I1", "욕설·비하", ROWS[0]["upstream"]["extraction"], "1"))
        self.assertEqual(kwargs, {"version": "v1"})
        conf = fk.read_rows(self.results / run["confusion_file"])
        self.assertEqual(conf[1], [REPORT, "1", "0", "0", "1", "2"])
        preds = {p["id"]: p for p in fk.read_jsonl(self.results / run["predictions_file"])}
        self.assertEqual(len(preds["I2"]["tool_calls"]), 3)
        self.assertEqual(preds["I2"]["rounds"], 3)
        self.assertEqual(preds["I2"]["target_source_match"], {"bigboss": True, "보통이": False})
        self.assertEqual(preds["I5"]["error"], "도구 호출 한도 초과")
        self.assertEqual(preds["I5"]["raw_excerpt"], "원문 응답")
        self.assertEqual(preds["I1"]["input"]["reporter_account"], "1")
        self.assertIn("I4: 틀린 항목 game_id, target_set, target_sources (도구 2회)", out)

    def test_db_validation_exits_before_calls(self):
        db = copy.deepcopy(fk.DB)
        del db["matches"]["G-100002"]
        with self.assertRaises(SystemExit) as cm:
            self.main(["--change", "x"], db=db)
        self.assertIn("G-100002", str(cm.exception))
        self.assertEqual(self.fn.calls, [])
        self.assertFalse(self.results.exists())


if __name__ == "__main__":
    unittest.main()
