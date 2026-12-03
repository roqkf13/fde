"""evals/hatejudge/data/build_sets.py 테스트 (API 호출 없음, 작은 가짜 K-HATERS 파일).

실행: .venv/bin/python -m unittest discover -s evals/hatejudge -p "test_*.py" -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "data"))
import build_sets  # noqa: E402

LABELS = ["normal", "offensive", "L1_hate", "L2_hate"]
FILES = ["judge.jsonl", "judge_holdout.jsonl", "ext.jsonl", "ext_holdout.jsonl", "fewshot_pool.jsonl"]


def khaters_rows(start_id):
    """라벨마다 6행. L1/L2 의 첫 두 행은 드문 대상(gender, religion)을 갖는다."""
    rows, rid = [], start_id
    for label in LABELS:
        for k in range(6):
            if label == "normal":
                targets = []
            elif label in ("L1_hate", "L2_hate") and k == 4:
                targets = ["gender"]
            elif label in ("L1_hate", "L2_hate") and k == 5:
                targets = ["religion", "political"]
            else:
                targets = ["individual"]
            rows.append({"id": rid, "text": f"{label} 댓글 {rid} 입니다", "label": label, "target_label": targets,
                         "offensiveness_rationale": [] if label == "normal" else [[0, 2]],
                         "target_rationale": [[3, 5]] if targets else [], "target": []})
            rid += 1
    return rows


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


def read_jsonl(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


class BuildSetsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.val, self.test = root / "val.jsonl", root / "test.jsonl"
        write_jsonl(self.val, khaters_rows(1000))
        write_jsonl(self.test, khaters_rows(2000))
        self.out = root / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def build(self, out=None):
        return build_sets.build_sets(self.val, self.test, out or self.out,
                                     per_label_dev=2, per_label_holdout=1, fewshot_per_label=1)

    def test_counts(self):
        counts = self.build()
        self.assertEqual(counts, {"judge.jsonl": 8, "judge_holdout.jsonl": 4, "ext.jsonl": 6,
                                  "ext_holdout.jsonl": 3, "fewshot_pool.jsonl": 4})
        for name, n in counts.items():
            self.assertEqual(len(read_jsonl(self.out / name)), n)
        judge = read_jsonl(self.out / "judge.jsonl")
        self.assertEqual({lab: sum(r["label"] == lab for r in judge) for lab in LABELS},
                         {lab: 2 for lab in LABELS})
        self.assertEqual([r["id"] for r in judge], [f"HJ-{i:03d}" for i in range(1, 9)])
        self.assertEqual(read_jsonl(self.out / "judge_holdout.jsonl")[0]["id"], "HJH-001")
        self.assertEqual(read_jsonl(self.out / "fewshot_pool.jsonl")[0]["id"], "HJF-001")

    def test_deterministic(self):
        other = Path(self.tmp.name) / "out2"
        self.build()
        self.build(other)
        for name in FILES:
            self.assertEqual((self.out / name).read_bytes(), (other / name).read_bytes(), name)

    def test_pools_disjoint(self):
        self.build()
        judge = read_jsonl(self.out / "judge.jsonl")
        pool = read_jsonl(self.out / "fewshot_pool.jsonl")
        self.assertFalse({r["source"]["orig_id"] for r in judge} & {r["source"]["orig_id"] for r in pool})
        self.assertEqual({r["source"]["split"] for r in read_jsonl(self.out / "judge_holdout.jsonl")}, {"test"})
        for name in ("judge.jsonl", "ext.jsonl", "fewshot_pool.jsonl"):
            self.assertEqual({r["source"]["split"] for r in read_jsonl(self.out / name)}, {"val"}, name)
        for r in judge:
            self.assertEqual(r["source"]["dataset"], "K-HATERS 2.0")

    def test_ext_subset(self):
        self.build()
        for judge_name, ext_name in (("judge.jsonl", "ext.jsonl"), ("judge_holdout.jsonl", "ext_holdout.jsonl")):
            non_normal = [r for r in read_jsonl(self.out / judge_name) if r["label"] != "normal"]
            self.assertEqual(read_jsonl(self.out / ext_name), non_normal)

    def test_rare_target_included(self):
        self.build()
        hate = [r for r in read_jsonl(self.out / "judge.jsonl") if r["label"] in ("L1_hate", "L2_hate")]
        for rare in ("gender", "religion"):
            self.assertTrue(any(rare in r["targets"] for r in hate), rare)

    def test_offsets_kept(self):
        self.build()
        src = {r["id"]: r for r in read_jsonl(self.val)}
        for r in read_jsonl(self.out / "judge.jsonl"):
            orig = src[r["source"]["orig_id"]]
            self.assertEqual(list(r), ["id", "source", "text", "label", "targets",
                                       "offensive_offsets", "target_offsets"])
            self.assertEqual((r["text"], r["label"], r["targets"]),
                             (orig["text"], orig["label"], orig["target_label"]))
            self.assertEqual(r["offensive_offsets"], orig["offensiveness_rationale"])
            self.assertEqual(r["target_offsets"], orig["target_rationale"])


if __name__ == "__main__":
    unittest.main()
