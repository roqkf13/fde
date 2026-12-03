"""eval_cls.py 단위 테스트 (API 호출 없음).

실행: .venv/bin/python -m unittest evals.test_eval_cls -v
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
from unittest import mock

# evals 가 패키지가 아니어도 import 되도록 이 파일이 있는 폴더를 경로에 추가
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_cls  # noqa: E402

LABELS = eval_cls.LABELS
MODEL = "claude-haiku-5-5"  # 비용 계산에는 단가표에 등록된 모델이 필요하다


# ---------------------------------------------------------------------------
# 손으로 계산한 예 (10문항)
#
#  번호  정답    예측    난이도
#   1    장애    장애    easy
#   2    장애    장애    easy
#   3    장애    권한    easy
#   4    권한    권한    easy
#   5    권한    오류    medium
#   6    사용법  사용법  medium
#   7    사용법  장애    medium
#   8    기타    기타    medium
#   9    빈값    빈값    easy
#  10    빈값    빈값    easy
#
# 맞힌 것: 1, 2, 4, 6, 8, 9, 10 = 7개 -> accuracy = 7/10 = 0.7 (오류 1개도 오답, 분모 10)
# 예측 개수: 장애 3(1,2,7) / 권한 2(3,4) / 사용법 1(6) / 기타 1(8) / 빈값 2(9,10) / 오류 1(5)
# 정답 개수(support): 장애 3 / 권한 2 / 사용법 2 / 기타 1 / 빈값 2
#
# 라벨별 (TP, 예측 수, 정답 수) -> P, R, F1
#   장애  : TP 2, 예측 3, 정답 3 -> P 2/3, R 2/3, F1 2/3
#   권한  : TP 1, 예측 2, 정답 2 -> P 1/2, R 1/2, F1 1/2
#   사용법: TP 1, 예측 1, 정답 2 -> P 1,   R 1/2, F1 2*1*0.5/1.5 = 2/3
#   기타  : TP 1, 예측 1, 정답 1 -> P 1,   R 1,   F1 1
#   빈값  : TP 2, 예측 2, 정답 2 -> P 1,   R 1,   F1 1
#
# macro_f1    = (2/3 + 1/2 + 2/3 + 1 + 1) / 5 = (23/6) / 5 = 23/30 = 0.7667
# weighted_f1 = (2/3*3 + 1/2*2 + 2/3*2 + 1*1 + 1*2) / 10
#             = (2 + 1 + 4/3 + 1 + 2) / 10 = (22/3) / 10 = 11/15 = 0.7333
#
# 난이도별 accuracy: easy는 1,2,3,4,9,10 중 5개 정답 = 5/6, medium은 5,6,7,8 중 2개 = 2/4,
#                   hard 문항은 없음 -> None(CSV에서는 빈 칸)
#
# 혼동 행렬 (열: 장애 권한 사용법 기타 빈값 오류 / 합계)
#   장애  : 2 1 0 0 0 0 / 3
#   권한  : 0 1 0 0 0 1 / 2
#   사용법: 1 0 1 0 0 0 / 2
#   기타  : 0 0 0 1 0 0 / 1
#   빈값  : 0 0 0 0 2 0 / 2
# ---------------------------------------------------------------------------
GOLDS = ["장애", "장애", "장애", "권한", "권한", "사용법", "사용법", "기타", "빈값", "빈값"]
PREDS = ["장애", "장애", "권한", "권한", "오류", "사용법", "장애", "기타", "빈값", "빈값"]
DIFFS = ["easy", "easy", "easy", "easy", "medium", "medium", "medium", "medium", "easy", "easy"]


class MetricsTest(unittest.TestCase):
    def test_hand_computed_example(self):
        m = eval_cls.compute_metrics(GOLDS, PREDS, DIFFS)
        self.assertEqual(m["n"], 10)
        self.assertEqual(m["n_errors"], 1)
        self.assertAlmostEqual(m["accuracy"], 0.7)
        expected = {  # 라벨: (precision, recall, f1, support)
            "장애": (2 / 3, 2 / 3, 2 / 3, 3),
            "권한": (0.5, 0.5, 0.5, 2),
            "사용법": (1.0, 0.5, 2 / 3, 2),
            "기타": (1.0, 1.0, 1.0, 1),
            "빈값": (1.0, 1.0, 1.0, 2),
        }
        for label, (p, r, f1, s) in expected.items():
            got = m["per_label"][label]
            self.assertAlmostEqual(got["precision"], p, msg=label)
            self.assertAlmostEqual(got["recall"], r, msg=label)
            self.assertAlmostEqual(got["f1"], f1, msg=label)
            self.assertEqual(got["support"], s, msg=label)
        self.assertAlmostEqual(m["macro_f1"], 23 / 30)
        self.assertAlmostEqual(m["weighted_f1"], 11 / 15)

    def test_difficulty_accuracy_blank_when_missing(self):
        m = eval_cls.compute_metrics(GOLDS, PREDS, DIFFS)
        self.assertAlmostEqual(m["acc_by_difficulty"]["easy"], 5 / 6)
        self.assertAlmostEqual(m["acc_by_difficulty"]["medium"], 0.5)
        self.assertIsNone(m["acc_by_difficulty"]["hard"])  # hard 문항 없음
        row = self._row_for(m)
        self.assertEqual(row["acc_hard"], "")  # CSV에서는 빈 칸
        self.assertEqual(row["acc_easy"], round(5 / 6, 4))

    def _row_for(self, metrics):
        results = [{"latency_sec": 1.0, "input_tokens": 1, "output_tokens": 1,
                    "cache_read_tokens": 0, "cache_write_tokens": 0}]
        return eval_cls.build_run_row(
            run_id="r", now=datetime(2026, 1, 1), name="", change="c", model=MODEL,
            prompt_sha="p", data_file="d", data_sha="s", metrics=metrics, results=results,
            confusion_file="c", predictions_file="p",
        )

    def test_error_prediction_counts_as_wrong(self):
        # 오류 예측은 오답이며 분모에 포함: 2문항 중 1개 정답 -> 0.5
        m = eval_cls.compute_metrics(["장애", "권한"], ["장애", "오류"])
        self.assertAlmostEqual(m["accuracy"], 0.5)
        self.assertEqual(m["n_errors"], 1)
        self.assertEqual(m["per_label"]["권한"]["recall"], 0.0)  # 못 맞힘
        self.assertEqual(m["per_label"]["권한"]["precision"], 0.0)  # 예측 0개 -> 0 처리

    def test_zero_support_and_zero_denominator(self):
        # golds: 장애 2, 사용법 1 / preds: 장애, 권한, 사용법
        #   장애  : TP 1, 예측 1, 정답 2 -> P 1, R 1/2, F1 2/3
        #   사용법: TP 1, 예측 1, 정답 1 -> F1 1
        #   권한  : 정답 0, 예측 1 -> P 0/1 = 0, R 분모 0 -> 0, F1 0
        #   기타, 빈값: 예측 0, 정답 0 -> 모두 0
        # macro(5개 평균, 정답 없는 라벨 포함) = (2/3 + 1) / 5 = 1/3
        # weighted = (2/3*2 + 1*1) / 3 = 7/9
        m = eval_cls.compute_metrics(["장애", "장애", "사용법"], ["장애", "권한", "사용법"])
        for label in ("권한", "기타", "빈값"):
            self.assertEqual(m["per_label"][label]["recall"], 0.0)
            self.assertEqual(m["per_label"][label]["f1"], 0.0)
            self.assertEqual(m["per_label"][label]["support"], 0)
        self.assertEqual(m["per_label"]["기타"]["precision"], 0.0)
        self.assertAlmostEqual(m["macro_f1"], 1 / 3)
        self.assertAlmostEqual(m["weighted_f1"], 7 / 9)

    def test_empty_input_does_not_divide_by_zero(self):
        m = eval_cls.compute_metrics([], [])
        self.assertEqual(m["accuracy"], 0.0)
        self.assertEqual(m["weighted_f1"], 0.0)


class ConfusionTest(unittest.TestCase):
    def test_hand_computed_matrix(self):
        cm = eval_cls.confusion_matrix(GOLDS, PREDS)
        rows = eval_cls.matrix_rows(cm)
        self.assertEqual(rows[0], ["정답\\예측", "장애", "권한", "사용법", "기타", "빈값", "오류", "합계"])
        self.assertEqual(rows[1], ["장애", 2, 1, 0, 0, 0, 0, 3])
        self.assertEqual(rows[2], ["권한", 0, 1, 0, 0, 0, 1, 2])  # 오류 열에 들어감
        self.assertEqual(rows[3], ["사용법", 1, 0, 1, 0, 0, 0, 2])
        self.assertEqual(rows[4], ["기타", 0, 0, 0, 1, 0, 0, 1])
        self.assertEqual(rows[5], ["빈값", 0, 0, 0, 0, 2, 0, 2])

    def test_unknown_label_rejected(self):
        with self.assertRaises(ValueError):
            eval_cls.confusion_matrix(["장애"], ["모름"])


def make_response(text, stop_reason="end_turn"):
    """가짜 API 응답 객체."""
    return SimpleNamespace(
        stop_reason=stop_reason,
        content=[SimpleNamespace(type="text", text=text)],
        usage=SimpleNamespace(input_tokens=10, output_tokens=5,
                              cache_read_input_tokens=2, cache_creation_input_tokens=3),
    )


def cls_text(category):
    return f"## 최종 분류\n분류: {category}\n\n## 판단 근거\n근거 {category}\n\n## 문의자 안내\n안내\n"


class PredictOneTest(unittest.TestCase):
    ROW = {"id": "X-1", "question": "질문"}

    def test_normal(self):
        r = eval_cls.predict_one(lambda q: make_response(cls_text("권한")), self.ROW)
        self.assertEqual(r["pred"], "권한")
        self.assertEqual(r["basis"], "근거 권한")
        self.assertEqual((r["input_tokens"], r["output_tokens"]), (10, 5))
        self.assertEqual((r["cache_read_tokens"], r["cache_write_tokens"]), (2, 3))
        self.assertIsNone(r["error"])

    def test_empty_category_becomes_blank_label(self):
        r = eval_cls.predict_one(lambda q: make_response(cls_text("")), self.ROW)
        self.assertEqual(r["pred"], "빈값")  # 빈 문자열 -> "빈값"

    def test_invalid_category_becomes_blank_label(self):
        # parse_classification 이 허용 값이 아니면 빈 문자열을 돌려주므로 역시 "빈값"
        r = eval_cls.predict_one(lambda q: make_response(cls_text("모름")), self.ROW)
        self.assertEqual(r["pred"], "빈값")

    def test_refusal_is_error(self):
        r = eval_cls.predict_one(lambda q: make_response("", stop_reason="refusal"), self.ROW)
        self.assertEqual(r["pred"], "오류")
        self.assertIn("refusal", r["error"])

    def test_exception_is_error_and_key_is_redacted(self):
        def boom(q):
            raise RuntimeError("연결 실패 key=sk-ant-SECRET123 / FAKEKEYVALUE")

        with mock.patch.dict(os.environ, {"CLAUDE_API_KEY": "FAKEKEYVALUE"}):
            r = eval_cls.predict_one(boom, self.ROW)
        self.assertEqual(r["pred"], "오류")
        self.assertIn("RuntimeError", r["error"])
        self.assertNotIn("SECRET123", r["error"])
        self.assertNotIn("FAKEKEYVALUE", r["error"])


def fake_row(**overrides):
    """CSV 테스트용 한 줄(dict). 모든 컬럼을 채운다."""
    row = {c: "" for c in eval_cls.COLUMNS}
    row.update(run_id="20260101-000000-abcdef", date="2026-01-01", task="classification",
               change="변경", n=1)
    row.update(overrides)
    return row


class CsvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "sub" / "cls_runs.csv"

    def read(self):
        with open(self.path, encoding="utf-8-sig", newline="") as f:
            return list(csv.reader(f))

    def test_first_write_creates_header_with_bom(self):
        eval_cls.append_run_row(self.path, fake_row())
        self.assertEqual(self.path.read_bytes()[:3], b"\xef\xbb\xbf")  # BOM
        rows = self.read()
        self.assertEqual(rows[0], eval_cls.COLUMNS)
        self.assertEqual(len(rows), 2)

    def test_second_write_appends_without_duplicate_header(self):
        eval_cls.append_run_row(self.path, fake_row(run_id="a"))
        eval_cls.append_run_row(self.path, fake_row(run_id="b"))
        rows = self.read()
        self.assertEqual(len(rows), 3)
        self.assertEqual([r[0] for r in rows], ["run_id", "a", "b"])
        self.assertEqual(self.path.read_bytes().count(b"\xef\xbb\xbf"), 1)  # BOM은 맨 앞 한 번만

    def test_special_characters_roundtrip(self):
        change = '프롬프트에 "빈값", 규칙 강화\n두 번째 줄, 쉼표 포함'
        name = '실험 "A", 1\r\n끝'
        eval_cls.append_run_row(self.path, fake_row(change=change, name=name))
        eval_cls.append_run_row(self.path, fake_row(run_id="b"))
        with open(self.path, encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["change"], change)
        self.assertEqual(rows[0]["name"], name)
        self.assertEqual(rows[1]["run_id"], "b")

    def test_different_header_is_rejected_and_file_untouched(self):
        self.path.parent.mkdir(parents=True)
        original = "a,b,c\n1,2,3\n".encode("utf-8")
        self.path.write_bytes(original)
        with self.assertRaises(eval_cls.CsvSchemaError):
            eval_cls.append_run_row(self.path, fake_row())
        self.assertEqual(self.path.read_bytes(), original)

    def test_run_id_collision(self):
        now = datetime(2026, 3, 4, 5, 6, 7)
        first = eval_cls.make_run_id(now, "abcdef123456")
        self.assertEqual(first, "20260304-050607-abcdef")
        second = eval_cls.make_run_id(now, "abcdef123456", {first})
        self.assertEqual(second, "20260304-050607-abcdef-2")
        third = eval_cls.make_run_id(now, "abcdef123456", {first, second})
        self.assertEqual(third, "20260304-050607-abcdef-3")


class ValidationTest(unittest.TestCase):
    def good(self, i="A-1", **kw):
        row = {"id": i, "question": "질문", "answer": "장애", "difficulty": "easy",
               "confidence": "high", "plausible": []}
        row.update(kw)
        return row

    def test_valid(self):
        self.assertEqual(eval_cls.validate_rows([self.good("A-1"), self.good("A-2", plausible=["권한"])]), [])

    def test_problems_detected(self):
        errs = eval_cls.validate_rows([
            self.good("A-1"),
            self.good("A-1"),  # id 중복
            self.good("A-3", answer="모름"),
            self.good("A-4", plausible=["없는라벨"]),
            self.good("A-5", question="   "),
        ])
        text = "\n".join(errs)
        self.assertIn("중복", text)
        self.assertIn("answer", text)
        self.assertIn("plausible", text)
        self.assertIn("question", text)
        self.assertEqual(len(errs), 4)

    def test_select_ids_then_limit(self):
        rows = [self.good(f"A-{i}") for i in range(1, 6)]
        picked = eval_cls.select_rows(rows, ids=["A-4", "A-2", "A-3"], limit=2)
        self.assertEqual([r["id"] for r in picked], ["A-2", "A-3"])  # ids 먼저, 그 뒤 앞 2개
        with self.assertRaises(ValueError):
            eval_cls.select_rows(rows, ids=["A-99"])


# 전체 흐름 테스트용 데이터: (id, question, answer, difficulty)
FLOW_DATA = [
    ("T-001", "VPN이 안 붙어요", "장애", "easy"),
    ("T-002", "공유 폴더 권한 주세요", "권한", "easy"),
    ("T-003", "화면 공유 방법이 궁금해요", "사용법", "medium"),
    ("T-004", "점심 메뉴 추천해줘", "기타", "medium"),
    ("T-005", "확인 부탁드려요", "빈값", "hard"),
    ("T-006", "메일이 안 가요", "장애", "easy"),
]
FAKE_ANSWERS = {
    "VPN이 안 붙어요": "장애",
    "공유 폴더 권한 주세요": "권한",
    "화면 공유 방법이 궁금해요": "장애",  # 일부러 틀린 예측
    "점심 메뉴 추천해줘": "기타",
    "확인 부탁드려요": "",
    "메일이 안 가요": "장애",
}
FIXED_NOW = datetime(2026, 5, 6, 7, 8, 9)


def write_data(path, data=FLOW_DATA):
    with open(path, "w", encoding="utf-8") as f:
        for i, q, a, d in data:
            f.write(json.dumps({"id": i, "question": q, "answer": a, "difficulty": d,
                                "confidence": "high", "plausible": [], "tags": [],
                                "rationale": "", "blind_label": a}, ensure_ascii=False) + "\n")


class FlowTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.data = self.dir / "data.jsonl"
        self.results = self.dir / "results"
        write_data(self.data)

    def run_main(self, extra, classify_fn, now=FIXED_NOW):
        argv = ["--data", str(self.data), "--results-dir", str(self.results), "--workers", "3"] + extra
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = eval_cls.main(argv, classify_fn=classify_fn, model=MODEL, now=now)
        return code, out.getvalue()

    @staticmethod
    def fake_ok(question):
        return make_response(cls_text(FAKE_ANSWERS[question]))

    def read_runs(self):
        with open(self.results / "cls_runs.csv", encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_full_flow_creates_three_files(self):
        code, out = self.run_main(["--change", "테스트, \"실험\""], self.fake_ok)
        self.assertEqual(code, 0)
        runs = self.read_runs()
        self.assertEqual(len(runs), 1)
        run = runs[0]
        self.assertEqual(run["change"], "테스트, \"실험\"")
        self.assertEqual(run["model"], MODEL)
        self.assertEqual(run["n"], "6")
        self.assertEqual(run["n_errors"], "0")
        self.assertEqual(run["accuracy"], str(round(5 / 6, 4)))  # 6개 중 5개 정답
        self.assertEqual(run["acc_hard"], "1.0")
        self.assertEqual(run["acc_medium"], "0.5")
        self.assertEqual(run["input_tokens"], "60")
        self.assertEqual(run["run_id"], f"20260506-070809-{run['prompt_sha'][:6]}")
        self.assertEqual(len(run["data_sha"]), 12)
        self.assertEqual(list(run.keys()), eval_cls.COLUMNS)

        conf = self.results / run["confusion_file"]
        pred = self.results / run["predictions_file"]
        self.assertTrue(conf.is_file())
        self.assertTrue(pred.is_file())
        with open(conf, encoding="utf-8-sig", newline="") as f:
            conf_rows = list(csv.reader(f))
        self.assertEqual(conf_rows[0][0], "정답\\예측")
        self.assertEqual(conf_rows[0][-2:], ["오류", "합계"])
        with open(pred, encoding="utf-8") as f:
            preds = [json.loads(line) for line in f]
        self.assertEqual([p["id"] for p in preds], sorted(p["id"] for p in preds))
        self.assertEqual(set(preds[0]), set(eval_cls.PREDICTION_FIELDS))
        by_id = {p["id"]: p for p in preds}
        self.assertEqual(by_id["T-005"]["pred"], "빈값")
        self.assertTrue(by_id["T-005"]["correct"])
        self.assertFalse(by_id["T-003"]["correct"])
        self.assertEqual(by_id["T-001"]["basis"], "근거 장애")
        self.assertIn("T-003: 사용법 -> 장애", out)  # 틀린 문항 목록
        self.assertIn("accuracy", out)

    def test_single_exception_does_not_stop_run(self):
        def flaky(question):
            if question == "메일이 안 가요":
                raise ConnectionError("네트워크 끊김")
            return self.fake_ok(question)

        code, _ = self.run_main(["--change", "예외 테스트"], flaky)
        self.assertEqual(code, 0)
        run = self.read_runs()[0]
        self.assertEqual(run["n"], "6")
        self.assertEqual(run["n_errors"], "1")
        with open(self.results / run["predictions_file"], encoding="utf-8") as f:
            by_id = {p["id"]: p for p in map(json.loads, f)}
        self.assertEqual(by_id["T-006"]["pred"], "오류")
        self.assertIn("ConnectionError", by_id["T-006"]["error"])
        self.assertIsNone(by_id["T-001"]["error"])
        # 나머지 5개는 정상 완료: 정답 T-001, 002, 004, 005 -> 4/6
        self.assertEqual(run["accuracy"], str(round(4 / 6, 4)))

    def test_two_runs_append_and_run_id_collision(self):
        self.run_main(["--change", "첫번째"], self.fake_ok)
        self.run_main(["--change", "두번째"], self.fake_ok)  # 같은 시각 -> run_id 충돌
        runs = self.read_runs()
        self.assertEqual(len(runs), 2)
        self.assertEqual(runs[1]["run_id"], runs[0]["run_id"] + "-2")
        raw = (self.results / "cls_runs.csv").read_text(encoding="utf-8-sig")
        self.assertEqual(raw.count("run_id,date"), 1)  # 헤더 한 번
        self.assertEqual(len(list((self.results / "predictions").iterdir())), 2)

    def test_limit_and_ids(self):
        self.run_main(["--change", "x", "--ids", "T-003,T-001,T-005", "--limit", "2"], self.fake_ok)
        self.assertEqual(self.read_runs()[0]["n"], "2")

    def test_invalid_data_exits_before_calling_classifier(self):
        write_data(self.data, FLOW_DATA + [("T-001", "중복 id", "장애", "easy")])
        called = []
        with self.assertRaises(SystemExit) as cm:
            self.run_main(["--change", "x"], lambda q: called.append(q))
        self.assertIn("중복", str(cm.exception))
        self.assertEqual(called, [])
        self.assertFalse(self.results.exists())

    def test_bad_existing_csv_exits_without_calls(self):
        self.results.mkdir()
        bad = self.results / "cls_runs.csv"
        bad.write_text("a,b\n1,2\n", encoding="utf-8")
        called = []
        with self.assertRaises(SystemExit):
            self.run_main(["--change", "x"], lambda q: called.append(q))
        self.assertEqual(called, [])
        self.assertEqual(bad.read_text(encoding="utf-8"), "a,b\n1,2\n")

    def test_change_is_required(self):
        with contextlib.redirect_stderr(io.StringIO()):
            with self.assertRaises(SystemExit) as cm:
                eval_cls.main(["--results-dir", str(self.results)], classify_fn=self.fake_ok)
        self.assertEqual(cm.exception.code, 2)  # argparse 오류

    def test_history_without_change(self):
        self.run_main(["--change", "기록 확인용"], self.fake_ok)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = eval_cls.main(["--history", "--results-dir", str(self.results)])
        self.assertEqual(code, 0)
        self.assertIn("기록 확인용", out.getvalue())
        self.assertIn("2026-05-06", out.getvalue())
        self.assertEqual(len(self.read_runs()), 1)  # 평가를 돌리지 않음


def old_row(run_id, **overrides):
    """구 형식(속도/비용 컬럼 이전) 한 줄."""
    row = {c: "" for c in eval_cls.OLD_COLUMNS}
    row.update(run_id=run_id, date="2026-01-01", datetime="2026-01-01T00:00:00", task="classification",
               name="old", change="예전 실험, \"인용\"", model=MODEL, prompt_sha="abcdef123456",
               data_file="evals/cls_eval.jsonl", data_sha="123456abcdef", n=5, n_errors=0,
               accuracy=0.9, macro_f1=0.8, weighted_f1=0.85, avg_latency_sec=4.0,
               input_tokens=10000, output_tokens=2000, cache_read_tokens=5000, cache_write_tokens=1000,
               confusion_file=f"confusion/{run_id}.csv", predictions_file=f"predictions/{run_id}.jsonl")
    row.update(overrides)
    return row


def write_old_csv(path, rows):
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=eval_cls.OLD_COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


class MigrationTest(unittest.TestCase):
    """구 cls_runs.csv -> 새 컬럼 마이그레이션 (임시 폴더에서만 검증한다)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.res = Path(self.tmp.name) / "results"
        (self.res / "predictions").mkdir(parents=True)
        self.csv = self.res / "cls_runs.csv"
        # R1: predictions 있음(지연 5개), R2: predictions 없음, R3: 단가표에 없는 모델
        with open(self.res / "predictions" / "R1.jsonl", "w", encoding="utf-8") as f:
            for i, lat in enumerate([1, 2, 3, 4, 10]):
                f.write(json.dumps({"id": f"C-{i}", "latency_sec": lat, "input_tokens": 1, "output_tokens": 1}) + "\n")
        write_old_csv(self.csv, [
            old_row("R1"),
            old_row("R2", n=2, input_tokens=1000, output_tokens=100, cache_read_tokens=0, cache_write_tokens=0),
            old_row("R3", model="other-model"),
        ])
        self.original = self.csv.read_bytes()

    def read_rows(self):
        with open(self.csv, encoding="utf-8-sig", newline="") as f:
            return list(csv.DictReader(f))

    def test_migrates_old_header_and_fills_new_columns(self):
        r = eval_cls.migrate_runs_csv(self.res)
        self.assertEqual((r["status"], r["rows"], r["backup_created"]), ("migrated", 3, True))
        self.assertEqual(self.csv.read_bytes()[:3], b"\xef\xbb\xbf")
        rows = self.read_rows()
        self.assertEqual(list(rows[0]), eval_cls.COLUMNS)
        r1, r2, r3 = rows
        # R1: 지연 [1,2,3,4,10] -> p50 = 3, p95 위치 k=0.95*4=3.8 -> 4 + (10-4)*0.8 = 8.8
        #   비용 = 0.002175, 5문항이므로 문항당 0.000435, 1000문항당 0.435
        self.assertEqual((r1["latency_p50_sec"], r1["latency_p95_sec"]), ("3.0000", "8.8000"))
        self.assertEqual(r1["wall_sec"], "")  # 예전에는 기록하지 않았다
        self.assertEqual(r1["avg_latency_sec"], "4.0")  # 기존 값 유지
        self.assertEqual((r1["cost_usd"], r1["cost_per_item_usd"], r1["cost_per_1k_items_usd"]),
                         ("0.002175", "0.000435", "0.4350"))
        self.assertEqual(r1["pricing"], "claude-haiku-5-5@2026-11-21")
        self.assertEqual((r1["input_tokens"], r1["cache_write_tokens"]), ("10000", "1000"))
        # 기존 값은 그대로
        self.assertEqual(r1["change"], '예전 실험, "인용"')
        self.assertEqual((r1["accuracy"], r1["confusion_file"]), ("0.9", "confusion/R1.csv"))
        # R2: predictions 없음 -> 지연 통계는 빈 칸, 비용은 토큰 합계로 계산
        #   (1000*0.10 + 100*0.50) / 1e6 = 0.00015, 문항당 0.000075, 1000문항당 0.075
        self.assertEqual((r2["latency_p50_sec"], r2["latency_p95_sec"], r2["avg_latency_sec"]), ("", "", "4.0"))
        self.assertEqual((r2["cost_usd"], r2["cost_per_item_usd"], r2["cost_per_1k_items_usd"]),
                         ("0.000150", "0.000075", "0.0750"))
        # R3: 단가가 없는 모델 -> 비용 컬럼과 pricing 은 빈 칸, 토큰은 유지
        self.assertEqual((r3["cost_usd"], r3["pricing"], r3["input_tokens"]), ("", "", "10000"))

    def test_backup_is_exact_copy_and_not_overwritten(self):
        eval_cls.migrate_runs_csv(self.res)
        backup = self.res / eval_cls.BACKUP_CSV
        self.assertEqual(eval_cls.BACKUP_CSV, "cls_runs.before-cost-columns.csv")
        self.assertEqual(backup.read_bytes(), self.original)
        # 백업이 이미 있으면 덮어쓰지 않고 건너뛴다 (마이그레이션은 계속 진행)
        write_old_csv(self.csv, [old_row("R1")])
        backup.write_text("먼저 만든 백업", encoding="utf-8")
        r = eval_cls.migrate_runs_csv(self.res)
        self.assertEqual((r["status"], r["backup_created"]), ("migrated", False))
        self.assertEqual(backup.read_text(encoding="utf-8"), "먼저 만든 백업")
        self.assertEqual(list(self.read_rows()[0]), eval_cls.COLUMNS)

    def test_second_run_is_noop(self):
        eval_cls.migrate_runs_csv(self.res)
        after = self.csv.read_bytes()
        r = eval_cls.migrate_runs_csv(self.res)
        self.assertEqual(r["status"], "latest")
        self.assertEqual(self.csv.read_bytes(), after)

    def test_unknown_header_raises_and_file_untouched(self):
        self.csv.write_text("a,b\n1,2\n", encoding="utf-8")
        with self.assertRaises(eval_cls.CsvSchemaError):
            eval_cls.migrate_runs_csv(self.res)
        self.assertEqual(self.csv.read_text(encoding="utf-8"), "a,b\n1,2\n")
        self.assertFalse((self.res / eval_cls.BACKUP_CSV).exists())

    def test_no_file(self):
        self.csv.unlink()
        self.assertEqual(eval_cls.migrate_runs_csv(self.res)["status"], "none")
        self.assertFalse(self.csv.exists())

    def run_main(self, argv, **kw):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = eval_cls.main(argv + ["--results-dir", str(self.res)], **kw)
        return code, out.getvalue(), err.getvalue()

    def test_migrate_cli(self):
        code, out, _ = self.run_main(["--migrate"])  # --change 없이도 동작, 평가는 하지 않는다
        self.assertEqual(code, 0)
        self.assertIn("마이그레이션 완료", out)
        self.assertEqual(len(self.read_rows()), 3)
        self.assertEqual(len(list((self.res / "predictions").iterdir())), 1)
        _, out2, _ = self.run_main(["--migrate"])
        self.assertIn("이미 최신", out2)

    def test_history_reads_old_format_without_modifying(self):
        code, out, _ = self.run_main(["--history"])
        self.assertEqual(code, 0)
        self.assertIn("예전 실험", out)
        self.assertEqual(self.csv.read_bytes(), self.original)  # --history 는 마이그레이션하지 않는다

    def test_evaluation_start_migrates_then_appends(self):
        data = Path(self.tmp.name) / "data.jsonl"
        write_data(data)
        calls = []

        def classify(q):
            calls.append(q)
            return make_response(cls_text("장애"))

        code, _, err = self.run_main(["--change", "마이그레이션 후 실행", "--data", str(data), "--workers", "2"],
                                     classify_fn=classify, now=FIXED_NOW)
        self.assertEqual(code, 0)
        self.assertEqual(len(calls), 6)
        self.assertIn("마이그레이션 완료", err)
        rows = self.read_rows()
        self.assertEqual([r["run_id"] for r in rows[:3]], ["R1", "R2", "R3"])
        self.assertEqual(len(rows), 4)
        self.assertEqual(list(rows[3]), eval_cls.COLUMNS)
        self.assertEqual((self.res / eval_cls.BACKUP_CSV).read_bytes(), self.original)
        self.assertNotEqual(rows[3]["wall_sec"], "")  # 새 실행은 wall_sec 가 채워진다
        self.assertEqual(rows[3]["pricing"], "claude-haiku-5-5@2026-11-21")

    def test_invalid_data_does_not_migrate(self):
        data = Path(self.tmp.name) / "bad.jsonl"
        data.write_text("not json\n", encoding="utf-8")
        with self.assertRaises(SystemExit):
            self.run_main(["--change", "x", "--data", str(data)], classify_fn=lambda q: None)
        self.assertEqual(self.csv.read_bytes(), self.original)  # 입력이 잘못되면 파일을 건드리지 않는다


class CostColumnsInFlowTest(unittest.TestCase):
    def test_cls_run_has_speed_and_cost_columns(self):
        with tempfile.TemporaryDirectory() as tmp:
            data, res = Path(tmp) / "d.jsonl", Path(tmp) / "r"
            write_data(data)
            out = io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
                eval_cls.main(["--change", "c", "--data", str(data), "--results-dir", str(res)],
                              classify_fn=lambda q: make_response(cls_text("장애")), now=FIXED_NOW)
            with open(res / "cls_runs.csv", encoding="utf-8-sig", newline="") as f:
                (run,) = list(csv.DictReader(f))
            # 6문항, 문항당 input 10, output 5, cache_read 2, cache_write 3 -> 합 60, 30, 12, 18
            #   비용 = (60*0.10 + 30*0.50 + 12*0.01 + 18*0.125) / 1e6 = (6 + 15 + 0.12 + 2.25) / 1e6 = 23.37e-6
            self.assertEqual((run["input_tokens"], run["output_tokens"]), ("60", "30"))
            self.assertEqual(run["cost_usd"], "0.000023")
            self.assertEqual(run["cost_per_item_usd"], "0.000004")  # 23.37e-6 / 6 = 3.895e-6
            self.assertEqual(run["cost_per_1k_items_usd"], "0.0039")
            self.assertNotEqual(run["wall_sec"], "")
            self.assertNotEqual(run["latency_p50_sec"], "")
            self.assertIn("[속도와 비용]", out.getvalue())
            self.assertIn("p50", out.getvalue())


class TestV1Parser(unittest.TestCase):
    """베이스라인(llm_cls.py)의 자연어 답변에서 분류를 뽑는 규칙."""

    def test_rules(self):
        cases = [
            ("이 문의는 장애로 분류됩니다. 사유...", "장애"),
            ("분류는 권한입니다. 계정...", "권한"),
            ("이 문의는 권한 문제로 분류됩니다.", "권한"),
            ("이 문의는 사용법으로 분류됩니다. 장애는 아니고", "사용법"),   # 첫 분류 표현이 우선
            ("분류는 **기타**입니다.", "기타"),
            ("이 문의는 '장애'로 분류됩니다", "장애"),
            ("이 문의는 사용법으로 분류하겠습니다.", "사용법"),
            ("정보가 부족해 판단하기 어렵습니다.", ""),                       # 분류를 밝히지 않으면 빈값
        ]
        for text, expected in cases:
            self.assertEqual(eval_cls.classify_natural_language(text), expected, text)

    def test_v1_prompt_loaded_without_running_script(self):
        prompt, model = eval_cls.load_v1()
        self.assertIn("장애, 권한, 사용법, 기타", prompt)
        self.assertEqual(model, "claude-haiku-5-5")


if __name__ == "__main__":
    unittest.main()
