"""eval_score.py 단위 테스트 (API 호출 없음).

실행: .venv/bin/python -m unittest discover -s evals -p "test_*.py" -v
"""

import contextlib
import csv
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_score as es  # noqa: E402

MODEL = "claude-haiku-5-5"
NA = None  # 해당 없음
BAD, GOOD, READY = "재문의 필요", "추가 확인 후 처리", "바로 처리 가능"


def make_response(text, stop_reason="end_turn"):
    """가짜 API 응답 객체. 문항당 토큰: input 10, output 5, cache_read 2, cache_write 3."""
    return SimpleNamespace(
        stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5,
                              cache_read_input_tokens=2, cache_creation_input_tokens=3))


def score_text(metrics, total, max_, ratio, verdict):
    """채점 응답 텍스트. metrics 원소: 정수 / None(해당 없음) / "MISSING"(줄 생략) / 문자열(그대로 사용)."""
    lines = []
    for name, m in zip(es.METRIC_NAMES, metrics):
        if m == "MISSING":
            continue
        body = "해당 없음 — 적용하지 않습니다" if m is None else (f"{m}/2 — 근거" if isinstance(m, int) else m)
        lines.append(f"- {name}: {body}")
    return ("## 지표별 점수\n" + "\n".join(lines) + f"\n\n## 종합\n- 합계: {total}/{max_}\n- 비율: {ratio}%\n"
            f"- 처리 판정: {verdict} — 사유\n\n## 보충 요청\n- 정보 충분성: 더 알려주세요\n")


def make_row(rid, category, metrics, total, max_, ratio, verdict, difficulty="easy", confidence="high"):
    return {"id": rid, "question": f"문의 {rid}",
            "upstream": {"category": category, "basis": f"근거 {rid}",
                         "extracted": "- asset_id: 없음\n- os: 없음\n- 증상: 없음", "to_check": "없음"},
            "gold": {"metrics": metrics, "total": total, "max": max_, "ratio": ratio, "verdict": verdict},
            "difficulty": difficulty, "confidence": confidence, "tags": [], "rationale": ""}


class RuleTest(unittest.TestCase):
    def test_max_score_and_mask(self):
        self.assertEqual([es.max_score(c) for c in ("장애", "권한", "사용법", "기타", "빈값", "")], [12, 8, 8, 8, 8, 8])
        self.assertEqual(es.applicable_mask("장애"), [True] * 6)
        self.assertEqual(es.applicable_mask("권한"), [True, True, False, False, True, True])
        self.assertEqual(es.applicable_mask("빈값"), [True, True, False, False, True, True])

    def test_ratio_rounds_half_up(self):
        # 5/8 = 62.5 -> 63 (0.5 올림), 1/8 = 12.5 -> 13, 7/12 = 58.33 -> 58, 11/12 = 91.67 -> 92
        cases = [(5, 8, 63), (1, 8, 13), (7, 12, 58), (11, 12, 92), (0, 8, 0), (12, 12, 100), (3, 8, 38)]  # 3/8 = 37.5 -> 38
        for total, max_, expected in cases:
            self.assertEqual(es.ratio_of(total, max_), expected, f"{total}/{max_}")

    def test_verdict_boundary_69_70(self):
        # 만점 100 으로 비율을 직접 만든다: 69% 는 바로 처리 불가, 70% 부터 가능
        self.assertEqual(es.verdict_rule(2, 2, 69, 100), GOOD)
        self.assertEqual(es.verdict_rule(2, 2, 70, 100), READY)
        # 반올림 경계: 139/200 = 69.5% -> 70 으로 올림 -> 바로 처리 가능, 138/200 = 69% -> 불가
        self.assertEqual(es.verdict_rule(2, 2, 139, 200), READY)
        self.assertEqual(es.verdict_rule(2, 2, 138, 200), GOOD)

    def test_verdict_gates(self):
        self.assertEqual(es.verdict_rule(0, 2, 100, 100), BAD)   # 게이트 하나라도 0점
        self.assertEqual(es.verdict_rule(2, 0, 100, 100), BAD)
        self.assertEqual(es.verdict_rule(0, 0, 0, 100), BAD)
        self.assertEqual(es.verdict_rule(1, 2, 100, 100), GOOD)  # 게이트가 1점이면 비율이 높아도 바로 처리 불가
        self.assertEqual(es.verdict_rule(2, 1, 100, 100), GOOD)

    def test_expected_verdict_depends_on_max_by_category(self):
        # 같은 합계 6점이라도 만점이 다르다: 비장애 [2,2,N,N,2,0] = 6/8 = 75% -> 바로 처리 가능
        self.assertEqual(es.expected_verdict([2, 2, NA, NA, 2, 0], "권한"), READY)
        # 장애 [2,2,0,0,2,0] = 6/12 = 50% -> 추가 확인 후 처리
        self.assertEqual(es.expected_verdict([2, 2, 0, 0, 2, 0], "장애"), GOOD)
        # 장애 [2,2,1,1,2,0] = 8/12 = 66.67 -> 67% (<70) -> 추가 확인 후 처리, 한 점 더 [2,2,2,1,2,0] = 9/12 = 75% -> 바로
        self.assertEqual(es.expected_verdict([2, 2, 1, 1, 2, 0], "장애"), GOOD)
        self.assertEqual(es.expected_verdict([2, 2, 2, 1, 2, 0], "장애"), READY)
        # 만점 12/12
        self.assertEqual(es.expected_verdict([2] * 6, "장애"), READY)
        # 비장애 게이트 지표 5 가 0점이면 재문의
        self.assertEqual(es.expected_verdict([2, 2, NA, NA, 0, 2], "사용법"), BAD)
        # 비장애 [2,1,N,N,2,0] = 5/8 = 62.5 -> 63%, 게이트 1점 -> 추가 확인 후 처리
        self.assertEqual(es.expected_verdict([2, 1, NA, NA, 2, 0], "기타"), GOOD)


class ParseTest(unittest.TestCase):
    def test_normal_with_not_applicable(self):
        p = es.parse_score_response(score_text([2, 1, NA, NA, 2, 0], 5, 8, 63, GOOD))
        self.assertEqual(p["metrics"], [2, 1, None, None, 2, 0])
        self.assertEqual((p["total"], p["max"], p["ratio"], p["verdict"]), (5, 8, 63, GOOD))
        self.assertEqual(p["format_errors"], [])
        self.assertIn("정보 충분성", p["supplement"])

    def test_format_errors(self):
        cases = {
            "지표 줄 없음": (score_text([2, 2, 2, "MISSING", 2, 2], 10, 12, 83, GOOD), [2, 2, 2, "invalid", 2, 2]),
            "점수 범위 밖": (score_text([2, 3, 2, 2, 2, 2], 13, 12, 108, GOOD), [2, "invalid", 2, 2, 2, 2]),
            "만점 표기가 2 아님": (score_text([2, "1/3 — 근거", 2, 2, 2, 2], 11, 12, 92, GOOD), [2, "invalid", 2, 2, 2, 2]),
        }
        for label, (text, expected) in cases.items():
            p = es.parse_score_response(text)
            self.assertEqual(p["metrics"], expected, label)
            self.assertEqual(len(p["format_errors"]), 1, label)

    def test_summary_failures(self):
        text = score_text([2] * 6, 12, 12, 100, READY)
        no_total = es.parse_score_response(text.replace("- 합계: 12/12", "- 합계: 모름"))
        self.assertIsNone(no_total["total"])
        self.assertEqual(len(no_total["format_errors"]), 1)
        no_ratio = es.parse_score_response(text.replace("- 비율: 100%", "- 비율: 높음"))
        self.assertIsNone(no_ratio["ratio"])
        bad_verdict = es.parse_score_response(text.replace(READY, "처리 가능"))
        self.assertIsNone(bad_verdict["verdict"])
        nothing = es.parse_score_response("그냥 서술형 답변")
        self.assertEqual(nothing["metrics"], ["invalid"] * 6)
        self.assertEqual(len(nothing["format_errors"]), 6 + 3)  # 지표 6 + 합계, 비율, 판정

    def test_verdict_name_with_markup(self):
        text = score_text([2] * 6, 12, 12, 100, "**바로 처리 가능**")
        self.assertEqual(es.parse_score_response(text)["verdict"], READY)


class ConsistencyTest(unittest.TestCase):
    def check(self, metrics, total, max_, verdict):
        return es.consistency(es.parse_score_response(score_text(metrics, total, max_, 0, verdict)))

    def test_consistent(self):
        # 지표 합 12 = 합계 12, 게이트 2,2 비율 100% -> 바로 처리 가능
        self.assertEqual(self.check([2] * 6, 12, 12, READY), (False, False, READY))

    def test_sum_error_independent_of_rule(self):
        # 지표 합 = 2+2+1+1+2+0 = 8 인데 합계를 9 로 씀 -> 합계 오류.
        # 규칙은 모델이 쓴 합계 9/12 = 75% 로 계산하므로 판정 "바로 처리 가능" 은 규칙과 일치(위반 아님)
        self.assertEqual(self.check([2, 2, 1, 1, 2, 0], 9, 12, READY), (True, False, READY))

    def test_rule_violation(self):
        # 게이트 2,2 이고 합계 12/12 = 100% 인데 판정을 "추가 확인 후 처리"로 씀 -> 규칙 위반
        self.assertEqual(self.check([2] * 6, 12, 12, GOOD), (False, True, READY))
        # 게이트 지표 1 이 0점인데 "추가 확인 후 처리" -> 위반 (규칙은 재문의 필요)
        self.assertEqual(self.check([0, 2, 2, 2, 2, 2], 10, 12, GOOD), (False, True, BAD))

    def test_not_evaluable(self):
        # 지표 4 줄이 없으면 지표 합을 알 수 없어 합계 오류는 판단 불가(None).
        # 게이트 2,2 와 모델이 쓴 합계 10/12 = 83% 로 규칙을 적용하면 바로 처리 가능인데 모델은 추가 확인이라 썼으므로 위반
        p = es.parse_score_response(score_text([2, 2, 2, "MISSING", 2, 2], 10, 12, 83, GOOD))
        self.assertEqual(es.consistency(p), (None, True, READY))

    def test_not_evaluable_edge_cases(self):
        p = es.parse_score_response(score_text([2, 2, 2, "MISSING", 2, 2], 10, 12, 83, READY))
        sum_error, violation, rule = es.consistency(p)
        self.assertIsNone(sum_error)
        self.assertEqual((violation, rule), (False, READY))  # 10/12 = 83%, 게이트 2,2 -> 바로 처리 가능, 일치
        p = es.parse_score_response("서술형")
        self.assertEqual(es.consistency(p), (None, None, None))


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (5문항)
#
#  id  분류   난이도 신뢰도  정답 지표 [m1..m6]   합계  판정          예측
#  S1  장애   easy   high    [2,2,2,2,2,2]  12/12 100% 바로 처리 가능  지표 [2,2,2,2,2,2] 합계 12/12 바로 처리 가능 (완전 일치)
#  S2  권한   easy   high    [2,1,N,N,2,0]   5/8  63%  추가 확인 후 처리  지표 [2,2,N,N,2,0] 합계 6/8 75% 바로 처리 가능
#  S3  기타   medium medium  [0,0,N,N,1,0]   1/8  13%  재문의 필요      지표 [0,0,N,N,1,0] 합계 2/8(틀림) 25% 재문의 필요
#  S4  장애   hard   low     [1,1,0,0,2,1]   5/12 42%  추가 확인 후 처리  지표 4 줄 없음(형식 오류), [1,1,0,-,2,1] 합계 5/12 판정 바로 처리 가능
#  S5  사용법 medium high    [2,2,N,N,2,2]   8/8 100%  바로 처리 가능   API 예외(오류)
#
# 처리 판정: 맞은 문항 S1, S3 -> accuracy 2/5 = 0.4 (S4 는 형식오류, S5 는 오류라 오답)
#   예측 상태: S1 바로, S2 바로, S3 재문의, S4 형식오류, S5 오류
#   바로 처리 가능: TP 1(S1), 예측 2(S1,S2), 정답 2(S1,S5) -> P 1/2, R 1/2, F1 1/2
#   추가 확인 후 처리: TP 0, 예측 0, 정답 2 -> P 0(분모 0), R 0, F1 0
#   재문의 필요: TP 1, 예측 1, 정답 1 -> 1, 1, 1
#   macro_f1 = (0.5 + 0 + 1) / 3 = 0.5
# 신뢰도 low(S4) 제외: S1 맞음, S2 틀림, S3 맞음, S5 틀림 -> 2/4 = 0.5
# 난이도별: easy S1 맞음/S2 틀림 0.5, medium S3 맞음/S5 틀림 0.5, hard S4 틀림 0.0
# 지표별 (정답이 적용 대상인 문항만, 읽지 못한 예측은 오답):
#   m1: 5문항 모두 적용, 예측 [2,2,0,1,읽지못함] -> 일치 S1,S2,S3,S4 = 4/5 = 0.8, MAE = 차이 0,0,0,0 의 평균 = 0
#   m2: 정답 [2,1,0,1,2], 예측 [2,2,0,1,-] -> 일치 3/5 = 0.6, MAE = (0+1+0+0)/4 = 0.25
#   m3: 적용 S1, S4 -> 예측 2, 0 -> 2/2 = 1.0, MAE 0
#   m4: 적용 S1, S4 -> 예측 2, 읽지못함 -> 1/2 = 0.5, MAE = 0/1 = 0 (읽지 못한 예측은 제외)
#   m5: 정답 [2,2,1,2,2], 예측 [2,2,1,2,-] -> 4/5 = 0.8, m6: 정답 [2,0,0,1,2], 예측 [2,0,0,1,-] -> 0.8
# applicability_acc: 문항 x 지표 30쌍 중 일치 = S1 6 + S2 6 + S3 6 + S4 5(지표 4 읽지 못함) + S5 0(예측 전부 읽지 못함) = 23/30
# metric_exact_acc: 정답이 적용 대상인 쌍 = 6+4+4+6+4 = 24, 일치 = 6 + 3(S2 의 m2 만 틀림) + 4 + 5 + 0 = 18 -> 18/24 = 0.75
# all_metrics_exact_acc: S1, S3 만 6개 모두 일치 -> 2/5 = 0.4
# total_mae: 모델이 합계를 쓴 문항 S1(|12-12|=0), S2(|6-5|=1), S3(|2-1|=1), S4(|5-5|=0) -> 2/4 = 0.5
# sum_error_rate: 판단 가능한 문항 S1(합 12=12), S2(합 6=6), S3(지표 합 1 != 2) -> 1/3 (S4, S5 는 지표를 못 읽어 제외)
# verdict_rule_violation_rate: 판단 가능 S1(규칙 바로=바로), S2(게이트 2,2 합계 6/8=75% -> 바로=바로),
#   S3(게이트 지표1 이 0 -> 재문의=재문의), S4(게이트 1,2 -> 추가 확인인데 모델은 바로 -> 위반) -> 1/4
# format_error_rate = 1/5
# ---------------------------------------------------------------------------
ROWS = [
    make_row("S1", "장애", [2, 2, 2, 2, 2, 2], 12, 12, 100, READY, "easy", "high"),
    make_row("S2", "권한", [2, 1, NA, NA, 2, 0], 5, 8, 63, GOOD, "easy", "high"),
    make_row("S3", "기타", [0, 0, NA, NA, 1, 0], 1, 8, 13, BAD, "medium", "medium"),
    make_row("S4", "장애", [1, 1, 0, 0, 2, 1], 5, 12, 42, GOOD, "hard", "low"),
    make_row("S5", "사용법", [2, 2, NA, NA, 2, 2], 8, 8, 100, READY, "medium", "high"),
]
ANSWERS = {
    "S1": score_text([2, 2, 2, 2, 2, 2], 12, 12, 100, READY),
    "S2": score_text([2, 2, NA, NA, 2, 0], 6, 8, 75, READY),
    "S3": score_text([0, 0, NA, NA, 1, 0], 2, 8, 25, BAD),
    "S4": score_text([1, 1, 0, "MISSING", 2, 1], 5, 12, 42, READY),
}


def fake_score(question, category, basis, extracted, to_check):
    rid = question.split()[-1]
    if rid not in ANSWERS:
        raise ConnectionError("네트워크 끊김")
    return make_response(ANSWERS[rid])


def run_all(rows=ROWS, fn=fake_score):
    return [es.predict_one(fn, r) for r in rows]


class MetricsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = run_all()
        cls.m = es.compute_metrics(cls.results)

    def test_status_and_verdict_state(self):
        self.assertEqual([r["status"] for r in self.results], ["ok", "ok", "ok", "format_error", "error"])
        self.assertEqual([r["verdict_state"] for r in self.results], [READY, READY, BAD, "형식오류", "오류"])
        self.assertEqual((self.m["n"], self.m["n_errors"], self.m["n_format_errors"]), (5, 1, 1))

    def test_verdict_metrics(self):
        m = self.m
        self.assertAlmostEqual(m["accuracy"], 0.4)
        pc = m["per_class"]
        self.assertEqual((pc[READY]["precision"], pc[READY]["recall"], pc[READY]["f1"]), (0.5, 0.5, 0.5))
        self.assertEqual((pc[GOOD]["precision"], pc[GOOD]["recall"], pc[GOOD]["f1"]), (0.0, 0.0, 0.0))
        self.assertEqual((pc[BAD]["precision"], pc[BAD]["recall"], pc[BAD]["f1"]), (1.0, 1.0, 1.0))
        self.assertAlmostEqual(m["macro_f1"], 0.5)
        self.assertAlmostEqual(m["verdict_acc_excl_low"], 0.5)
        self.assertEqual(m["acc_by_difficulty"], {"easy": 0.5, "medium": 0.5, "hard": 0.0})

    def test_per_metric(self):
        pm = self.m["per_metric"]
        expected = [  # (acc, mae)
            (0.8, 0.0), (0.6, 0.25), (1.0, 0.0), (0.5, 0.0), (0.8, 0.0), (0.8, 0.0)]
        for i, (acc, mae) in enumerate(expected):
            self.assertAlmostEqual(pm[i]["acc"], acc, msg=f"m{i + 1} acc")
            self.assertAlmostEqual(pm[i]["mae"], mae, msg=f"m{i + 1} mae")
        self.assertEqual([p["n_applicable"] for p in pm], [5, 5, 2, 2, 5, 5])

    def test_aggregates(self):
        m = self.m
        self.assertAlmostEqual(m["applicability_acc"], 23 / 30)
        self.assertAlmostEqual(m["metric_exact_acc"], 0.75)
        self.assertAlmostEqual(m["all_metrics_exact_acc"], 0.4)
        self.assertAlmostEqual(m["total_mae"], 0.5)
        self.assertAlmostEqual(m["sum_error_rate"], 1 / 3)
        self.assertAlmostEqual(m["verdict_rule_violation_rate"], 0.25)
        self.assertAlmostEqual(m["format_error_rate"], 0.2)

    def test_consistency_flags_per_item(self):
        by_id = {r["id"]: r for r in self.results}
        self.assertEqual((by_id["S3"]["sum_error"], by_id["S3"]["rule_violation"]), (True, False))
        self.assertEqual((by_id["S4"]["sum_error"], by_id["S4"]["rule_violation"]), (None, True))
        self.assertEqual((by_id["S5"]["sum_error"], by_id["S5"]["rule_violation"]), (None, None))
        self.assertEqual(by_id["S4"]["metric_match"], [True, True, True, False, True, True])
        self.assertEqual(by_id["S2"]["metric_match"], [True, False, True, True, True, True])  # N == N 은 일치

    def test_verdict_confusion(self):
        self.assertEqual(es.verdict_confusion_rows(self.results), [
            ["정답\\예측", READY, GOOD, BAD, "형식오류", "오류", "합계"],
            [READY, 1, 0, 0, 0, 1, 2],  # S1 -> 바로, S5 -> 오류
            [GOOD, 1, 0, 0, 1, 0, 2],   # S2 -> 바로, S4 -> 형식오류
            [BAD, 0, 0, 1, 0, 0, 1],    # S3 -> 재문의
        ])

    def test_metric_confusion(self):
        rows = es.metric_confusion_rows(self.results)
        self.assertEqual(rows[0], ["metric", "gold_score", "pred_0", "pred_1", "pred_2", "pred_NA", "pred_invalid", "합계"])
        self.assertEqual(len(rows), 1 + 6 * 3)
        by_key = {(r[0], r[1]): r[2:] for r in rows[1:]}
        # m1: 정답 0 = S3(예측 0) / 정답 1 = S4(예측 1) / 정답 2 = S1(2), S2(2), S5(읽지 못함)
        self.assertEqual(by_key[("m1", 0)], [1, 0, 0, 0, 0, 1])
        self.assertEqual(by_key[("m1", 1)], [0, 1, 0, 0, 0, 1])
        self.assertEqual(by_key[("m1", 2)], [0, 0, 2, 0, 1, 3])
        # m2: 정답 1 = S2(예측 2), S4(예측 1)
        self.assertEqual(by_key[("m2", 1)], [0, 1, 1, 0, 0, 2])
        # m3: 정답이 적용 대상인 건 S1(2), S4(0) 뿐
        self.assertEqual(by_key[("m3", 0)], [1, 0, 0, 0, 0, 1])
        self.assertEqual(by_key[("m3", 1)], [0, 0, 0, 0, 0, 0])
        self.assertEqual(by_key[("m3", 2)], [0, 0, 1, 0, 0, 1])
        # m4: S4 의 지표 4 는 줄이 없어 읽지 못함
        self.assertEqual(by_key[("m4", 0)], [0, 0, 0, 0, 1, 1])

    def test_not_applicable_prediction_for_applicable_gold(self):
        # 정답 [2]*6(장애)인데 모델이 지표 3 을 해당 없음으로 답한 경우: pred_NA, MAE 제외, 해당 없음 불일치
        row = make_row("N1", "장애", [2] * 6, 12, 12, 100, READY)
        res = [es.predict_one(lambda *a: make_response(score_text([2, 2, NA, 2, 2, 2], 10, 10, 100, READY)), row)]
        m = es.compute_metrics(res)
        self.assertEqual(res[0]["status"], "ok")
        self.assertEqual(es.metric_confusion_rows(res)[1 + 2 * 3 + 2][2:], [0, 0, 0, 1, 0, 1])  # m3, 정답 2
        self.assertEqual(m["per_metric"][2]["acc"], 0.0)  # 해당 없음은 오답
        self.assertIsNone(m["per_metric"][2]["mae"])  # MAE 대상 없음
        self.assertAlmostEqual(m["applicability_acc"], 5 / 6)  # 6쌍 중 지표 3 만 해당 없음 여부 불일치
        self.assertEqual(m["total_mae"], 2)  # |10 - 12|


class PredictOneTest(unittest.TestCase):
    def test_arguments_and_blank_category(self):
        calls = []
        row = make_row("B1", "빈값", [0, 0, NA, NA, 0, 0], 0, 8, 0, BAD)

        def fn(q, c, b, e, t):
            calls.append((q, c, b, e, t))
            return make_response(score_text([0, 0, NA, NA, 0, 0], 0, 8, 0, BAD))

        r = es.predict_one(fn, row)
        self.assertEqual(calls, [("문의 B1", "", "근거 B1", row["upstream"]["extracted"], "없음")])
        self.assertTrue(r["verdict_correct"])
        self.assertEqual((r["input_tokens"], r["output_tokens"], r["cache_read_tokens"], r["cache_write_tokens"]),
                         (10, 5, 2, 3))

    def test_refusal_and_exception_are_errors_not_format_errors(self):
        row = ROWS[0]
        r = es.predict_one(lambda *a: make_response("", stop_reason="refusal"), row)
        self.assertEqual((r["status"], r["verdict_state"]), ("error", "오류"))
        self.assertIn("refusal", r["error"])

        def boom(*a):
            raise RuntimeError("실패 sk-ant-SECRET999")

        r2 = es.predict_one(boom, row)
        self.assertEqual(r2["status"], "error")
        self.assertNotIn("SECRET999", r2["error"])
        self.assertEqual(r2["pred"]["metrics"], ["invalid"] * 6)

    def test_unparsable_is_format_error(self):
        r = es.predict_one(lambda *a: make_response("서술형 답변입니다"), ROWS[0])
        self.assertEqual((r["status"], r["verdict_state"], r["error"]), ("format_error", "형식오류", None))
        self.assertEqual(r["raw_excerpt"], "서술형 답변입니다")  # 원인 확인용으로 응답을 남긴다
        ok = es.predict_one(lambda *a: make_response(ANSWERS["S1"]), ROWS[0])
        self.assertIsNone(ok["raw_excerpt"])
        self.assertFalse(r["verdict_correct"])


class ValidationTest(unittest.TestCase):
    def test_valid_rows(self):
        self.assertEqual(es.validate_rows(ROWS), [])

    def errs_for(self, row):
        return es.validate_rows([row])

    def test_mask_mismatch(self):
        # 장애인데 지표 3 이 null / 권한인데 지표 3 에 점수가 있음
        e1 = self.errs_for(make_row("M1", "장애", [2, 2, NA, 2, 2, 2], 10, 12, 83, GOOD))
        e2 = self.errs_for(make_row("M2", "권한", [2, 2, 1, NA, 2, 2], 9, 8, 100, READY))
        self.assertTrue(e1 and e1[0].startswith("M1:") and "적용 범위" in e1[0])
        self.assertTrue(e2 and e2[0].startswith("M2:"))

    def test_computed_values_mismatch(self):
        good = make_row("C0", "권한", [2, 1, NA, NA, 2, 0], 5, 8, 63, GOOD)
        self.assertEqual(self.errs_for(good), [])
        for key, wrong in (("total", 6), ("max", 12), ("ratio", 62), ("verdict", READY)):
            row = make_row("C1", "권한", [2, 1, NA, NA, 2, 0], 5, 8, 63, GOOD)
            row["gold"][key] = wrong
            errs = self.errs_for(row)
            self.assertEqual(len(errs), 1, key)
            self.assertIn(f"gold.{key}", errs[0])
            self.assertTrue(errs[0].startswith("C1:"))

    def test_structure_problems(self):
        bad_score = make_row("X1", "장애", [2, 2, 2, 2, 2, 3], 13, 12, 100, READY)
        short = make_row("X2", "장애", [2, 2, 2, 2, 2], 10, 12, 83, GOOD)
        bad_conf = make_row("X3", "장애", [2] * 6, 12, 12, 100, READY, confidence="낮음")
        bad_cat = make_row("X4", "모름", [2] * 6, 12, 12, 100, READY)
        errs = es.validate_rows([bad_score, short, bad_conf, bad_cat])
        for rid in ("X1", "X2", "X3", "X4"):
            self.assertTrue(any(e.startswith(rid + ":") for e in errs), rid)


# ---------------------------------------------------------------------------
# 전체 흐름 (임시 폴더, 가짜 채점기 주입)
# ---------------------------------------------------------------------------
FIXED_NOW = datetime(2026, 5, 6, 7, 8, 9)


def write_data(path, rows=ROWS):
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / "score.jsonl"
        self.results = self.dir / "results"
        write_data(self.data)

    def run_main(self, extra, fn=fake_score, model=None):
        argv = ["--data", str(self.data), "--results-dir", str(self.results), "--workers", "3"] + extra
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = es.main(argv, score_fn=fn, now=FIXED_NOW, model=model)
        return code, out.getvalue()

    def read_runs(self):
        with open(self.results / "score_runs.csv", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_full_flow(self):
        code, out = self.run_main(["--change", "테스트"])
        self.assertEqual(code, 0)
        (run,) = self.read_runs()
        self.assertEqual(list(run), es.COLUMNS)
        self.assertEqual((run["task"], run["model"]), ("scoring", MODEL))
        self.assertEqual((run["n"], run["n_errors"], run["n_format_errors"]), ("5", "1", "1"))
        self.assertEqual((run["accuracy"], run["macro_f1"], run["verdict_acc_excl_low"]), ("0.4", "0.5", "0.5"))
        self.assertEqual((run["precision_바로처리"], run["recall_바로처리"], run["f1_바로처리"]), ("0.5", "0.5", "0.5"))
        self.assertEqual((run["f1_추가확인"], run["f1_재문의"]), ("0.0", "1.0"))
        self.assertEqual((run["acc_m1"], run["acc_m2"], run["mae_m2"]), ("0.8", "0.6", "0.25"))
        self.assertEqual(run["applicability_acc"], str(round(23 / 30, 4)))
        self.assertEqual((run["metric_exact_acc"], run["all_metrics_exact_acc"], run["total_mae"]), ("0.75", "0.4", "0.5"))
        self.assertEqual(run["sum_error_rate"], str(round(1 / 3, 4)))
        self.assertEqual((run["verdict_rule_violation_rate"], run["format_error_rate"]), ("0.25", "0.2"))
        self.assertEqual((run["acc_easy"], run["acc_medium"], run["acc_hard"]), ("0.5", "0.5", "0.0"))
        # 비용: 응답을 받은 4문항 합 input 40, output 20, cache_read 8, cache_write 12 (예외 문항은 0)
        #   (40*0.10 + 20*0.50 + 8*0.01 + 12*0.125) / 1e6 = (4 + 10 + 0.08 + 1.5) / 1e6 = 15.58e-6
        self.assertEqual((run["input_tokens"], run["output_tokens"]), ("40", "20"))
        self.assertEqual(run["cost_usd"], "0.000016")
        self.assertEqual(run["pricing"], "claude-haiku-5-5@2026-11-21")
        self.assertNotEqual(run["wall_sec"], "")

        with open(self.results / run["confusion_file"], encoding="utf-8-sig", newline="") as f:
            self.assertEqual(len(list(csv.reader(f))), 4)
        with open(self.results / run["metric_confusion_file"], encoding="utf-8-sig", newline="") as f:
            self.assertEqual(len(list(csv.reader(f))), 19)
        self.assertTrue(run["metric_confusion_file"].startswith("metric_confusion/"))
        with open(self.results / run["predictions_file"], encoding="utf-8") as f:
            preds = {p["id"]: p for p in map(json.loads, f)}
        self.assertEqual(list(preds), ["S1", "S2", "S3", "S4", "S5"])
        self.assertEqual(preds["S2"]["gold"]["metrics"], [2, 1, None, None, 2, 0])
        self.assertEqual(preds["S2"]["pred"]["metrics"], [2, 2, None, None, 2, 0])
        self.assertEqual(preds["S2"]["metric_match"], [True, False, True, True, True, True])
        self.assertIn("정보 충분성", preds["S2"]["supplement"])
        self.assertTrue(preds["S3"]["sum_error"])
        self.assertTrue(preds["S4"]["rule_violation"])
        self.assertEqual(preds["S4"]["status"], "format_error")
        self.assertIn("ConnectionError", preds["S5"]["error"])
        for key in ("latency_sec", "input_tokens", "output_tokens", "cost_usd", "verdict_state"):
            self.assertIn(key, preds["S1"])
        self.assertIn("[속도와 비용]", out)
        self.assertIn("S2: 추가 확인 후 처리 -> 바로 처리 가능", out)

    def test_invalid_gold_exits_before_calls(self):
        bad = make_row("S9", "권한", [2, 1, NA, NA, 2, 0], 5, 8, 99, GOOD)  # ratio 틀림
        write_data(self.data, ROWS + [bad])
        called = []
        with self.assertRaises(SystemExit) as cm:
            self.run_main(["--change", "x"], fn=lambda *a: called.append(a))
        self.assertIn("S9", str(cm.exception))
        self.assertIn("gold.ratio", str(cm.exception))
        self.assertEqual(called, [])
        self.assertFalse(self.results.exists())

    def test_unknown_model_and_bad_csv_exit_before_calls(self):
        called = []
        with self.assertRaises(SystemExit):
            self.run_main(["--change", "x"], fn=lambda *a: called.append(a), model="no-such-model")
        self.results.mkdir()
        (self.results / "score_runs.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.run_main(["--change", "x"], fn=lambda *a: called.append(a))
        self.assertEqual(called, [])
        self.assertEqual((self.results / "score_runs.csv").read_text(encoding="utf-8"), "a,b\n1,2\n")

    def test_two_runs_limit_ids_history(self):
        self.run_main(["--change", "첫번째", "--ids", "S3,S1,S2", "--limit", "2"])
        self.run_main(["--change", "두번째"])
        runs = self.read_runs()
        self.assertEqual([r["n"] for r in runs], ["2", "5"])
        self.assertEqual(runs[1]["run_id"], runs[0]["run_id"] + "-2")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(es.main(["--history", "--results-dir", str(self.results)]), 0)
        self.assertIn("두번째", out.getvalue())

    def test_missing_version_module(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_main(["--change", "x", "--version", "v999"])
        self.assertIn("llm_scoring_v999", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
