"""평가셋 보기(evalsets) 테스트: 실행 기록 고르기, 문항별 결과 묶기, 파일 이름 제한. API 호출 없음.

실행: .venv/bin/python -m unittest gamesvc.test_evalsets -v
"""
import csv
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from gamesvc import evalsets, tasks

CLS_ITEMS = [
    {"id": "GCLS-001", "report": "욕함", "label": "욕설·비하", "difficulty": "easy", "tags": ["a"], "rationale": "r1"},
    {"id": "GCLS-002", "report": "탈주함", "label": "탈주·잠수", "difficulty": "hard", "tags": ["b"], "rationale": "r2"},
]
INV_ITEM = {"id": "GINV-001", "report": "G-111111 레몬 탈주", "reporter_account": "1",
            "upstream": {"category": "탈주·잠수", "extraction": {}}, "difficulty": "easy", "tags": [], "rationale": "r",
            "gold": {"game_id": "G-111111", "game_id_source": "신고문", "target_nicknames": ["레몬"], "target_sources": {"레몬": "신고문"}}}
FIELDS = ["run_id", "datetime", "task", "name", "version", "prompt_sha", "data_file", "data_sha", "n", "n_errors",
          "accuracy", "item_exact_acc", "predictions_file"]


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")


class EvalSetsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.data, self.results = root / "data", root / "results"
        (self.results / "predictions").mkdir(parents=True)
        self.data.mkdir()
        write_jsonl(self.data / "cls_hard.jsonl", CLS_ITEMS)
        write_jsonl(self.data / "inv.jsonl", [INV_ITEM])
        (self.data / "notes.jsonl").write_text("{}\n", encoding="utf-8")   # 평가셋 이름 규칙 밖: 목록에서 빠짐
        self.sha = hashlib.sha256((self.data / "cls_hard.jsonl").read_bytes()).hexdigest()[:12]
        self.v = tasks.DEFAULT["cls"]
        self.fp = tasks.fingerprint("cls", self.v)

    def tearDown(self):
        self.tmp.cleanup()

    def add_run(self, run_id, correct, *, version=None, prompt_sha=None, data_sha=None, acc="0.5"):
        rel = f"predictions/{run_id}.jsonl"
        write_jsonl(self.results / rel, [
            {"id": it["id"], "input": {"report": it["report"]}, "gold": {"label": it["label"]},
             "pred": {"category": it["label"] if ok else "기타", "basis": "b"}, "correct": ok,
             "latency_sec": 1.0, "error": None} for it, ok in zip(CLS_ITEMS, correct)])
        path = self.results / "cls_runs.csv"
        new = not path.exists()
        with path.open("a", encoding="utf-8-sig" if new else "utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            if new:
                w.writeheader()
            w.writerow({"run_id": run_id, "datetime": run_id, "task": "cls", "name": run_id, "version": version or self.v,
                        "prompt_sha": prompt_sha or self.fp, "data_file": "evals/game/data/cls_hard.jsonl",
                        "data_sha": data_sha or self.sha, "n": 2, "n_errors": 0, "accuracy": acc,
                        "item_exact_acc": "", "predictions_file": rel})

    def test_list_only_known_names_in_task_order(self):
        names = [s["file"] for s in evalsets.list_sets(self.data, self.results)]
        self.assertEqual(names, ["cls_hard.jsonl", "inv.jsonl"])
        s = evalsets.list_sets(self.data, self.results)[0]
        self.assertEqual((s["task_name"], s["kind"], s["representative"], s["n"]), ("분류", "보강셋", True, 2))
        self.assertEqual(s["difficulty"], {"easy": 1, "medium": 0, "hard": 1})
        self.assertEqual(s["groups"], {"욕설·비하": 1, "탈주·잠수": 1})
        self.assertIsNone(s["result"])

    def test_only_runs_with_current_config_count(self):
        self.add_run("20261124-100000-aaaaaa", [True, True], acc="1.0")
        self.add_run("20261124-100100-bbbbbb", [False, False], acc="0.0", version="v1")         # 다른 버전
        self.add_run("20261124-100200-cccccc", [False, False], acc="0.0", prompt_sha="000000000000")  # 프롬프트가 바뀐 같은 버전
        self.add_run("20261124-100300-dddddd", [False, False], acc="0.0", data_sha="ffffffffffff")   # 옛 데이터
        self.add_run("20261124-100400-eeeeee", [True, False], acc="0.5")
        s = evalsets.list_sets(self.data, self.results)[0]
        self.assertEqual([r["run_id"] for r in s["result"]["runs"]], ["20261124-100000-aaaaaa", "20261124-100400-eeeeee"])
        self.assertAlmostEqual(s["result"]["mean"], 0.75)
        self.assertEqual(s["result"]["metric_name"], "정확도")

        detail = evalsets.get_set("cls_hard.jsonl", self.data, self.results)
        first, second = detail["items"]
        self.assertEqual((first["result"]["n_runs"], first["result"]["n_correct"]), (2, 2))
        self.assertEqual((second["result"]["n_runs"], second["result"]["n_correct"]), (2, 1))
        # 틀린 실행이 있으면 그 실행을 먼저 보여주고, 없으면 가장 최근 실행
        self.assertEqual(second["result"]["default_run"], "20261124-100400-eeeeee")
        self.assertEqual(first["result"]["default_run"], "20261124-100400-eeeeee")
        rows = second["result"]["rows"]
        self.assertEqual(set(rows), {"20261124-100000-aaaaaa", "20261124-100400-eeeeee"})
        self.assertEqual(rows["20261124-100400-eeeeee"]["pred"]["category"], "기타")
        self.assertEqual(rows["20261124-100000-aaaaaa"]["pred"]["category"], "탈주·잠수")
        self.assertNotIn("input", rows["20261124-100000-aaaaaa"])
        self.assertEqual(first["group"], "욕설·비하")

    def test_default_run_is_latest_wrong_run(self):
        self.add_run("20261124-100000-aaaaaa", [True, False], acc="0.5")
        self.add_run("20261124-100100-bbbbbb", [True, True], acc="1.0")
        first, second = evalsets.get_set("cls_hard.jsonl", self.data, self.results)["items"]
        self.assertEqual(first["result"]["default_run"], "20261124-100100-bbbbbb")
        self.assertEqual(second["result"]["default_run"], "20261124-100000-aaaaaa")
        self.assertEqual([r["correct"] for r in second["result"]["runs"]], [False, True])

    def test_data_change_drops_old_runs(self):
        self.add_run("20261124-100000-aaaaaa", [True, True], acc="1.0")
        write_jsonl(self.data / "cls_hard.jsonl", CLS_ITEMS[:1])
        self.assertIsNone(evalsets.list_sets(self.data, self.results)[0]["result"])
        self.assertIsNone(evalsets.get_set("cls_hard.jsonl", self.data, self.results)["items"][0]["result"])

    def test_tool_call_outputs_are_dropped(self):
        v, fp = tasks.DEFAULT["inv"], tasks.fingerprint("inv", tasks.DEFAULT["inv"])
        sha = hashlib.sha256((self.data / "inv.jsonl").read_bytes()).hexdigest()[:12]
        write_jsonl(self.results / "predictions/r1.jsonl", [{
            "id": "GINV-001", "pred": {"game_id": "G-111111"}, "correct": {"item": True},
            "tool_calls": [{"name": "get_match", "input": {"game_id": "G-111111"}, "is_error": False, "output": {"big": 1}}]}])
        with (self.results / "inv_runs.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=FIELDS)
            w.writeheader()
            w.writerow({"run_id": "r1", "task": "inv", "version": v, "prompt_sha": fp, "data_file": "inv.jsonl",
                        "data_sha": sha, "n": 1, "n_errors": 0, "item_exact_acc": "1.0", "predictions_file": "predictions/r1.jsonl"})
        item = evalsets.get_set("inv.jsonl", self.data, self.results)["items"][0]
        self.assertEqual(item["result"]["n_correct"], 1)
        self.assertEqual(item["result"]["rows"]["r1"]["tool_calls"], [{"name": "get_match", "input": {"game_id": "G-111111"}, "is_error": False}])
        self.assertEqual(item["group"], "신고문")

    def test_unknown_or_outside_names(self):
        for name in ("notes.jsonl", "../data/cls_hard.jsonl", "cls_hard", "missing.jsonl"):
            self.assertIsNone(evalsets.get_set(name, self.data, self.results), name)


if __name__ == "__main__":
    unittest.main()
