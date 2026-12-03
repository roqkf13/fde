"""eval_ext.py 단위 테스트 (API 호출 없음).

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
import eval_ext  # noqa: E402

MODEL = "claude-haiku-5-5"
NONE = "없음"


def make_response(text, stop_reason="end_turn"):
    """가짜 API 응답 객체. 문항당 토큰: input 10, output 5, cache_read 2, cache_write 3."""
    return SimpleNamespace(
        stop_reason=stop_reason, content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5,
                              cache_read_input_tokens=2, cache_creation_input_tokens=3))


def ext_text(asset, os_, symptom, to_check="없음"):
    return (f"## 추출 결과\n- asset_id: {asset}\n- os: {os_}\n- 증상: {symptom}\n\n"
            f"## 추출 근거\n- asset_id: 근거\n- os: 근거\n- 증상: 근거\n\n## 확인 필요 사항\n{to_check}\n")


def make_row(rid, asset, os_, present, keywords, difficulty, category="장애", question=None):
    return {"id": rid, "question": question or f"문의 {rid}",
            "upstream": {"category": category, "basis": f"근거 {rid}"},
            "asset_id": asset, "os": os_, "symptom_present": present, "symptom_keywords": keywords,
            "difficulty": difficulty, "tags": [], "rationale": ""}


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (6문항)
#
#  id  난이도 정답(asset / os / 증상)                          예측(asset / os / 증상)
#  E1  easy   NB-0001 / Windows 11 / 있음 [[파란 화면,블루스크린],[재시작,재부팅]]
#                                                              NB-0001 / Windows 11 / "블루스크린이 뜨고 재부팅됨"
#  E2  easy   NB-0002 / macOS 14 / 있음 [[슬랙],[알림]]        MB-0002 / macOS 14 Sonoma / "슬랙 앱이 느림"
#  E3  medium 없음 / Windows 10 / 있음 [[VPN,브이피엔]]        없음 / 없음 / "VPN 접속 안 됨"
#  E4  medium 없음 / 없음 / 없음                               PC-9999 / Windows 11 / 없음
#  E5  hard   PC-2210 / Windows / 있음 [[느려]]                PC-2210 / Windows 11 / 없음
#  E6  hard   SRV-0058 / Ubuntu 22.04 / 있음 [[SSH],[끊]]      (API 예외 -> 오류)
#
# asset_id 상태: E1 정답 값, E2 다른 값, E3 없음, E4 다른 값(환각), E5 정답 값, E6 오류
#   TP=2(E1,E5)  FP=2(E2,E4)  FN=정답이 값인 4개(E1,E2,E5,E6) - TP 2 = 2(E2,E6)
#   precision 2/4, recall 2/4, f1 0.5, accuracy = E1,E3,E5 맞음 -> 3/6 = 0.5 (E3 은 정답 없음/예측 없음이라 정답)
# os 상태: E1 정답 값, E2 정답 값("macOS 14 Sonoma" 은 남은 "sonoma" 에 숫자 없음), E3 없음,
#          E4 다른 값, E5 다른 값("Windows 11" 은 남은 "11" 에 숫자 있음), E6 오류
#   TP=2  FP=2(E4,E5)  FN=정답이 값인 5개(E1,E2,E3,E5,E6) - 2 = 3(E3,E5,E6)
#   precision 2/4=0.5, recall 2/5=0.4, f1 = 2*0.5*0.4/0.9 = 4/9, accuracy = E1,E2 -> 2/6
# 증상 있음/없음: 예측 있음 = E1,E2,E3 / 없음 = E4,E5 / 오류 = E6
#   TP=3(E1,E2,E3)  FP=0  FN=정답 있음인데 예측이 있음이 아닌 E5,E6 = 2
#   precision 3/3=1, recall 3/5=0.6, f1 = 2*1*0.6/1.6 = 0.75, accuracy = E1~E4 맞음 -> 4/6
# macro_f1 = (0.5 + 4/9 + 0.75) / 3 = 61/108 = 0.5648
# item_exact_acc = 세 필드가 모두 맞은 문항 E1 하나 -> 1/6
# 키워드 재현율(정답 증상 있음 5개 문항): E1 2/2=1, E2 1/2=0.5(슬랙만), E3 1/1=1, E5 0/1=0(예측 증상이 없음), E6 0/2=0(오류)
#   평균 = (1 + 0.5 + 1 + 0 + 0) / 5 = 0.5
# 환각률: 정답이 없음인 필드 기회 = asset_id(E3,E4) + os(E4) = 3, 예측이 값인 것 = E4 의 asset_id, os = 2 -> 2/3
# 난이도별 item_exact: easy E1 맞음/E2 틀림 = 0.5, medium 0/2 = 0, hard 0/2 = 0
# ---------------------------------------------------------------------------
ROWS = [
    make_row("E1", "NB-0001", "Windows 11", True, [["파란 화면", "블루스크린"], ["재시작", "재부팅"]], "easy"),
    make_row("E2", "NB-0002", "macOS 14", True, [["슬랙"], ["알림"]], "easy"),
    make_row("E3", NONE, "Windows 10", True, [["VPN", "브이피엔"]], "medium"),
    make_row("E4", NONE, NONE, False, [], "medium"),
    make_row("E5", "PC-2210", "Windows", True, [["느려"]], "hard"),
    make_row("E6", "SRV-0058", "Ubuntu 22.04", True, [["SSH"], ["끊"]], "hard"),
]
ANSWERS = {  # 문항 id -> 모델이 돌려줄 응답 텍스트 (E6 은 예외)
    "E1": ext_text("NB-0001", "Windows 11", "부팅 중 블루스크린이 뜨고 재부팅됨"),
    "E2": ext_text("MB-0002", "macOS 14 Sonoma", "슬랙 앱이 느림"),
    "E3": ext_text(NONE, NONE, "VPN 접속 안 됨"),
    "E4": ext_text("PC-9999", "Windows 11", NONE),
    "E5": ext_text("PC-2210", "Windows 11", NONE),
}


def fake_extract(question, category, basis):
    rid = question.split()[-1]
    if rid not in ANSWERS:
        raise ConnectionError("네트워크 끊김")
    return make_response(ANSWERS[rid])


def run_all(rows=ROWS, fn=fake_extract):
    return [eval_ext.predict_one(fn, r) for r in rows]


class ParseTest(unittest.TestCase):
    def test_parse_normal(self):
        p = eval_ext.parse_extraction_text(ext_text("NB-0392", "Windows 11", "파란 화면", "- os: 확인 필요"))
        self.assertEqual((p["asset_id_raw"], p["os_raw"], p["symptom_raw"]), ("NB-0392", "Windows 11", "파란 화면"))
        self.assertEqual(p["to_check"], "- os: 확인 필요")

    def test_missing_value_becomes_none(self):
        text = "## 추출 결과\n- asset_id: 없음\n- 증상:\n\n## 확인 필요 사항\n없음"  # os 줄 없음, 증상 값 비어 있음
        p = eval_ext.parse_extraction_text(text)
        self.assertEqual((p["asset_id_raw"], p["os_raw"], p["symptom_raw"]), (NONE, NONE, NONE))

    def test_none_with_explanation_and_markup(self):
        self.assertEqual(eval_ext.clean_value("없음 (모른다고 함)"), NONE)
        self.assertEqual(eval_ext.clean_value("`없음`"), NONE)
        self.assertEqual(eval_ext.clean_value("**Windows 11**"), "Windows 11")
        self.assertEqual(eval_ext.clean_value("없음에 가까운 증상"), "없음에 가까운 증상")  # 뒤에 글자가 붙으면 값

    def test_unparsable(self):
        for text in ("그냥 서술형 답변", "## 추출 결과\n값을 못 찾았습니다\n", "## 추출 근거\n- asset_id: x"):
            with self.assertRaises(eval_ext.ExtractParseError, msg=text):
                eval_ext.parse_extraction_text(text)


class NormalizeTest(unittest.TestCase):
    def test_asset_id(self):
        cases = [
            ("NB-0392", "NB-0392"),
            ("자산번호 nb-0392 입니다", "NB-0392"),  # 첫 일치를 대문자로
            ("SRV-0058, PC-2210", "SRV-0058"),  # 첫 일치만
            ("노트북", NONE),
            ("N-12", NONE),  # 글자 2~4개, 숫자 3~5개 규칙 불일치
            ("NB-12", NONE),
            ("ABCDE-12345", "BCDE-12345"),  # 정규식은 부분 일치라 BCDE-12345 가 첫 일치
            (NONE, NONE),
        ]
        for raw, expected in cases:
            self.assertEqual(eval_ext.normalize_asset_id(raw), expected, raw)

    def test_os_normalize(self):
        self.assertEqual(eval_ext.normalize_os("Windows 11 (22H2)"), "windows11")  # 괄호 안 제거, 공백 제거, 소문자
        self.assertEqual(eval_ext.normalize_os("macOS  14（Sonoma）"), "macos14")

    def test_os_match_examples(self):
        cases = [
            ("macOS 14", "macOS 14 Sonoma", True),   # 남은 "sonoma" 에 숫자 없음
            ("Windows", "Windows 11", False),         # 남은 "11" 에 숫자 있음
            ("Windows 11", "Windows 11", True),
            ("Windows 11", "windows11", True),         # 공백/대소문자 무시
            ("Windows 11", "Windows 11 (22H2)", True),  # 괄호 안 내용 제거
            ("Windows 11", "Windows 10", False),
            ("Windows 11", "Windows", False),         # 예측이 정답보다 짧음
            ("Ubuntu 22.04", "Ubuntu 22.04.3 LTS", False),  # 남은 ".3lts" 에 숫자 있음
            ("Ubuntu 22.04", "Ubuntu 22.04 LTS", True),
            ("Windows 1", "Windows 11", False),        # 남은 "1"
            (NONE, NONE, True),                         # 둘 다 없음
            (NONE, "Windows 11", False),
            ("Windows 11", NONE, False),
        ]
        for gold, pred, expected in cases:
            self.assertEqual(eval_ext.os_match(gold, pred), expected, f"{gold!r} vs {pred!r}")

    def test_keyword_hits(self):
        groups = [["파란 화면", "블루스크린"], ["재시작", "재부팅"], ["VPN"]]
        # 공백 제거 + 소문자: "파 란화면" 도 "파란 화면" 에 적중, "vpn" 도 "VPN" 에 적중
        self.assertEqual(eval_ext.keyword_hits(groups, "파 란화면이 뜨고 vpn 불가"), [True, False, True])
        self.assertEqual(eval_ext.keyword_hits(groups, ""), [False, False, False])


class StateTest(unittest.TestCase):
    def test_field_state(self):
        eq = lambda g, p: g == p  # noqa: E731
        cases = [  # (정답, 예측, 기대 상태)
            ("NB-1", "NB-1", "정답 값"), ("NB-1", "NB-2", "다른 값"), ("NB-1", NONE, "없음"),
            ("NB-1", "오류", "오류"), (NONE, NONE, "없음"), (NONE, "NB-2", "다른 값"), (NONE, "오류", "오류"),
        ]
        for gold, pred, expected in cases:
            self.assertEqual(eval_ext.field_state(gold, pred, eq), expected, f"{gold} {pred}")

    def test_field_correct(self):
        self.assertTrue(eval_ext.field_correct(True, "정답 값"))
        self.assertFalse(eval_ext.field_correct(True, "없음"))
        self.assertTrue(eval_ext.field_correct(False, "없음"))  # 정답도 없음이면 맞음
        self.assertFalse(eval_ext.field_correct(False, "다른 값"))
        self.assertFalse(eval_ext.field_correct(False, "오류"))


class MetricsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = run_all()
        cls.m = eval_ext.compute_metrics(cls.results)

    def test_states(self):
        by_id = {r["id"]: r["states"] for r in self.results}
        self.assertEqual(by_id["E1"], {"asset_id": "정답 값", "os": "정답 값", "symptom_presence": "있음"})
        self.assertEqual(by_id["E2"]["asset_id"], "다른 값")
        self.assertEqual(by_id["E2"]["os"], "정답 값")  # macOS 14 Sonoma
        self.assertEqual(by_id["E5"]["os"], "다른 값")  # Windows 11 vs Windows
        self.assertEqual(by_id["E6"], {"asset_id": "오류", "os": "오류", "symptom_presence": "오류"})

    def test_field_metrics(self):
        f = self.m["fields"]
        self.assertEqual((f["asset_id"]["tp"], f["asset_id"]["fp"], f["asset_id"]["fn"]), (2, 2, 2))
        self.assertAlmostEqual(f["asset_id"]["accuracy"], 0.5)
        self.assertAlmostEqual(f["asset_id"]["precision"], 0.5)
        self.assertAlmostEqual(f["asset_id"]["recall"], 0.5)
        self.assertAlmostEqual(f["asset_id"]["f1"], 0.5)
        self.assertEqual((f["os"]["tp"], f["os"]["fp"], f["os"]["fn"]), (2, 2, 3))
        self.assertAlmostEqual(f["os"]["accuracy"], 2 / 6)
        self.assertAlmostEqual(f["os"]["precision"], 0.5)
        self.assertAlmostEqual(f["os"]["recall"], 0.4)
        self.assertAlmostEqual(f["os"]["f1"], 4 / 9)
        s = f["symptom_presence"]
        self.assertEqual((s["tp"], s["fp"], s["fn"]), (3, 0, 2))
        self.assertAlmostEqual(s["accuracy"], 4 / 6)
        self.assertAlmostEqual(s["precision"], 1.0)
        self.assertAlmostEqual(s["recall"], 0.6)
        self.assertAlmostEqual(s["f1"], 0.75)

    def test_aggregates(self):
        m = self.m
        self.assertEqual((m["n"], m["n_errors"]), (6, 1))
        self.assertAlmostEqual(m["macro_f1"], 61 / 108)
        self.assertAlmostEqual(m["item_exact_acc"], 1 / 6)
        self.assertAlmostEqual(m["symptom_kw_recall"], 0.5)
        self.assertAlmostEqual(m["hallucination_rate"], 2 / 3)
        self.assertAlmostEqual(m["acc_by_difficulty"]["easy"], 0.5)
        self.assertEqual(m["acc_by_difficulty"]["medium"], 0.0)
        self.assertEqual(m["acc_by_difficulty"]["hard"], 0.0)

    def test_keyword_recall_per_item(self):
        by_id = {r["id"]: r for r in self.results}
        self.assertEqual(by_id["E1"]["kw_recall"], 1.0)
        self.assertEqual(by_id["E2"]["kw_recall"], 0.5)
        self.assertEqual(by_id["E2"]["kw_hit_groups"], [True, False])
        self.assertEqual(by_id["E5"]["kw_recall"], 0.0)  # 예측 증상이 없음이면 "없음" 글자와 비교하지 않는다
        self.assertEqual(by_id["E6"]["kw_recall"], 0.0)  # 오류도 분모에 포함
        self.assertIsNone(by_id["E4"]["kw_recall"])  # 정답 증상이 없는 문항은 제외

    def test_confusion_rows(self):
        rows = eval_ext.confusion_rows(self.results)
        self.assertEqual(rows[0], ["field", "정답", "정답 값", "다른 값", "있음", "없음", "오류", "합계"])
        self.assertEqual(rows[1:], [
            ["asset_id", "값 있음", 2, 1, "", 0, 1, 4],   # E1,E5 정답 값 / E2 다른 값 / E6 오류
            ["asset_id", "없음", 0, 1, "", 1, 0, 2],      # E3 없음 / E4 다른 값
            ["os", "값 있음", 2, 1, "", 1, 1, 5],         # E1,E2 / E5 다른 값 / E3 없음 / E6 오류
            ["os", "없음", 0, 1, "", 0, 0, 1],            # E4 다른 값
            ["증상", "있음", "", "", 3, 1, 1, 5],          # E1,E2,E3 있음 / E5 없음 / E6 오류
            ["증상", "없음", "", "", 0, 1, 0, 1],          # E4 없음
        ])

    def test_zero_denominators(self):
        # 정답이 모두 값이고 정답 증상도 모두 있음 -> 환각 기회 0 이면 빈 칸(None), 증상 정답이 없으면 kw 도 None
        rows = [make_row("Z1", "NB-0001", "Windows 11", False, [], "easy")]
        res = [eval_ext.predict_one(lambda q, c, b: make_response(ext_text(NONE, NONE, NONE)), rows[0])]
        m = eval_ext.compute_metrics(res)
        self.assertIsNone(m["hallucination_rate"])
        self.assertIsNone(m["symptom_kw_recall"])
        self.assertEqual(m["fields"]["asset_id"]["precision"], 0.0)  # 예측 값 0개 -> 0 처리
        self.assertEqual(m["fields"]["asset_id"]["f1"], 0.0)
        self.assertEqual(m["fields"]["symptom_presence"]["recall"], 0.0)  # 정답 있음 0개 -> 0 처리
        self.assertIsNone(m["acc_by_difficulty"]["hard"])


class PredictOneTest(unittest.TestCase):
    ROW = ROWS[0]

    def test_normal_and_upstream_args(self):
        calls = []

        def fn(q, c, b):
            calls.append((q, c, b))
            return make_response(ANSWERS["E1"])

        r = eval_ext.predict_one(fn, self.ROW)
        self.assertEqual(calls, [("문의 E1", "장애", "근거 E1")])
        self.assertIsNone(r["error"])
        self.assertEqual(r["pred"]["asset_id"], "NB-0001")
        self.assertEqual(r["to_check"], "없음")
        self.assertEqual((r["input_tokens"], r["cache_write_tokens"]), (10, 3))

    def test_blank_category_is_passed_as_empty(self):
        calls = []
        row = make_row("B1", NONE, NONE, False, [], "easy", category="빈값")
        eval_ext.predict_one(lambda q, c, b: calls.append(c) or make_response(ext_text(NONE, NONE, NONE)), row)
        self.assertEqual(calls, [""])

    def test_refusal_exception_and_unparsable_are_errors(self):
        r = eval_ext.predict_one(lambda q, c, b: make_response("", stop_reason="refusal"), self.ROW)
        self.assertIn("refusal", r["error"])

        def boom(q, c, b):
            raise RuntimeError("장애 sk-ant-SECRET999")

        r2 = eval_ext.predict_one(boom, self.ROW)
        self.assertIn("RuntimeError", r2["error"])
        self.assertNotIn("SECRET999", r2["error"])
        r3 = eval_ext.predict_one(lambda q, c, b: make_response("서술형 답변"), self.ROW)
        self.assertIn("파싱 불가", r3["error"])
        self.assertEqual(r3["raw_excerpt"], "서술형 답변")
        for r_ in (r, r2, r3):
            self.assertEqual(r_["pred"]["asset_id"], "오류")  # 값이 아닌 오류
            self.assertFalse(r_["correct"]["item"])
            self.assertEqual(r_["states"]["asset_id"], "오류")  # FP 로 세지 않음(상태가 오류), 정답이 값이므로 FN
        m = eval_ext.compute_metrics([r, r2, r3])
        self.assertEqual(m["n_errors"], 3)
        self.assertEqual(m["fields"]["asset_id"]["fp"], 0)
        self.assertEqual(m["fields"]["asset_id"]["fn"], 3)

    def test_error_on_none_gold_is_also_wrong(self):
        row = make_row("B2", NONE, NONE, False, [], "easy")
        r = eval_ext.predict_one(lambda q, c, b: make_response("", stop_reason="refusal"), row)
        self.assertEqual(r["correct"], {"asset_id": False, "os": False, "symptom_presence": False, "item": False})


class ValidationTest(unittest.TestCase):
    def test_valid_rows(self):
        self.assertEqual(eval_ext.validate_rows(ROWS), [])

    def test_problems_detected(self):
        bad = [
            make_row("V1", "NB-1", "Windows", True, [["a"]], "easy"),             # asset 형식
            make_row("V2", NONE, "", True, [["a"]], "easy"),                      # os 비어 있음
            make_row("V3", NONE, NONE, True, [], "easy"),                         # 증상 있는데 키워드 없음
            make_row("V4", NONE, NONE, False, [[]], "easy"),                      # 빈 그룹
            make_row("V5", NONE, NONE, False, [], "easy", category="모름"),        # 분류
            dict(make_row("V6", NONE, NONE, False, [], "easy"), symptom_present="예"),  # bool 아님
        ]
        errs = eval_ext.validate_rows(bad)
        for rid in ("V1", "V2", "V3", "V4", "V5", "V6"):
            self.assertTrue(any(e.startswith(rid + ":") for e in errs), rid)


# ---------------------------------------------------------------------------
# 전체 흐름 (임시 폴더, 가짜 추출기 주입)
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
        self.data = self.dir / "ext.jsonl"
        self.results = self.dir / "results"
        write_data(self.data)

    def run_main(self, extra, fn=fake_extract, now=FIXED_NOW, model=None):
        argv = ["--data", str(self.data), "--results-dir", str(self.results), "--workers", "3"] + extra
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
            code = eval_ext.main(argv, extract_fn=fn, now=now, model=model)
        return code, out.getvalue()

    def read_runs(self):
        with open(self.results / "ext_runs.csv", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_full_flow(self):
        code, out = self.run_main(["--change", "테스트, \"실험\"", "--name", "n1"])
        self.assertEqual(code, 0)
        (run,) = self.read_runs()
        self.assertEqual(list(run), eval_ext.COLUMNS)
        self.assertEqual((run["task"], run["name"], run["model"]), ("extraction", "n1", MODEL))
        self.assertEqual(run["change"], "테스트, \"실험\"")
        self.assertEqual((run["n"], run["n_errors"]), ("6", "1"))
        self.assertEqual(run["acc_asset_id"], "0.5")
        self.assertEqual(run["f1_os"], str(round(4 / 9, 4)))
        self.assertEqual(run["recall_symptom_presence"], "0.6")
        self.assertEqual(run["macro_f1"], str(round(61 / 108, 4)))
        self.assertEqual(run["item_exact_acc"], str(round(1 / 6, 4)))
        self.assertEqual(run["symptom_kw_recall"], "0.5")
        self.assertEqual(run["hallucination_rate"], str(round(2 / 3, 4)))
        self.assertEqual((run["acc_easy"], run["acc_medium"], run["acc_hard"]), ("0.5", "0.0", "0.0"))
        self.assertEqual(run["run_id"], f"20260506-070809-{run['prompt_sha'][:6]}")
        self.assertEqual(run["data_sha"], eval_ext.sha12(self.data.read_bytes()))
        # 속도/비용: 문항당 input 10, output 5, cache_read 2, cache_write 3 (예외 문항은 토큰 0)
        #   5문항 합 input 50, output 25, cache_read 10, cache_write 15
        #   비용 = (50*0.10 + 25*0.50 + 10*0.01 + 15*0.125) / 1e6 = (5 + 12.5 + 0.1 + 1.875) / 1e6 = 19.475e-6
        self.assertEqual((run["input_tokens"], run["output_tokens"]), ("50", "25"))
        self.assertEqual((run["cache_read_tokens"], run["cache_write_tokens"]), ("10", "15"))
        self.assertEqual(run["cost_usd"], "0.000019")
        self.assertEqual(run["pricing"], "claude-haiku-5-5@2026-11-21")
        self.assertNotEqual(run["wall_sec"], "")
        self.assertNotEqual(run["latency_p95_sec"], "")

        conf = self.results / run["confusion_file"]
        with open(conf, encoding="utf-8-sig", newline="") as f:
            conf_rows = list(csv.reader(f))
        self.assertEqual(conf_rows[0], eval_ext.CONFUSION_HEADER)
        self.assertEqual(len(conf_rows), 7)
        self.assertEqual(self.read_bytes(conf)[:3], b"\xef\xbb\xbf")
        with open(self.results / run["predictions_file"], encoding="utf-8") as f:
            preds = [json.loads(line) for line in f]
        self.assertEqual([p["id"] for p in preds], ["E1", "E2", "E3", "E4", "E5", "E6"])
        by_id = {p["id"]: p for p in preds}
        self.assertEqual(by_id["E2"]["pred"]["os_raw"], "macOS 14 Sonoma")
        self.assertEqual(by_id["E2"]["pred"]["asset_id"], "MB-0002")
        self.assertEqual(by_id["E2"]["kw_hit_groups"], [True, False])
        self.assertEqual(by_id["E2"]["correct"], {"asset_id": False, "os": True, "symptom_presence": True, "item": False})
        self.assertEqual(by_id["E1"]["to_check"], "없음")
        self.assertIn("ConnectionError", by_id["E6"]["error"])
        self.assertEqual(by_id["E1"]["cost_usd"], round(3.895e-6, 10))
        for key in ("gold", "upstream", "latency_sec", "input_tokens", "cost_usd", "error"):
            self.assertIn(key, by_id["E1"])
        self.assertIn("hallucination_rate", out)
        self.assertIn("[속도와 비용]", out)
        self.assertIn("p95", out)
        self.assertIn("E4: 틀린 필드 asset_id, os", out)

    @staticmethod
    def read_bytes(path):
        return Path(path).read_bytes()

    def test_two_runs_append(self):
        self.run_main(["--change", "a"])
        self.run_main(["--change", "b"])  # 같은 시각 -> run_id 충돌
        runs = self.read_runs()
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[1]["run_id"], runs[0]["run_id"] + "-2")
        self.assertEqual((self.results / "ext_runs.csv").read_text(encoding="utf-8-sig").count("run_id,date"), 1)

    def test_limit_and_ids(self):
        self.run_main(["--change", "x", "--ids", "E5,E1,E3", "--limit", "2"])
        self.assertEqual(self.read_runs()[0]["n"], "2")

    def test_invalid_data_exits_before_calls(self):
        write_data(self.data, ROWS + [make_row("E1", NONE, NONE, False, [], "easy")])  # id 중복
        called = []
        with self.assertRaises(SystemExit) as cm:
            self.run_main(["--change", "x"], fn=lambda q, c, b: called.append(q))
        self.assertIn("중복", str(cm.exception))
        self.assertEqual(called, [])
        self.assertFalse(self.results.exists())

    def test_unknown_model_exits_before_calls(self):
        called = []
        with self.assertRaises(SystemExit) as cm:
            self.run_main(["--change", "x"], fn=lambda q, c, b: called.append(q), model="no-such-model")
        self.assertIn("no-such-model", str(cm.exception))
        self.assertEqual(called, [])

    def test_bad_existing_csv_exits_without_calls(self):
        self.results.mkdir()
        bad = self.results / "ext_runs.csv"
        bad.write_text("a,b\n1,2\n", encoding="utf-8")
        called = []
        with self.assertRaises(SystemExit):
            self.run_main(["--change", "x"], fn=lambda q, c, b: called.append(q))
        self.assertEqual(called, [])
        self.assertEqual(bad.read_text(encoding="utf-8"), "a,b\n1,2\n")

    def test_change_required_and_history(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                eval_ext.main(["--results-dir", str(self.results)], extract_fn=fake_extract)
        self.assertEqual(cm.exception.code, 2)
        self.run_main(["--change", "기록 확인용"])
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(eval_ext.main(["--history", "--results-dir", str(self.results)]), 0)
        self.assertIn("기록 확인용", out.getvalue())
        self.assertEqual(len(self.read_runs()), 1)

    def test_missing_version_module(self):
        with self.assertRaises(SystemExit) as cm:
            self.run_main(["--change", "x", "--version", "v999"])
        self.assertIn("llm_extract_v999", str(cm.exception))


if __name__ == "__main__":
    unittest.main()
