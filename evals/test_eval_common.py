"""pricing.py 와 eval_common.py 단위 테스트 (API 호출 없음).

실행: .venv/bin/python -m unittest discover -s evals -p "test_*.py" -v
"""

import csv
import os
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_common  # noqa: E402
import pricing  # noqa: E402

MODEL = "claude-haiku-5-5"


class PricingTest(unittest.TestCase):
    def test_cost_hand_computed(self):
        # input 10000 x $0.10/MTok = $0.001, output 2000 x $0.50 = $0.001,
        # cache_read 5000 x $0.01 = $0.00005, cache_write 1000 x $0.125 = $0.000125
        # 합계 = 0.001 + 0.001 + 0.00005 + 0.000125 = $0.002175
        self.assertAlmostEqual(pricing.cost_usd(10000, 2000, 5000, 1000, MODEL), 0.002175, places=9)

    def test_cost_each_component_and_none_as_zero(self):
        self.assertAlmostEqual(pricing.cost_usd(1_000_000, 0, 0, 0, MODEL), 0.10)
        self.assertAlmostEqual(pricing.cost_usd(0, 1_000_000, 0, 0, MODEL), 0.50)
        self.assertAlmostEqual(pricing.cost_usd(0, 0, 1_000_000, 0, MODEL), 0.01)  # 가정: 입력의 0.1배
        self.assertAlmostEqual(pricing.cost_usd(0, 0, 0, 1_000_000, MODEL), 0.125)  # 가정: 입력의 1.25배
        self.assertEqual(pricing.cost_usd(None, None, None, None, MODEL), 0)

    def test_unknown_model_is_clear_error(self):
        with self.assertRaises(pricing.UnknownModelError) as cm:
            pricing.cost_usd(1, 1, 0, 0, "claude-unknown-9")
        self.assertIn("claude-unknown-9", str(cm.exception))
        with self.assertRaises(pricing.UnknownModelError):
            pricing.pricing_label("claude-unknown-9")

    def test_pricing_label(self):
        self.assertEqual(pricing.pricing_label(MODEL), "claude-haiku-5-5@2026-11-21")

    def test_percentile_linear_interpolation(self):
        # [1,2,3,4,5]: p50 위치 k=(5-1)*0.5=2 -> v[2]=3 / p95 위치 k=3.8 -> 4 + (5-4)*0.8 = 4.8
        v = [5, 1, 3, 2, 4]  # 정렬되지 않은 입력
        self.assertAlmostEqual(pricing.percentile(v, 50), 3)
        self.assertAlmostEqual(pricing.percentile(v, 95), 4.8)
        # [10,20]: p50 위치 0.5 -> 15 / p95 위치 0.95 -> 10 + 10*0.95 = 19.5
        self.assertAlmostEqual(pricing.percentile([10, 20], 50), 15)
        self.assertAlmostEqual(pricing.percentile([10, 20], 95), 19.5)
        self.assertEqual(pricing.percentile([7], 95), 7)  # 한 개면 그 값
        self.assertAlmostEqual(pricing.percentile([1, 2, 3], 0), 1)
        self.assertAlmostEqual(pricing.percentile([1, 2, 3], 100), 3)

    def test_latency_stats(self):
        s = pricing.latency_stats([1, 2, 3, 4, 5])
        self.assertAlmostEqual(s["avg"], 3)  # 15/5
        self.assertAlmostEqual(s["p50"], 3)
        self.assertAlmostEqual(s["p95"], 4.8)
        self.assertIsNone(pricing.latency_stats([]))


def result(latency, i=0, o=0, cr=0, cw=0):
    return {"latency_sec": latency, "input_tokens": i, "output_tokens": o,
            "cache_read_tokens": cr, "cache_write_tokens": cw}


class SpeedCostTest(unittest.TestCase):
    def test_columns_hand_computed(self):
        # 3문항 토큰 합: input 10000, output 2000, cache_read 5000, cache_write 1000 -> 비용 $0.002175
        # 문항당 = 0.002175 / 3 = 0.000725, 1000문항당 = 0.725
        # 지연 [1, 2, 6]: avg 3, p50 = 2, p95 위치 k=1.9 -> 2 + (6-2)*0.9 = 5.6
        results = [result(1.0, 4000, 500, 2000, 0), result(2.0, 3000, 1000, 3000, 1000), result(6.0, 3000, 500, 0, 0)]
        c = eval_common.speed_cost_columns(results, 12.5, MODEL)
        self.assertEqual(list(c), eval_common.SPEED_COST_COLUMNS)
        self.assertEqual(c["wall_sec"], "12.50")
        self.assertEqual(c["avg_latency_sec"], 3.0)
        self.assertEqual(c["latency_p50_sec"], "2.0000")
        self.assertEqual(c["latency_p95_sec"], "5.6000")
        self.assertEqual((c["input_tokens"], c["output_tokens"]), (10000, 2000))
        self.assertEqual((c["cache_read_tokens"], c["cache_write_tokens"]), (5000, 1000))
        self.assertEqual(c["cost_usd"], "0.002175")
        self.assertEqual(c["cost_per_item_usd"], "0.000725")
        self.assertEqual(c["cost_per_1k_items_usd"], "0.7250")
        self.assertEqual(c["pricing"], "claude-haiku-5-5@2026-11-21")

    def test_no_wall_sec_is_blank_and_small_numbers_not_scientific(self):
        c = eval_common.speed_cost_columns([result(0.00003, 1, 1)], None, MODEL)
        self.assertEqual(c["wall_sec"], "")
        self.assertEqual(c["latency_p50_sec"], "0.0000")  # 1e-05 같은 지수 표기가 아님
        self.assertNotIn("e", c["cost_usd"])

    def test_unknown_model_raises(self):
        with self.assertRaises(pricing.UnknownModelError):
            eval_common.speed_cost_columns([result(1.0)], 1.0, "nope")


COLS = ["run_id", "change", "n"]


class RunsCsvTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "sub" / "x_runs.csv"

    def read(self):
        with open(self.path, encoding="utf-8-sig", newline="") as f:
            return list(csv.reader(f))

    def test_first_write_creates_bom_and_header(self):
        eval_common.append_run_row(self.path, {"run_id": "a", "change": "c", "n": 1}, COLS)
        self.assertEqual(self.path.read_bytes()[:3], b"\xef\xbb\xbf")
        self.assertEqual(self.read(), [COLS, ["a", "c", "1"]])

    def test_append_keeps_single_header_and_bom(self):
        eval_common.append_run_row(self.path, {"run_id": "a", "change": "c", "n": 1}, COLS)
        eval_common.append_run_row(self.path, {"run_id": "b", "change": "d", "n": 2}, COLS)
        self.assertEqual([r[0] for r in self.read()], ["run_id", "a", "b"])
        self.assertEqual(self.path.read_bytes().count(b"\xef\xbb\xbf"), 1)

    def test_truncated_last_line_gets_newline(self):
        eval_common.append_run_row(self.path, {"run_id": "a", "change": "c", "n": 1}, COLS)
        with open(self.path, "ab") as f:  # 마지막 줄바꿈이 잘린 상황
            f.truncate(self.path.stat().st_size - 1)
        eval_common.append_run_row(self.path, {"run_id": "b", "change": "d", "n": 2}, COLS)
        self.assertEqual([r[0] for r in self.read()], ["run_id", "a", "b"])

    def test_header_mismatch_rejected_and_file_untouched(self):
        self.path.parent.mkdir(parents=True)
        original = "a,b,c\n1,2,3\n".encode("utf-8")
        self.path.write_bytes(original)
        with self.assertRaises(eval_common.CsvSchemaError):
            eval_common.append_run_row(self.path, {"run_id": "a"}, COLS)
        self.assertEqual(self.path.read_bytes(), original)

    def test_read_runs_legacy_header_is_readable_but_not_appendable(self):
        legacy = ["run_id", "n"]
        self.path.parent.mkdir(parents=True)
        self.path.write_text("run_id,n\nx,1\n", encoding="utf-8")
        self.assertEqual(eval_common.read_runs(self.path, COLS, legacy), [{"run_id": "x", "n": "1"}])
        with self.assertRaises(eval_common.CsvSchemaError):
            eval_common.read_runs(self.path, COLS)  # legacy 를 허용하지 않으면 오류
        with self.assertRaises(eval_common.CsvSchemaError):
            eval_common.append_run_row(self.path, {"run_id": "y"}, COLS)

    def test_missing_file_reads_as_empty(self):
        self.assertEqual(eval_common.read_runs(self.path, COLS), [])

    def test_run_id_collision(self):
        now = datetime(2026, 3, 4, 5, 6, 7)
        first = eval_common.make_run_id(now, "abcdef123456")
        self.assertEqual(first, "20260304-050607-abcdef")
        self.assertEqual(eval_common.make_run_id(now, "abcdef123456", {first}), first + "-2")

    def test_taken_run_ids_include_output_files(self):
        res = Path(self.tmp.name)
        (res / "confusion").mkdir()
        (res / "confusion" / "R1.csv").write_text("x")
        (res / "predictions").mkdir()
        (res / "predictions" / "R2.jsonl").write_text("x")
        self.assertEqual(eval_common.taken_run_ids(res, "none.csv", COLS), {"R1", "R2"})


class HelpersTest(unittest.TestCase):
    TEXT = "## 추출 결과\n- asset_id: NB-1\n- os: Windows 11\n- 증상: 느림\n\n## 확인 필요 사항\n없음\n"

    def test_section_and_kv(self):
        sec = eval_common.get_section(self.TEXT, "추출 결과")
        self.assertEqual(eval_common.kv(sec, "os"), "Windows 11")
        self.assertEqual(eval_common.kv(sec, "없는키"), "")
        self.assertEqual(eval_common.get_section(self.TEXT, "확인 필요 사항"), "없음")
        self.assertEqual(eval_common.get_section(self.TEXT, "없는 섹션"), "")

    def test_sha12_and_sanitize(self):
        self.assertEqual(len(eval_common.sha12(b"abc")), 12)
        os.environ["CLAUDE_API_KEY"] = "SECRETVALUE"
        try:
            msg = eval_common.sanitize_error(RuntimeError("key SECRETVALUE sk-ant-abc123"))
        finally:
            del os.environ["CLAUDE_API_KEY"]
        self.assertNotIn("SECRETVALUE", msg)
        self.assertNotIn("abc123", msg)

    def test_call_measured_success_refusal_exception(self):
        usage = SimpleNamespace(input_tokens=7, output_tokens=3, cache_read_input_tokens=2, cache_creation_input_tokens=1)
        ok = SimpleNamespace(stop_reason="end_turn", content=[], usage=usage)
        m = eval_common.call_measured(lambda: ok)
        self.assertIsNone(m["error"])
        self.assertEqual((m["input_tokens"], m["output_tokens"], m["cache_read_tokens"], m["cache_write_tokens"]),
                         (7, 3, 2, 1))
        refused = SimpleNamespace(stop_reason="refusal", content=[], usage=usage)
        m = eval_common.call_measured(lambda: refused)
        self.assertIn("refusal", m["error"])
        self.assertEqual(m["input_tokens"], 7)  # 거절이어도 사용한 토큰은 센다

        def boom():
            raise ValueError("실패")

        m = eval_common.call_measured(boom)
        self.assertIn("ValueError", m["error"])
        self.assertIsNone(m["response"])

    def test_select_rows_ids_then_limit(self):
        rows = [{"id": f"A-{i}"} for i in range(1, 6)]
        picked = eval_common.select_rows(rows, ids=["A-4", "A-2", "A-3"], limit=2)
        self.assertEqual([r["id"] for r in picked], ["A-2", "A-3"])
        with self.assertRaises(ValueError):
            eval_common.select_rows(rows, ids=["A-99"])

    def test_validate_base(self):
        rows = [
            {"id": "A", "question": "q", "difficulty": "easy"},
            {"id": "A", "question": "q", "difficulty": "easy"},  # 중복
            {"id": "B", "question": " ", "difficulty": "easy"},  # 빈 질문
            {"id": "C", "question": "q", "difficulty": "어려움"},  # 난이도
            {"id": "D", "question": "q", "difficulty": "easy"},  # extra 에서 걸림
        ]
        errs = eval_common.validate_base(rows, lambda r: ["추가 문제"] if r["id"] == "D" else [])
        text = "\n".join(errs)
        self.assertEqual(len(errs), 4)
        for word in ("중복", "question", "difficulty", "D: 추가 문제"):
            self.assertIn(word, text)

    def test_format_table_aligns_korean_width(self):
        out = eval_common.format_table([["항목", "값"], ["가나", "1"], ["abcd", "22"]])
        widths = {eval_common._width(line) for line in out.splitlines()}
        self.assertEqual(len(widths), 1)  # 전각 문자를 2칸으로 세어 모든 줄 너비가 같다


if __name__ == "__main__":
    unittest.main()
