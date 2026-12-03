"""evals/hatejudge/subagent_run.py 테스트 (API·에이전트 호출 없음).

실행: .venv/bin/python -m unittest discover -s evals/hatejudge -p "test_*.py" -v
"""

import contextlib
import csv
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import subagent_run as sr  # noqa: E402


def item(rid, text, label="L1_hate"):
    return {"id": rid, "source": {"dataset": "K-HATERS 2.0", "split": "val", "orig_id": 1}, "text": text,
            "label": label, "targets": ["gender"], "offensive_offsets": [[0, 1]], "target_offsets": [[1, 2]]}


def batch_ids(path):
    return [x["id"] for x in json.loads(path.read_text(encoding="utf-8"))]


class ExportTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data = root / "d.jsonl"
        # 평가셋처럼 등급 순으로 정렬된 입력: normal 4건 다음 L2_hate 4건
        rows = ([item(f"HJ-{i:03d}", f"댓글 {i}", "normal") for i in range(1, 5)]
                + [item(f"HJ-{i:03d}", f"댓글 {i}", "L2_hate") for i in range(5, 9)])
        self.data.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        self.label = {r["id"]: r["label"] for r in rows}
        self.out = root / "run"

    def tearDown(self):
        self.tmp.cleanup()

    def meta(self):
        return json.loads((self.out / "export.json").read_text(encoding="utf-8"))

    def test_export_shuffles_and_hides_ids(self):
        batches = sr.export("judge", "v1", self.data, self.out, batch_size=4)
        self.assertEqual([b.name for b in batches], ["batch_01.json", "batch_02.json"])
        ids = self.meta()["ids"]  # 내보낸 번호 -> 실제 문항 id
        for b in batches:
            exported = batch_ids(b)
            self.assertTrue(all(re.fullmatch(r"q\d{3}", x) for x in exported), exported)
            labels = {self.label[ids[x]] for x in exported}
            self.assertEqual(labels, {"normal", "L2_hate"}, b.name)  # 정답 순서대로 묶이지 않는다
        text = "".join(b.read_text(encoding="utf-8") for b in batches)
        self.assertNotIn("HJ-", text)
        self.assertNotIn("L2_hate", text)  # 정답 필드도 없다
        first = json.loads(batches[0].read_text(encoding="utf-8"))[0]
        self.assertEqual(set(first), {"id", "message"})
        self.assertTrue(first["message"].startswith("## 댓글\n댓글 "))
        # 같은 시드면 같은 순서 (버전끼리 배치 구성이 같아야 비교된다)
        other = Path(self.tmp.name) / "run2"
        sr.export("judge", "v2", self.data, other, batch_size=4)
        self.assertEqual([batch_ids(b) for b in batches], [batch_ids(other / b.name) for b in batches])
        self.assertEqual(json.loads((other / "export.json").read_text(encoding="utf-8"))["ids"], ids)
        prompt = (self.out / "prompt.md").read_text(encoding="utf-8")
        self.assertIn("# 등급", prompt)
        self.assertIn('"enum"', prompt)

    def test_export_refuses_used_folder(self):
        sr.export("judge", "v1", self.data, self.out, batch_size=4)
        with self.assertRaises(FileExistsError):
            sr.export("judge", "v2", self.data, self.out, batch_size=4)

    def test_export_ext_gives_label_as_input(self):
        batches = sr.export("ext", "v1", self.data, self.out, batch_size=10)
        messages = [x["message"] for x in json.loads(batches[0].read_text(encoding="utf-8"))]
        self.assertTrue(any("## 판정 결과\nL2_hate" in m for m in messages))  # 추출 단계 입력: 정답 등급
        self.assertNotIn("gender", batches[0].read_text(encoding="utf-8"))

    def test_replay_maps_opaque_ids(self):
        sr.export("judge", "v1", self.data, self.out, batch_size=4)
        back = {real: q for q, real in self.meta()["ids"].items()}
        (self.out / "batch_01.out.json").write_text(json.dumps({
            back["HJ-001"]: {"basis": "b", "label": "normal"}, back["HJ-002"]: "문자열"}, ensure_ascii=False),
            encoding="utf-8")
        (self.out / "batch_02.out.json").write_text("{깨진 JSON", encoding="utf-8")
        fn = sr.replay_fn(self.out)
        ok = fn("댓글 1", version="v1")
        self.assertEqual((ok.output, ok.error, ok.usage["input"], ok.latency),
                         ({"basis": "b", "label": "normal"}, None, 0, 0.0))
        self.assertEqual(ok.meta["runner"], "claude-code-subagent")
        self.assertIn("객체가 아님", fn("댓글 2").error)
        self.assertIn("출력 없음", fn("댓글 3").error)
        self.assertEqual(fn("댓글 1", "L1_hate", version="v1").output["label"], "normal")  # 추출 호출 모양도 받는다

    def test_score_uses_export_metadata(self):
        sr.export("judge", "v1", self.data, self.out, batch_size=4)
        results = Path(self.tmp.name) / "res"
        with self.assertRaises(SystemExit):  # 내보낸 버전과 다르면 기록 전에 멈춘다
            sr.score(self.out, "x", "t", version="v2", results_dir=results)
        self.assertFalse(results.exists())
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            code = sr.score(self.out, "base", "기준선", results_dir=results)  # 버전·데이터는 export.json 에서
        self.assertEqual(code, 0)
        with open(results / "judge_runs.csv", encoding="utf-8-sig") as f:
            row = next(csv.DictReader(f))
        self.assertEqual((row["version"], row["name"], row["n"], row["n_errors"]), ("v1", "sub-base", "8", "8"))
        self.assertTrue(row["change"].startswith("[서브에이전트·섞은 배치] "))


if __name__ == "__main__":
    unittest.main()
