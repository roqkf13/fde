"""evals/game/eval_ext.py 테스트 (API 호출 없음, 가짜 태스크 함수 주입).

실행: .venv/bin/python -m unittest discover -s evals/game -p "test_*.py" -v
"""

import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_ext  # noqa: E402
import game_common as gc  # noqa: E402
import game_fakes as fk  # noqa: E402


def row(rid, report, difficulty, game_id, nicks, desc_only, present, keywords, category="욕설·비하"):
    return {"id": rid, "report": report, "upstream": {"category": category},
            "gold": {"game_id": game_id, "target_nicknames": nicks, "target_description_only": desc_only,
                     "content_present": present, "content_keywords": keywords},
            "difficulty": difficulty, "tags": [], "rationale": ""}


def out(game_id, targets, summary, claims=()):
    return {"game_id": game_id, "targets": [{"nickname": n, "description": d} for n, d in targets],
            "content": {"summary": summary, "claims": list(claims)}}


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (6문항)
#
#  id  난이도  정답 game_id / 대상 / 묘사만 / 내용 [키워드]          예측
#  E1  easy    G-100001 / {악당} / F / T [[욕,욕설],[채팅]]          "g100001"(정규화 일치) / {악당} / "악당이 욕설을 함" + ["채팅으로 욕"]
#  E2  easy    null / {Big Boss} / F / T [[트롤],[미드]]             null / {bigboss, 유령} (유령은 신고문에 없음 = 환각) / "Big Boss가 트롤"
#  E3  medium  G-100002 / {} / T / T [[잠수]]                        G-100002 / [닉네임 null, 묘사 "정글"] / "정글 잠수"
#  E4  medium  null / {} / F / F []                                  G-123456(게임 ID 환각) / [] / summary null
#  E5  hard    G-100001 / {깨끗} / F / T [[핵],[에임]]               (예외 -> 오류)
#  E6  hard    G-100002 / {} / T / T [[죽]]                          "G 100002"(일치) / [닉네임 "탑"] / summary "" + ["계속 죽음"]
#
# game_id: 일치 E1,E3,E6 / 정답 null 이고 예측 null E2(맞음) / 다른 값 E4 / 오류 E5
#   acc = 4/6, TP 3, FP 1(E4), FN = 정답 값 4개 - 3 = 1(E5) -> P 0.75 R 0.75 F1 0.75
#   환각률 = 정답 null 인 E2, E4 중 예측 값 있음 E4 -> 1/2
# 대상 집합: E1 일치, E2 부분 일치, E3/E4 둘 다 빈 집합(맞음), E5 오류, E6 다른 값({탑} vs {})
#   exact acc = 3/6, TP = 1(E1)+1(E2) = 2, FP = 1(E2 유령)+1(E6 탑) = 2, FN = 1(E5 깨끗) -> P 0.5, R 2/3, F1 4/7
#   환각률 = 예측 닉네임 4개(악당, bigboss, 유령, 탑) 중 신고문에 없는 유령 1개 -> 0.25
# 묘사만 재현율: 정답 묘사만 E3, E6 중 예측에 닉네임 null + 묘사 대상이 있는 E3 -> 0.5
# 내용 유무: E1~E4 맞음, E5 오류, E6 예측 summary "" -> 없음(정답 있음) -> 4/6
# 키워드 재현율(정답 내용 있음 E1,E2,E3,E5,E6): 1, 0.5(미드 없음), 1, 0(오류), 1(claims 의 "죽음") -> 3.5/5 = 0.7
# 문항 완전 일치: E1, E3 -> 2/6. 난이도별 easy 1/2, medium 1/2, hard 0/2
# ---------------------------------------------------------------------------
ROWS = [
    row("E1", "G-100001 게임에서 악당 이 욕했어요", "easy", "G-100001", ["악당"], False, True,
        [["욕", "욕설"], ["채팅"]]),
    row("E2", "어제 판에서 미드 Big Boss 가 트롤함", "easy", None, ["Big Boss"], False, True,
        [["트롤"], ["미드"]], category="고의 트롤"),
    row("E3", "게임번호 G-100002 에서 정글이 잠수함", "medium", "G-100002", [], True, True, [["잠수"]],
        category="탈주·잠수"),
    row("E4", "그냥 신고합니다", "medium", None, [], False, False, [], category="판단 불가"),
    row("E5", "G-100001 판 깨끗 이 핵 씀", "hard", "G-100001", ["깨끗"], False, True, [["핵"], ["에임"]],
        category="불법 프로그램"),
    row("E6", "탑이 계속 죽음 (G 100002)", "hard", "G-100002", [], True, True, [["죽"]], category="고의 트롤"),
]
RESPONSES = {
    ROWS[0]["report"]: fk.ok(out("g100001", [("악당", None)], "악당이 욕설을 함", ["채팅으로 욕"])),
    ROWS[1]["report"]: fk.ok(out(None, [("bigboss", None), ("유령", "같이 트롤")], "Big Boss가 트롤")),
    ROWS[2]["report"]: fk.ok(out("G-100002", [(None, "정글")], "정글 잠수")),
    ROWS[3]["report"]: fk.ok(out("G-123456", [], None)),
    ROWS[4]["report"]: TimeoutError("시간 초과"),
    ROWS[5]["report"]: fk.ok(out("G 100002", [("탑", "탑")], "", ["계속 죽음"])),
}


def results_of(rows=ROWS, responses=RESPONSES):
    fn = fk.Recorder(responses)
    return [eval_ext.build_result(r, gc.call_task(lambda r=r: eval_ext.call(fn, r, "v1"))) for r in rows]


class MetricsTest(unittest.TestCase):
    def setUp(self):
        self.results = results_of()
        self.m = eval_ext.compute_metrics(self.results)

    def test_game_id(self):
        m = self.m
        self.assertEqual((m["n"], m["n_errors"]), (6, 1))
        self.assertAlmostEqual(m["game_id_acc"], 4 / 6)
        self.assertEqual(m["game_id_counts"], {"tp": 3, "fp": 1, "fn": 1})
        self.assertEqual((m["game_id_precision"], m["game_id_recall"], m["game_id_f1"]), (0.75, 0.75, 0.75))
        self.assertEqual(m["game_id_hallucination_rate"], 0.5)

    def test_targets(self):
        m = self.m
        self.assertEqual(m["target_set_exact_acc"], 0.5)
        self.assertEqual(m["target_counts"], {"tp": 2, "fp": 2, "fn": 1})
        self.assertEqual(m["target_precision"], 0.5)
        self.assertAlmostEqual(m["target_recall"], 2 / 3)
        self.assertAlmostEqual(m["target_f1"], 4 / 7)
        self.assertEqual(m["target_hallucination_rate"], 0.25)
        self.assertEqual(self.results[1]["hallucinated"], ["유령"])
        self.assertEqual(m["desc_only_recall"], 0.5)

    def test_content_and_item(self):
        m = self.m
        self.assertAlmostEqual(m["content_presence_acc"], 4 / 6)
        self.assertAlmostEqual(m["content_kw_recall"], 0.7)
        self.assertEqual([r["kw_recall"] for r in self.results], [1.0, 0.5, 1.0, None, 0.0, 1.0])
        self.assertAlmostEqual(m["item_exact_acc"], 2 / 6)
        self.assertEqual([r["correct"]["item"] for r in self.results], [True, False, True, False, False, False])
        self.assertEqual(m["acc_by_difficulty"], {"easy": 0.5, "medium": 0.5, "hard": 0.0})

    def test_blank_rates_when_no_denominator(self):
        m = eval_ext.compute_metrics(results_of([ROWS[0]]))  # 정답 null 없음, 묘사만 없음
        self.assertIsNone(m["game_id_hallucination_rate"])
        self.assertIsNone(m["desc_only_recall"])
        m2 = eval_ext.compute_metrics(results_of([ROWS[3]]))  # 내용 있음 없음, 예측 닉네임 없음
        self.assertIsNone(m2["content_kw_recall"])
        self.assertIsNone(m2["target_hallucination_rate"])

    def test_null_game_ids_both_null_is_correct(self):
        r = self.results[1]
        self.assertTrue(r["correct"]["game_id"])
        self.assertEqual(r["states"]["game_id"], "없음")

    def test_schema_violation_is_error(self):
        bad = {ROWS[0]["report"]: fk.ok({"game_id": None, "targets": "악당", "content": {}})}
        (r,) = results_of([ROWS[0]], bad)
        self.assertIn("출력 형식 오류", r["error"])
        self.assertFalse(r["correct"]["item"])
        self.assertEqual(r["kw_hit_groups"], [False, False])

    def test_confusion_long_format(self):
        rows = eval_ext.confusion_rows(self.results)
        self.assertEqual(rows[0], ["field", "정답", "일치", "부분 일치", "다른 값", "있음", "없음", "오류", "합계"])
        self.assertEqual(rows[1:], [
            ["game_id", "값 있음", 3, "", 0, "", 0, 1, 4],
            ["game_id", "없음", 0, "", 1, "", 1, 0, 2],
            ["targets", "닉네임 있음", 1, 1, 0, "", 0, 1, 3],
            ["targets", "없음", 0, 0, 1, "", 2, 0, 3],
            ["desc_only", "묘사 대상 있음", "", "", "", 1, 1, 0, 2],
            ["desc_only", "없음", "", "", "", 0, 3, 1, 4],
            ["content", "있음", "", "", "", 3, 1, 1, 5],
            ["content", "없음", "", "", "", 0, 1, 0, 1],
        ])


class ValidationTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(eval_ext.validate_rows(ROWS), [])

    def test_problems(self):
        r1 = row("X1", "신고", "easy", None, ["a"], False, True, [])  # 내용 있음인데 키워드 없음
        r2 = row("X2", "신고", "easy", 123, [""], "no", False, [[]])
        r3 = row("X3", "신고", "easy", None, [], False, False, [], category="몰라")
        errs = eval_ext.validate_rows([r1, r2, r3])
        self.assertTrue(any(e.startswith("X1:") and "content_keywords" in e for e in errs))
        x2 = [e for e in errs if e.startswith("X2:")]
        self.assertEqual(len(x2), 4)  # game_id, target_nicknames, target_description_only, content_keywords
        self.assertTrue(any(e.startswith("X3:") and "upstream.category" in e for e in errs))


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / "ext.jsonl"
        self.results = self.dir / "results"
        fk.write_jsonl(self.data, ROWS)
        self.fn = fk.Recorder(RESPONSES)

    def main(self, extra, **kw):
        argv = ["--data", str(self.data), "--results-dir", str(self.results), "--workers", "2"] + extra
        return fk.run_main(eval_ext, argv, task_fn=self.fn, fingerprint_fn=fk.fake_fingerprint, model=fk.MODEL,
                           versions=fk.VERSIONS, now=fk.FIXED_NOW, **kw)

    def test_full_flow(self):
        code, out_text = self.main(["--change", "추출 테스트"])
        self.assertEqual(code, 0)
        (run,) = fk.read_csv(self.results / "ext_runs.csv")
        self.assertEqual(list(run), eval_ext.COLUMNS)
        self.assertEqual((run["task"], run["version"], run["n"], run["n_errors"]), ("ext", "v1", "6", "1"))
        expect = {
            "game_id_acc": "0.6667", "game_id_precision": "0.75", "game_id_recall": "0.75", "game_id_f1": "0.75",
            "game_id_hallucination_rate": "0.5", "target_set_exact_acc": "0.5", "target_precision": "0.5",
            "target_recall": "0.6667", "target_f1": "0.5714", "target_hallucination_rate": "0.25",
            "desc_only_recall": "0.5", "content_presence_acc": "0.6667", "content_kw_recall": "0.7",
            "item_exact_acc": "0.3333", "acc_easy": "0.5", "acc_medium": "0.5", "acc_hard": "0.0",
        }
        self.assertEqual({k: run[k] for k in expect}, expect)
        self.assertIn(((ROWS[2]["report"], "탈주·잠수"), {"version": "v1"}), self.fn.calls)  # 병렬이라 순서 무관

        conf = fk.read_rows(self.results / run["confusion_file"])
        self.assertEqual(conf[1], ["game_id", "값 있음", "3", "", "0", "", "0", "1", "4"])
        preds = {p["id"]: p for p in fk.read_jsonl(self.results / run["predictions_file"])}
        self.assertEqual(preds["E1"]["pred"]["game_id"], "G-100001")
        self.assertEqual(preds["E1"]["pred"]["game_id_raw"], "g100001")
        self.assertEqual(preds["E2"]["hallucinated_nicknames"], ["유령"])
        self.assertEqual(preds["E2"]["pred_nick_set"], ["bigboss", "유령"])
        self.assertEqual(preds["E2"]["input"], {"report": ROWS[1]["report"], "category": "고의 트롤"})
        self.assertIsNone(preds["E5"]["pred"])
        self.assertIn("TimeoutError", preds["E5"]["error"])
        self.assertEqual(preds["E6"]["states"]["targets"], "다른 값")
        self.assertIn("E2: 틀린 항목 target_set", out_text)

    def test_invalid_data_exits_before_calls(self):
        fk.write_jsonl(self.data, ROWS + [row("E9", "신고", "easy", None, [], "아니오", False, [])])
        with self.assertRaises(SystemExit) as cm:
            self.main(["--change", "x"])
        self.assertIn("E9", str(cm.exception))
        self.assertEqual(self.fn.calls, [])
        self.assertFalse(self.results.exists())


if __name__ == "__main__":
    unittest.main()
