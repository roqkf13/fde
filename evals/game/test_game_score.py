"""evals/game/eval_score.py 테스트 (API 호출 없음, 가짜 태스크 함수와 작은 DB 주입).

실행: .venv/bin/python -m unittest discover -s evals/game -p "test_*.py" -v
"""

import copy
import json
import math
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_score  # noqa: E402
import game_common as gc  # noqa: E402
import game_fakes as fk  # noqa: E402

OK_, PART, NOREC, CONTRA = eval_score.VERDICTS  # 확인됨, 일부 확인, 확인 불가, 기록과 다름

# 조회 결과 (E1 게임 특정 / E2 대상 특정 / H 누적 이력)
R_FULL = {"game_id": "G-100001", "game_id_source": "신고문", "targets": [{"nickname": "악당", "source": "신고문"}],
          "unresolved": [], "note": ""}  # E1 2, E2 2, H 2 (54일 전 제재)
R_LOOKUP = {"game_id": "G-100001", "game_id_source": "조회", "targets": [{"nickname": "보통이", "source": "조회"}],
            "unresolved": [], "note": ""}  # E1 1, E2 1, H 1 (54일 전 경고 신고)
R_NONE = {"game_id": None, "game_id_source": "특정 불가", "targets": [], "unresolved": ["미드"], "note": ""}  # 0, 0, 0
R_CLEAN = {"game_id": "G-100002", "game_id_source": "신고문", "targets": [{"nickname": "깨끗", "source": "신고문"}],
           "unresolved": [], "note": ""}  # 2, 2, 0


def row(rid, difficulty, confidence, category, resolution, spec, corr, sev):
    return {"id": rid, "report": f"신고 {rid}", "reporter_account": "1",
            "upstream": {"category": category, "extraction": {"game_id": resolution["game_id"]},
                         "resolution": resolution},
            "gold": {"specificity": spec, "corroboration": corr, "severity": sev},
            "difficulty": difficulty, "confidence": confidence, "tags": [], "rationale": ""}


def judged(spec, corr, sev):
    return fk.ok({"specificity": {"basis": "근거", "score": spec}, "corroboration": {"basis": "근거", "verdict": corr},
                  "severity": {"basis": "근거", "score": sev}, "supplement_requests": ["게임 번호"],
                  "review_note": "요약"})


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (6문항). 증거 = E1+E2+E3+E4점수, 우선순위 = S+E4점수+H
#
#  id  난이도 신뢰  조회      H  정답(구체성,대조,심각도) -> 증거/우선순위/보완   예측                -> 증거/우선순위/보완
#  S1  easy   high  R_FULL    2  2 확인됨 2    -> 8 충분 / 6 P1 / F           2 확인됨 3          -> 8 충분 / 7 P1 / F
#  S2  easy   high  R_LOOKUP  1  1 일부 확인 2 -> 4 보통 / 4 P2 / F           1 일부 확인 2(전부) -> 4 보통 / 4 P2 / F
#  S3  medium med   R_CLEAN   0  2 기록과 다름 1 -> 6 보통 / 1 P4 / F         2 확인됨 1          -> 8 충분 / 3 P3 / F
#  S4  medium low   R_NONE    0  0 확인 불가 0 -> 0 부족 / 0 P4 / T(판단 불가) 1 확인 불가 0       -> 1 부족 / 0 P4 / T
#  S5  hard   high  R_FULL    2  1 일부 확인 3 -> 6 보통 / 6 P1 / F           severity 5 (범위 밖) -> 오류
#  S6  hard   low   R_LOOKUP  1  2 확인됨 2    -> 6 보통 / 5 P2 / F           0 확인 불가 2       -> 2 부족 / 3 P3 / T
#
# 구체성 acc S1,S2,S3 = 3/6, mae (0+0+0+1+2)/5 = 0.6 / 심각도 acc S2,S3,S4,S6 = 4/6, mae 1/5 = 0.2
# 기록 대조 acc S1,S2,S4 = 3/6. 판정별: 확인됨 TP1 예측2 정답2 -> F1 0.5 / 일부 확인 TP1 예측1 정답2 -> F1 2/3
#   확인 불가 TP1 예측2 정답1 -> F1 2/3 / 기록과 다름 0 -> macro (0.5 + 2/3 + 2/3 + 0)/4 = 11/24
# 증거 total mae (0+0+2+1+4)/5 = 1.4, level acc S1,S2,S4 = 0.5
# 우선순위 score mae (1+0+2+0+2)/5 = 1.0, level acc S1,S2,S4 = 0.5
# 스피어만(오류 아닌 5문항): 정답 [6,4,1,0,5] 순위 [5,3,2,1,4], 예측 [7,4,3,0,3] 순위 [5,4,2.5,1,2.5](동점 평균)
#   평균 3, dx [2,0,-1,-2,1], dy [2,1,-0.5,-2,-0.5] -> cov 8, vx 10, vy 9.5 -> 8/sqrt(95) = 0.8208
# 상위 대기열(P1/P2): 정답 S1,S2,S5,S6 중 예측도 상위 S1,S2 -> recall 0.5 / 예측 상위 S1,S2 모두 정답 상위 -> precision 1.0
# 보완 필요 acc S1~S4 = 4/6, item_exact S2 = 1/6, acc_excl_low(S1,S2,S3,S5) = 1/4
# 난이도별: easy 1/2, medium 0/2, hard 0/2
# ---------------------------------------------------------------------------
ROWS = [
    row("S1", "easy", "high", "욕설·비하", R_FULL, 2, OK_, 2),
    row("S2", "easy", "high", "고의 트롤", R_LOOKUP, 1, PART, 2),
    row("S3", "medium", "medium", "탈주·잠수", R_CLEAN, 2, CONTRA, 1),
    row("S4", "medium", "low", "판단 불가", R_NONE, 0, NOREC, 0),
    row("S5", "hard", "high", "불법 프로그램", R_FULL, 1, PART, 3),
    row("S6", "hard", "low", "대리 게임", R_LOOKUP, 2, OK_, 2),
]
RESPONSES = {
    "신고 S1": judged(2, OK_, 3),
    "신고 S2": judged(1, PART, 2),
    "신고 S3": judged(2, OK_, 1),
    "신고 S4": judged(1, NOREC, 0),
    "신고 S5": judged(1, PART, 5),
    "신고 S6": judged(0, NOREC, 2),
}


def key(case, **kw):
    return case["report"]


def results_of(rows=ROWS, responses=RESPONSES, db=fk.DB):
    fn = fk.Recorder(responses, key=key)
    return [eval_score.build_result(r, gc.call_task(lambda r=r: eval_score.call(fn, r, "v1")), db) for r in rows]


class HistoryTest(unittest.TestCase):
    def test_history_scores(self):
        def h(nicks):
            return eval_score.history_of(fk.DB, {"targets": [{"nickname": n, "source": "조회"} for n in nicks]})

        self.assertEqual(h(["악당"]), 2)  # 180일 안 제재
        self.assertEqual(h(["보통이"]), 1)  # 90일 안 기각 아닌 신고
        self.assertEqual(h(["깨끗"]), 0)
        self.assertEqual(h(["기각맨"]), 0)  # 기각만 3건
        self.assertEqual(h(["big boss"]), 2)  # 30일 안 검토중 3건, 닉네임 공백/대소문자 무시
        self.assertEqual(h(["깨끗", "보통이"]), 1)  # 대상별 최댓값
        self.assertEqual(h([]), 0)

    def test_derived_values(self):
        rs = results_of()
        self.assertEqual([r["h"] for r in rs], [2, 1, 0, 0, 2, 1])
        self.assertEqual([r["gold_derived"]["evidence_total"] for r in rs], [8, 4, 6, 0, 6, 6])
        self.assertEqual([r["gold_derived"]["priority_score"] for r in rs], [6, 4, 1, 0, 6, 5])
        self.assertEqual([r["gold_derived"]["needs_supplement"] for r in rs], [False, False, False, True, False, False])
        ok = [r for r in rs if r["error"] is None]
        self.assertEqual([r["pred_derived"]["evidence_total"] for r in ok], [8, 4, 8, 1, 2])
        self.assertEqual([r["pred_derived"]["priority_score"] for r in ok], [7, 4, 3, 0, 3])
        self.assertEqual([r["pred_derived"]["priority_level"] for r in ok], ["P1 긴급", "P2 높음", "P3 보통",
                                                                          "P4 낮음", "P3 보통"])

    def test_meta_derived_is_not_trusted(self):
        res = judged(2, OK_, 2)
        res.meta = {"derived": {"priority_score": 0, "priority_level": "P4 낮음"}}  # 틀린 meta
        (r,) = results_of([ROWS[0]], {"신고 S1": res})
        self.assertEqual(r["pred_derived"]["priority_score"], 6)


class MetricsTest(unittest.TestCase):
    def setUp(self):
        self.m = eval_score.compute_metrics(results_of())

    def test_judged(self):
        m = self.m
        self.assertEqual((m["n"], m["n_errors"]), (6, 1))
        self.assertEqual(m["specificity_acc"], 0.5)
        self.assertAlmostEqual(m["specificity_mae"], 0.6)
        self.assertAlmostEqual(m["severity_acc"], 4 / 6)
        self.assertAlmostEqual(m["severity_mae"], 0.2)
        self.assertEqual(m["corroboration_acc"], 0.5)
        pv = m["per_verdict"]
        self.assertEqual((pv[OK_]["precision"], pv[OK_]["recall"], pv[OK_]["f1"]), (0.5, 0.5, 0.5))
        self.assertEqual((pv[PART]["precision"], pv[PART]["recall"]), (1.0, 0.5))
        self.assertEqual((pv[NOREC]["precision"], pv[NOREC]["recall"]), (0.5, 1.0))
        self.assertEqual(pv[CONTRA]["f1"], 0.0)
        self.assertAlmostEqual(m["corroboration_macro_f1"], 11 / 24)

    def test_derived(self):
        m = self.m
        self.assertAlmostEqual(m["evidence_total_mae"], 1.4)
        self.assertEqual(m["evidence_level_acc"], 0.5)
        self.assertAlmostEqual(m["priority_score_mae"], 1.0)
        self.assertEqual(m["priority_level_acc"], 0.5)
        self.assertAlmostEqual(m["priority_spearman"], 8 / math.sqrt(95))
        self.assertEqual((m["top_queue_recall"], m["top_queue_precision"]), (0.5, 1.0))
        self.assertAlmostEqual(m["needs_supplement_acc"], 4 / 6)

    def test_item_level(self):
        m = self.m
        self.assertAlmostEqual(m["item_exact_acc"], 1 / 6)
        self.assertEqual(m["acc_excl_low"], 0.25)
        self.assertEqual(m["acc_by_difficulty"], {"easy": 0.5, "medium": 0.0, "hard": 0.0})

    def test_out_of_range_output_is_error(self):
        r = results_of()[4]
        self.assertIn("severity.score", r["error"])
        self.assertIsNone(r["pred_derived"])
        self.assertEqual(r["states"]["specificity"], "오류")

    def test_spearman_blank_under_three_and_top_queue_blank(self):
        m = eval_score.compute_metrics(results_of(ROWS[2:4]))  # 오류 아닌 2문항, 정답·예측 모두 상위 대기열 없음
        self.assertIsNone(m["priority_spearman"])
        self.assertIsNone(m["top_queue_recall"])
        self.assertIsNone(m["top_queue_precision"])
        self.assertIsNone(eval_score.compute_metrics(results_of([ROWS[3]]))["acc_excl_low"])  # low 문항뿐

    def test_all_errors(self):
        rs = results_of(ROWS[:3], {f"신고 S{i}": RuntimeError("x") for i in (1, 2, 3)})
        m = eval_score.compute_metrics(rs)
        self.assertEqual((m["n_errors"], m["specificity_acc"]), (3, 0.0))
        self.assertIsNone(m["specificity_mae"])
        self.assertIsNone(m["priority_spearman"])
        self.assertEqual(m["top_queue_recall"], 0.0)  # 정답 상위 S1, S2 를 하나도 못 맞힘

    def test_confusions(self):
        rs = results_of()
        self.assertEqual(eval_score.confusion_rows(rs), [
            ["정답\\예측", OK_, PART, NOREC, CONTRA, "오류", "합계"],
            [OK_, 1, 0, 1, 0, 0, 2],
            [PART, 0, 1, 0, 0, 1, 2],
            [NOREC, 0, 0, 1, 0, 0, 1],
            [CONTRA, 1, 0, 0, 0, 0, 1],
        ])
        self.assertEqual(eval_score.judged_confusion_rows(rs), [
            ["항목", "정답", "0", "1", "2", "3", "오류", "합계"],
            ["specificity", 0, 0, 1, 0, "", 0, 1],
            ["specificity", 1, 0, 1, 0, "", 1, 2],
            ["specificity", 2, 1, 0, 2, "", 0, 3],
            ["severity", 0, 1, 0, 0, 0, 0, 1],
            ["severity", 1, 0, 1, 0, 0, 0, 1],
            ["severity", 2, 0, 0, 2, 1, 0, 3],
            ["severity", 3, 0, 0, 0, 0, 1, 1],
        ])


class ValidationTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(eval_score.validate_rows(ROWS, fk.DB), [])

    def test_gold_ranges(self):
        bad = [row("B1", "easy", "high", "기타", R_FULL, 3, OK_, 2),
               row("B2", "easy", "high", "기타", R_FULL, 1, "확실", 2),
               row("B3", "easy", "high", "기타", R_FULL, 1, OK_, 4),
               row("B4", "easy", "보통", "몰라", R_FULL, True, OK_, 1)]
        errs = eval_score.validate_rows(bad, fk.DB)
        joined = "\n".join(errs)
        self.assertIn("B1: gold.specificity", joined)
        self.assertIn("B2: gold.corroboration", joined)
        self.assertIn("B3: gold.severity", joined)
        self.assertIn("B4: confidence", joined)
        self.assertIn("B4: upstream.category", joined)
        self.assertIn("B4: gold.specificity", joined)  # bool 은 정수가 아니다

    def test_resolution_against_db(self):
        missing = dict(R_FULL, game_id="G-100099")
        stranger = dict(R_CLEAN, targets=[{"nickname": "악당", "source": "신고문"}])
        broken = dict(R_FULL, game_id_source="추측")
        errs = eval_score.validate_rows([row("D1", "easy", "high", "기타", missing, 1, OK_, 1),
                                         row("D2", "easy", "high", "기타", stranger, 1, OK_, 1),
                                         row("D3", "easy", "high", "기타", broken, 1, OK_, 1)], fk.DB)
        joined = "\n".join(errs)
        self.assertIn("D1: upstream.resolution.game_id 'G-100099'가 DB 매치에 없습니다", joined)
        self.assertIn("D2: upstream.resolution의 대상 '악당'이(가) G-100002 참가자가 아닙니다", joined)
        self.assertIn("D3: upstream.resolution.game_id_source", joined)


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / "score.jsonl"
        self.results = self.dir / "results"
        fk.write_jsonl(self.data, ROWS)
        self.fn = fk.Recorder(RESPONSES, key=key)

    def main(self, extra, db=fk.DB):
        argv = ["--data", str(self.data), "--results-dir", str(self.results)] + extra
        return fk.run_main(eval_score, argv, task_fn=self.fn, fingerprint_fn=fk.fake_fingerprint,
                           model=fk.MODEL, versions=fk.VERSIONS, now=fk.FIXED_NOW, db=db)

    def test_full_flow(self):
        code, out = self.main(["--change", "채점 테스트", "--version", "v2"])
        self.assertEqual(code, 0)
        (run,) = fk.read_csv(self.results / "score_runs.csv")
        self.assertEqual(list(run), eval_score.COLUMNS)
        expect = {
            "task": "score", "version": "v2", "n": "6", "n_errors": "1", "item_exact_acc": "0.1667",
            "acc_excl_low": "0.25", "specificity_acc": "0.5", "specificity_mae": "0.6", "severity_acc": "0.6667",
            "severity_mae": "0.2", "corroboration_acc": "0.5", "corroboration_macro_f1": "0.4583",
            "f1_확인됨": "0.5", "f1_일부확인": "0.6667", "f1_확인불가": "0.6667", "f1_기록과다름": "0.0",
            "evidence_total_mae": "1.4", "evidence_level_acc": "0.5", "priority_score_mae": "1.0",
            "priority_level_acc": "0.5", "priority_spearman": "0.8208", "top_queue_recall": "0.5",
            "top_queue_precision": "1.0", "needs_supplement_acc": "0.6667",
            "acc_easy": "0.5", "acc_medium": "0.0", "acc_hard": "0.0",
        }
        self.assertEqual({k: run[k] for k in expect}, expect)
        case, kwargs = self.fn.calls[0][0][0], self.fn.calls[0][1]
        # 데이터에 reporter_account가 있으면 같이 넘긴다(사실 묶음의 신고자 표시용)
        self.assertEqual(set(case) - {"reporter_account"}, {"report", "category", "extraction", "resolution"})
        self.assertEqual(kwargs, {"version": "v2"})

        self.assertTrue(run["judged_confusion_file"].startswith("judged_confusion/"))
        judged_rows = fk.read_rows(self.results / run["judged_confusion_file"])
        self.assertEqual(judged_rows[1], ["specificity", "0", "0", "1", "0", "", "0", "1"])
        self.assertEqual(len(fk.read_rows(self.results / run["confusion_file"])), 5)
        detail = json.loads((self.results / run["metrics_file"]).read_text(encoding="utf-8"))
        self.assertEqual(detail["per_verdict"][PART]["precision"], 1.0)
        preds = {p["id"]: p for p in fk.read_jsonl(self.results / run["predictions_file"])}
        self.assertEqual(preds["S1"]["history_score"], 2)
        self.assertEqual(preds["S1"]["gold_derived"]["priority_level"], "P1 긴급")
        self.assertEqual(preds["S1"]["pred_derived"]["priority_score"], 7)
        self.assertEqual(preds["S1"]["pred_output"]["supplement_requests"], ["게임 번호"])
        self.assertEqual(preds["S1"]["input"]["resolution"], R_FULL)
        self.assertIsNone(preds["S5"]["pred_derived"])
        self.assertIn("severity.score", preds["S5"]["error"])
        self.assertIsNotNone(preds["S5"]["raw_excerpt"])
        self.assertIn("[혼동 행렬: 기록 대조]", out)
        self.assertIn("S3: 구체성 2->2, 대조 기록과 다름->확인됨, 심각도 1->1", out)

    def test_db_validation_exits_before_calls(self):
        db = copy.deepcopy(fk.DB)
        db["matches"]["G-100001"]["participants"] = [p for p in db["matches"]["G-100001"]["participants"]
                                                     if p["nickname"] != "보통이"]
        with self.assertRaises(SystemExit) as cm:
            self.main(["--change", "x"], db=db)
        self.assertIn("보통이", str(cm.exception))
        self.assertEqual(self.fn.calls, [])
        self.assertFalse(self.results.exists())

    def test_gold_validation_exits_before_calls(self):
        fk.write_jsonl(self.data, ROWS + [row("S9", "easy", "high", "기타", R_FULL, 2, OK_, 9)])
        with self.assertRaises(SystemExit) as cm:
            self.main(["--change", "x"])
        self.assertIn("S9: gold.severity", str(cm.exception))
        self.assertEqual(self.fn.calls, [])

    def test_repeat_and_history(self):
        self.main(["--change", "반복 채점", "--repeat", "2", "--name", "s"])
        runs = fk.read_csv(self.results / "score_runs.csv")
        self.assertEqual([r["name"] for r in runs], ["s-r1", "s-r2"])
        self.assertEqual(len(self.fn.calls), 12)
        code, out = fk.run_main(eval_score, ["--history", "--results-dir", str(self.results)])
        self.assertEqual(code, 0)
        self.assertIn("반복 채점", out)
        self.assertIn("item_exact_acc", out)
        self.assertIn("최근 2개 실행", out)


if __name__ == "__main__":
    unittest.main()
