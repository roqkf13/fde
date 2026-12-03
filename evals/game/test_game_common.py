"""game_common.py 단위 테스트 (API 호출 없음).

실행: .venv/bin/python -m unittest discover -s evals/game -p "test_*.py" -v
"""

import contextlib
import io
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import game_common as gc  # noqa: E402
import game_fakes as fk  # noqa: E402

GAME_DIR = Path(__file__).resolve().parent


class ModulePathTest(unittest.TestCase):
    def test_game_scripts_are_not_shadowed_by_evals_scripts(self):
        # evals/ 에도 eval_cls.py 등이 있으므로 evals/game 의 것이 import 되어야 한다
        import eval_cls, eval_ext, eval_score  # noqa: E401
        for m in (eval_cls, eval_ext, eval_score):
            self.assertEqual(Path(m.__file__).resolve().parent, GAME_DIR, m.__name__)


class RankTest(unittest.TestCase):
    def test_average_ranks_with_ties(self):
        self.assertEqual(gc.average_ranks([10, 20, 20, 30]), [1, 2.5, 2.5, 4])
        self.assertEqual(gc.average_ranks([3, 1, 3, 3]), [3, 1, 3, 3])  # 2,3,4 위 동점 -> 3
        self.assertEqual(gc.average_ranks([]), [])

    def test_spearman_hand_computed_with_ties(self):
        # x=[1,2,2,3] 순위 [1,2.5,2.5,4], y=[1,3,2,4] 순위 [1,3,2,4], 평균 2.5
        # dx=[-1.5,0,0,1.5], dy=[-1.5,0.5,-0.5,1.5] -> cov 4.5, vx 4.5, vy 5 -> 4.5/sqrt(22.5) = sqrt(0.9)
        self.assertAlmostEqual(gc.spearman([1, 2, 2, 3], [1, 3, 2, 4]), 0.9 ** 0.5)
        self.assertAlmostEqual(gc.spearman([1, 2, 3], [3, 2, 1]), -1.0)
        self.assertAlmostEqual(gc.spearman([1, 2, 3, 4], [10, 20, 30, 40]), 1.0)

    def test_spearman_undefined(self):
        self.assertIsNone(gc.spearman([1, 2], [1, 2]))  # 3개 미만
        self.assertIsNone(gc.spearman([2, 2, 2], [1, 2, 3]))  # 한쪽 순위가 모두 같음
        with self.assertRaises(ValueError):
            gc.spearman([1, 2, 3], [1, 2])


class SmallHelpersTest(unittest.TestCase):
    def test_mean_sd(self):
        mean, sd = gc.mean_sd([0.5, 0.7, 0.9])  # 평균 0.7, 표본 분산 (0.04+0+0.04)/2 = 0.04 -> sd 0.2
        self.assertAlmostEqual(mean, 0.7)
        self.assertAlmostEqual(sd, 0.2)
        self.assertEqual(gc.mean_sd([0.3]), (0.3, None))
        self.assertEqual(gc.mean_sd([None, None]), (None, None))
        self.assertAlmostEqual(gc.mean_sd([1.0, None, 3.0])[0], 2.0)  # 빈 칸은 건너뛴다

    def test_to_number(self):
        self.assertEqual(gc.to_number("3"), 3)
        self.assertEqual(gc.to_number("0.25"), 0.25)
        self.assertIsNone(gc.to_number(""))
        self.assertIsNone(gc.to_number("abc"))
        self.assertIsNone(gc.to_number(None))

    def test_label_key_and_rate(self):
        self.assertEqual(gc.label_key("고의 트롤"), "고의트롤")
        self.assertEqual(gc.label_key("욕설·비하"), "욕설·비하")
        self.assertIsNone(gc.rate([]))
        self.assertAlmostEqual(gc.rate([True, False, True, True]), 0.75)

    def test_is_int_in_rejects_bool(self):
        self.assertTrue(gc.is_int_in(2, 0, 2))
        self.assertFalse(gc.is_int_in(3, 0, 2))
        self.assertFalse(gc.is_int_in(True, 0, 2))
        self.assertFalse(gc.is_int_in(1.0, 0, 2))


class CallTaskTest(unittest.TestCase):
    def test_ok_result(self):
        m = gc.call_task(lambda: fk.ok({"category": "기타"}, latency=1.25))
        self.assertIsNone(m["error"])
        self.assertEqual(m["output"], {"category": "기타"})
        self.assertEqual(m["latency_sec"], 1.25)  # TaskResult.latency 를 그대로 쓴다
        self.assertEqual((m["input_tokens"], m["output_tokens"], m["cache_read_tokens"], m["cache_write_tokens"]),
                         (100, 20, 10, 5))

    def test_error_field_or_missing_output_is_error(self):
        m = gc.call_task(lambda: fk.failed("거절됨", output={"category": "기타"}))
        self.assertEqual(m["error"], "거절됨")
        self.assertIsNone(m["output"])  # error 가 있으면 output 이 있어도 쓰지 않는다
        self.assertEqual(m["input_tokens"], 100)  # 토큰은 센다
        m2 = gc.call_task(lambda: fk.FakeResult(None, {}, 0.1, "max_tokens", "잘림", None))
        self.assertIn("출력 없음", m2["error"])
        self.assertIn("max_tokens", m2["error"])
        m3 = gc.call_task(lambda: fk.FakeResult(["x"], {}, 0.1, "end_turn", "", None))
        self.assertIn("객체가 아님", m3["error"])

    def test_exception_is_masked(self):
        def boom():
            raise RuntimeError("실패 sk-ant-SECRET123 끝")

        m = gc.call_task(boom)
        self.assertIn("RuntimeError", m["error"])
        self.assertNotIn("SECRET123", m["error"])
        self.assertEqual(m["input_tokens"], 0)
        self.assertGreaterEqual(m["latency_sec"], 0)

    def test_item_common_raw_excerpt_only_on_error(self):
        meas = gc.call_task(lambda: fk.failed("x", raw_text="가" * 3000))
        self.assertEqual(len(gc.item_common(meas, meas["error"])["raw_excerpt"]), gc.RAW_EXCERPT_CHARS)
        self.assertIsNone(gc.item_common(meas, None)["raw_excerpt"])


class ValidationTest(unittest.TestCase):
    def test_base_validation(self):
        rows = [
            {"id": "A", "report": "신고", "difficulty": "easy", "tags": []},
            {"id": "A", "report": "신고", "difficulty": "easy"},  # 중복 id
            {"id": "B", "report": "  ", "difficulty": "보통", "tags": "x"},
            "문자열",
        ]
        errs = gc.validate_game_rows(rows, lambda r: [])
        self.assertTrue(any("A: id가 중복" in e for e in errs))
        self.assertTrue(any("B: report" in e for e in errs))
        self.assertTrue(any("B: difficulty" in e for e in errs))
        self.assertTrue(any("B: tags" in e for e in errs))
        self.assertTrue(any("4번째 문항" in e for e in errs))

    def test_match_refs(self):
        self.assertEqual(gc.check_match_refs(fk.DB, "G-100001", ["악당", "bigboss"], "w"), [])  # 공백/대소문자 무시
        self.assertEqual(gc.check_match_refs(fk.DB, None, ["누구"], "w"), [])
        self.assertIn("DB 매치에 없습니다", gc.check_match_refs(fk.DB, "G-100099", [], "w")[0])
        self.assertIn("참가자가 아닙니다", gc.check_match_refs(fk.DB, "G-100002", ["악당"], "w")[0])

    def test_resolution_structure(self):
        good = {"game_id": "G-100001", "game_id_source": "신고문",
                "targets": [{"nickname": "악당", "source": "조회"}], "unresolved": []}
        self.assertEqual(gc.check_resolution(good), [])
        bad = {"game_id": "", "game_id_source": "몰라", "targets": [{"nickname": "악당"}], "unresolved": "x"}
        self.assertEqual(len(gc.check_resolution(bad)), 4)
        self.assertEqual(gc.check_resolution(None), ["resolution가 객체가 아닙니다"])


class RepeatSummaryTest(unittest.TestCase):
    def test_mean_sd_printed(self):
        rows = [{"run_id": "a", "accuracy": "0.5", "macro_f1": "0.4", "cost_usd": "0.000100"},
                {"run_id": "b", "accuracy": "0.7", "macro_f1": "", "cost_usd": "0.000300"},
                {"run_id": "c", "accuracy": "0.9", "macro_f1": "", "cost_usd": "0.000200"}]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gc.print_repeat_summary("cls", rows)
        text = out.getvalue()
        self.assertIn("[반복 3회 요약]", text)
        self.assertRegex(text, r"accuracy\s+0\.7000 ± 0\.2000\s+0\.5000\s+0\.7000\s+0\.9000")  # 표본 표준편차
        self.assertRegex(text, r"macro_f1\s+0\.4000 ± -")  # 빈 칸은 건너뛰고 값이 1개면 표준편차 없음
        self.assertRegex(text, r"cost_usd\s+0\.000200 ± 0\.000100")
        self.assertIn("run_id: a, b, c", text)


class ParserTest(unittest.TestCase):
    def test_defaults(self):
        args = gc.build_parser("x", gc.DATA_DIR / "cls.jsonl").parse_args([])
        self.assertEqual(Path(args.results_dir), gc.DEFAULT_RESULTS_DIR)
        self.assertEqual(Path(args.results_dir), GAME_DIR / "results")
        self.assertEqual((args.repeat, args.workers, args.version), (1, 8, None))


if __name__ == "__main__":
    unittest.main()
