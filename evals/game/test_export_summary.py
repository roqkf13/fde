"""evals/game/export_summary.py 테스트 (API 호출 없음, 가짜 태스크 함수로 만든 실행 기록 사용).

실행: .venv/bin/python -m unittest discover -s evals/game -p "test_*.py" -v
"""

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import eval_cls  # noqa: E402
import eval_ext  # noqa: E402
import eval_inv  # noqa: E402
import eval_score  # noqa: E402
import export_summary  # noqa: E402
import game_fakes as fk  # noqa: E402
import test_game_cls as tcls  # noqa: E402
import test_game_ext as t_ext  # noqa: E402
import test_game_inv as tinv  # noqa: E402
import test_game_score as tscore  # noqa: E402

CASES = {  # task -> (모듈, 데이터, 응답, 키 함수)
    "cls": (eval_cls, tcls.ROWS, tcls.RESPONSES, lambda *a, **k: a[0]),
    "ext": (eval_ext, t_ext.ROWS, t_ext.RESPONSES, lambda *a, **k: a[0]),
    "inv": (eval_inv, tinv.ROWS, tinv.RESPONSES, lambda *a, **k: a[0]),
    "score": (eval_score, tscore.ROWS, tscore.RESPONSES, tscore.key),
}


class ExportSummaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.results = self.dir / "results"

    def run_task(self, task, extra=()):
        module, rows, responses, key = CASES[task]
        data = self.dir / f"{task}.jsonl"
        fk.write_jsonl(data, rows)
        argv = ["--data", str(data), "--results-dir", str(self.results), "--change", f"{task} 변경"] + list(extra)
        fk.run_main(module, argv, task_fn=fk.Recorder(responses, key=key), fingerprint_fn=fk.fake_fingerprint,
                    model=fk.MODEL, versions=fk.VERSIONS, now=fk.FIXED_NOW, db=fk.DB)

    def export(self, *extra):
        code, out = fk.run_main(export_summary, ["--results-dir", str(self.results), *extra])
        self.assertEqual(code, 0)
        return out

    def test_all_tasks(self):
        for task in CASES:
            self.run_task(task)
        self.run_task("cls", ["--name", "두번째"])
        out = self.export()
        self.assertIn("cls 2개", out)
        summary = json.loads((self.results / "summary.json").read_text(encoding="utf-8"))
        self.assertEqual(list(summary), ["cls", "ext", "inv", "score"])
        self.assertEqual([len(v) for v in summary.values()], [2, 1, 1, 1])

        c1, c2 = summary["cls"]
        self.assertEqual((c1["change"], c1["version"], c1["n"], c1["n_errors"]), ("cls 변경", "v1", 6, 2))
        self.assertEqual((c1["accuracy"], c1["macro_f1"]), (0.5, 0.3333))
        self.assertEqual(c1["headline"], ["accuracy", "macro_f1"])
        self.assertEqual(c2["name"], "두번째")
        self.assertEqual(c2["run_id"], c1["run_id"] + "-2")
        self.assertEqual((c1["input_tokens"], c1["cost_usd"]), (500, 0.000104))
        self.assertEqual(c1["pricing"], "claude-haiku-5-5@2026-11-21")
        for k in ("wall_sec", "avg_latency_sec", "latency_p50_sec", "latency_p95_sec", "cost_per_item_usd"):
            self.assertIn(k, c1)
        conf = c1["confusion"]
        self.assertEqual(conf["file"], f"confusion/{c1['run_id']}.csv")
        self.assertEqual(conf["header"][0], "정답\\예측")
        self.assertEqual(conf["rows"][0], ["욕설·비하", 1, 1, 0, 0, 0, 0, 0, 0, 2])  # 숫자 칸은 숫자
        self.assertEqual(c1["detail"]["per_label"]["고의 트롤"]["precision"], 0.5)

        e = summary["ext"][0]
        self.assertEqual({k: e[k] for k in e["headline"]},
                         {"item_exact_acc": 0.3333, "game_id_acc": 0.6667, "target_set_exact_acc": 0.5,
                          "content_kw_recall": 0.7, "target_hallucination_rate": 0.25})
        self.assertEqual(e["confusion"]["rows"][0], ["game_id", "값 있음", 3, None, 0, None, 0, 1, 4])  # 빈 칸은 null

        i = summary["inv"][0]
        self.assertEqual((i["item_exact_acc"], i["avg_tool_calls"]), (0.4, 2.2))

        # 태스크 함수를 주입하면 실제 API 모듈을 import 하지 않는다
        self.assertNotIn("gamesvc.tasks", sys.modules)
        self.assertNotIn("anthropic", sys.modules)

        s = summary["score"][0]
        self.assertEqual((s["item_exact_acc"], s["priority_spearman"], s["evidence_level_acc"]), (0.1667, 0.8208, 0.5))
        self.assertEqual(s["judged_confusion"]["header"], ["항목", "정답", "0", "1", "2", "3", "오류", "합계"])
        self.assertEqual(len(s["confusion"]["rows"]), 4)

    def test_missing_tasks_and_custom_out(self):
        self.run_task("inv")
        out_path = self.dir / "out" / "s.json"
        self.export("--out", str(out_path))
        summary = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual((summary["cls"], summary["ext"], summary["score"]), ([], [], []))
        self.assertEqual(len(summary["inv"]), 1)
        self.assertFalse((self.results / "summary.json").exists())

    def test_empty_results_dir_and_missing_confusion_file(self):
        self.export()
        self.assertEqual(json.loads((self.results / "summary.json").read_text(encoding="utf-8")),
                         {"cls": [], "ext": [], "inv": [], "score": []})
        self.run_task("cls")
        (run,) = fk.read_csv(self.results / "cls_runs.csv")
        (self.results / run["confusion_file"]).unlink()
        self.export()
        entry = json.loads((self.results / "summary.json").read_text(encoding="utf-8"))["cls"][0]
        self.assertIsNone(entry["confusion"])
        self.assertIsNotNone(entry["detail"])


if __name__ == "__main__":
    unittest.main()
