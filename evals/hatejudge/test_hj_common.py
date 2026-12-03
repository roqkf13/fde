"""evals/hatejudge/hj_common.py 테스트 (API 호출 없음).

실행: .venv/bin/python -m unittest discover -s evals/hatejudge -p "test_*.py" -v
"""

import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hj_common as hc  # noqa: E402

# 데이터 README 의 예시 문장 (오프셋은 끝을 포함하지 않는다: [7,8] -> '놈', [11,15] -> '주둥아리', [27,28] -> '놈')
TEXT = "군대도 안간 놈 이 주둥아리 는 씽씽하네..보수 놈 들..군대는 안가고 애국이냐..#@이름#,#@이름#,"


def item(rid, text="댓글", label="normal"):
    return {"id": rid, "source": {"dataset": "K-HATERS 2.0", "split": "val", "orig_id": 1}, "text": text,
            "label": label, "targets": [], "offensive_offsets": [], "target_offsets": []}


class SpanTest(unittest.TestCase):
    def test_offsets_readme_example(self):
        self.assertEqual(TEXT[11:15], "주둥아리")
        self.assertEqual(hc.offsets_to_chars([[7, 8], [11, 15], [27, 28]]), {7, 11, 12, 13, 14, 27})
        self.assertEqual(hc.offsets_to_chars([[11, 15], [12, 14]]), {11, 12, 13, 14})  # 겹치면 합집합
        self.assertEqual(hc.offsets_to_chars([]), set())

    def test_span_repeated_substring(self):
        # '놈'은 7과 27 두 군데에 있다: 정답과 더 많이 겹치는 위치를, 같으면 앞쪽을 고른다
        self.assertEqual(hc.spans_to_chars(TEXT, ["놈"], {27}), ({27}, 0))
        self.assertEqual(hc.spans_to_chars(TEXT, ["놈"], set()), ({7}, 0))

    def test_span_strip_and_missing(self):
        # 앞뒤 공백·따옴표는 떼고 찾는다. 원문에 없으면 그 길이(3)만큼 못 찾은 글자로 센다. 빈 문자열은 무시
        self.assertEqual(hc.spans_to_chars(TEXT, [' "주둥아리" ', "없는말", "  ", "“보수”"], set()),
                         ({11, 12, 13, 14, 24, 25}, 3))

    def test_char_prf(self):
        m = hc.char_prf({1, 2, 3}, 2, {2, 3, 4})
        self.assertEqual((m["tp"], m["fp"], m["fn"]), (2, 3, 1))
        self.assertAlmostEqual(m["precision"], 0.4)
        self.assertAlmostEqual(m["recall"], 2 / 3)
        self.assertAlmostEqual(m["f1"], 0.5)
        empty = hc.char_prf(set(), 0, set())
        self.assertEqual((empty["precision"], empty["recall"], empty["f1"]), (0, 0, 0))


class ParserAndValidationTest(unittest.TestCase):
    def test_default_results_dir(self):
        args = hc.build_parser("t", Path("x")).parse_args([])
        self.assertTrue(str(args.results_dir).endswith(os.path.join("evals", "hatejudge", "results")))
        self.assertNotIn(os.path.join("evals", "game"), str(args.results_dir))
        self.assertEqual((args.repeat, args.version), (1, None))

    def test_validate_rows(self):
        good = [item("A"), item("B", label="L2_hate")]
        self.assertEqual(hc.validate_rows(good, lambda r: []), [])
        bad = [item("A"), item("A"), item("C", text="  "), item("D", label="hate")]
        errors = hc.validate_rows(bad, lambda r: [])
        self.assertEqual(len(errors), 3, errors)
        self.assertTrue(any("중복" in e for e in errors))
        self.assertTrue(any("text" in e for e in errors))
        self.assertTrue(any("label" in e for e in errors))
        no_source = dict(item("E"), source=None)
        self.assertEqual(len(hc.validate_rows([no_source], lambda r: [])), 1)
        self.assertEqual(hc.validate_rows([item("F")], lambda r: ["추가 오류"]), ["F: 추가 오류"])

    def test_constants(self):
        self.assertEqual(hc.LABELS, ["normal", "offensive", "L1_hate", "L2_hate"])
        self.assertEqual(len(hc.TARGETS), 9)
        self.assertEqual(hc.ERROR, "오류")
        self.assertEqual(hc.DATA_DIR, Path(hc.__file__).resolve().parent / "data")


if __name__ == "__main__":
    unittest.main()
