"""hatejudge 태스크 모듈 테스트 (API 호출 없음, get_client 를 가짜로 바꿔 끼운다).

실행: .venv/bin/python -m unittest hatejudge.test_tasks -v
"""

import json
import unittest
from types import SimpleNamespace

from hatejudge import prompts, schemas, tasks

LABELS = ["normal", "offensive", "L1_hate", "L2_hate"]
TARGETS = ["individual", "political", "region_race", "gender", "age", "disabled", "religion", "job", "others"]


class FakeClient:
    """messages.create(**kw) 를 받아 정해 둔 응답을 돌려주고, 받은 인자를 남긴다."""

    def __init__(self, text, stop_reason="end_turn"):
        self.calls = []
        self.messages = SimpleNamespace(create=self._create)
        self._text, self._stop = text, stop_reason

    def _create(self, **kw):
        self.calls.append(kw)
        usage = SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=3,
                                cache_creation_input_tokens=0)
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=self._text)],
                               stop_reason=self._stop, usage=usage)


class PatchedClient:
    def __init__(self, fake):
        self.fake = fake

    def __enter__(self):
        self.orig = tasks.get_client
        tasks.get_client = lambda: self.fake
        return self.fake

    def __exit__(self, *exc):
        tasks.get_client = self.orig


class SchemaTest(unittest.TestCase):
    def test_schema_enums(self):
        self.assertEqual(schemas.LABELS, LABELS)
        self.assertEqual(schemas.TARGETS, TARGETS)
        self.assertEqual(schemas.JUDGE["properties"]["label"]["enum"], LABELS)
        self.assertEqual(schemas.EXTRACT["properties"]["targets"]["items"]["enum"], TARGETS)
        self.assertEqual(list(schemas.JUDGE["properties"]), ["basis", "label"])  # 근거를 먼저 쓰게 한다
        for s in (schemas.JUDGE, schemas.EXTRACT):
            self.assertIs(s["additionalProperties"], False)
            self.assertEqual(sorted(s["required"]), sorted(s["properties"]))
        for key in ("offensive_spans", "target_spans"):
            self.assertEqual(schemas.EXTRACT["properties"][key], {"type": "array", "items": {"type": "string"}})


class ClientAuthTest(unittest.TestCase):
    """HATEJUDGE_AUTH=profile 이면 키 없이 SDK 기본 자격 증명(ant auth login 프로필)을 쓴다. 아니면 CLAUDE_API_KEY."""

    def make(self, env):
        import os
        from unittest import mock
        calls = []

        class FakeAnthropic:
            def __init__(self, **kw):
                calls.append(kw)

        orig, tasks._client = tasks.anthropic.Anthropic, None
        tasks.anthropic.Anthropic = FakeAnthropic
        try:
            with mock.patch.dict(os.environ, env, clear=False):
                if "HATEJUDGE_AUTH" not in env:
                    os.environ.pop("HATEJUDGE_AUTH", None)
                tasks.get_client()
        finally:
            tasks.anthropic.Anthropic, tasks._client = orig, None
        return calls[0]

    def test_profile_mode_passes_no_key(self):
        kw = self.make({"HATEJUDGE_AUTH": "profile", "CLAUDE_API_KEY": "old-key"})
        self.assertNotIn("api_key", kw)
        self.assertEqual((kw["max_retries"], kw["timeout"]), (3, 120.0))

    def test_default_mode_uses_claude_api_key(self):
        kw = self.make({"CLAUDE_API_KEY": "old-key"})
        self.assertEqual(kw["api_key"], "old-key")


class ConstantsMatchTest(unittest.TestCase):
    def test_constants_match(self):
        """평가 공통 모듈이 따로 둔 목록과 스키마 목록이 같아야 한다."""
        import importlib.util
        from pathlib import Path
        path = Path(__file__).resolve().parent.parent / "evals" / "hatejudge" / "hj_common.py"
        spec = importlib.util.spec_from_file_location("hj_common_for_check", path)
        hc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(hc)
        self.assertEqual(hc.LABELS, schemas.LABELS)
        self.assertEqual(hc.TARGETS, schemas.TARGETS)


class PromptTest(unittest.TestCase):
    def test_v1_configs(self):
        for task in ("judge", "ext"):
            cfg = prompts.VERSIONS[task]["v1"]
            self.assertEqual(set(cfg), {"system", "thinking", "effort", "max_tokens"})
            self.assertEqual((cfg["thinking"], cfg["effort"], cfg["max_tokens"]), ("adaptive", None, 4000))
            self.assertNotIn("{", cfg["system"])
            self.assertNotIn("}", cfg["system"])
        self.assertEqual(prompts.DEFAULT, {"judge": "v4", "ext": "v3"})  # 개선 반복 뒤 최종 (README 버전 기록)
        self.assertIn("| L2_hate | 보호 속성 집단(예: 성별, 연령, 인종 등)을 향한 명시적인 혐오 표현 |",
                      prompts.VERSIONS["judge"]["v1"]["system"])

    def test_messages(self):
        m = tasks.judge_message("abc")
        self.assertTrue(m.startswith("## 댓글\nabc"))
        self.assertIn("## 요청", m)
        self.assertGreater(m.index("## 요청"), m.index("abc"))  # 지시는 맨 뒤
        e = tasks.extract_message("abc", "L1_hate")
        self.assertTrue(e.startswith("## 댓글\nabc"))
        self.assertIn("## 판정 결과\nL1_hate", e)
        self.assertGreater(e.index("## 요청"), e.index("L1_hate"))

    def test_fingerprint(self):
        a = tasks.fingerprint("judge", "v1")
        self.assertEqual(a, tasks.fingerprint("judge", "v1"))
        self.assertEqual(tasks.fingerprint("judge"), tasks.fingerprint("judge", "v4"))  # 기본 버전 = v4
        self.assertEqual(len(a), 12)
        self.assertNotEqual(a, tasks.fingerprint("ext", "v1"))
        self.assertEqual(tasks.MODEL, "claude-haiku-5-5")
        self.assertEqual(set(tasks.VERSIONS), {"judge", "ext"})
        self.assertEqual(tasks.VERSIONS["judge"][0], "v1")
        self.assertNotEqual(tasks.fingerprint("judge", "v1"), tasks.fingerprint("judge", "v2"))

    def test_v2_adds_one_block(self):
        """v2 는 v1 블록을 그대로 두고 논문(§3.4 라벨 변환, 부록 A.2 구간 지침) 블록 하나만 더한다."""
        j1, j2 = prompts.VERSIONS["judge"]["v1"], prompts.VERSIONS["judge"]["v2"]
        self.assertEqual(j2["system"], "\n\n".join([prompts.JUDGE_ROLE, prompts.JUDGE_LABELS,
                                                    prompts.JUDGE_CRITERIA, prompts.JUDGE_OUTPUT]))
        self.assertEqual({k: v for k, v in j2.items() if k != "system"}, {k: v for k, v in j1.items() if k != "system"})
        for word in ("정치 성향", "직업", "빈정거림", "L1_hate", "offensive"):
            self.assertIn(word, prompts.JUDGE_CRITERIA)
        e2 = prompts.VERSIONS["ext"]["v2"]
        self.assertEqual(e2["system"], "\n\n".join([prompts.EXT_ROLE, prompts.EXT_TARGETS,
                                                    prompts.EXT_RULES, prompts.EXT_OUTPUT]))
        self.assertIn("가리면", prompts.EXT_RULES)
        self.assertIn("수식어", prompts.EXT_RULES)
        for task in ("judge", "ext"):
            for cfg in prompts.VERSIONS[task].values():
                self.assertNotIn("{", cfg["system"])

    def test_judge_v3_adds_procedure(self):
        """v3 = v2 + 판단 절차 블록 하나."""
        j3 = prompts.VERSIONS["judge"]["v3"]
        self.assertEqual(j3["system"], "\n\n".join([prompts.JUDGE_ROLE, prompts.JUDGE_LABELS, prompts.JUDGE_CRITERIA,
                                                    prompts.JUDGE_PROCEDURE, prompts.JUDGE_OUTPUT]))
        self.assertEqual(j3["max_tokens"], prompts.VERSIONS["judge"]["v2"]["max_tokens"])
        for word in ("판단 절차", "0, 1, 2", "보호 속성 집단"):
            self.assertIn(word, prompts.JUDGE_PROCEDURE)

    def test_ext_v3_adds_label_link(self):
        """ext v3 = v2 + 판정 등급과 대상 유형의 관계 블록 하나."""
        e3 = prompts.VERSIONS["ext"]["v3"]
        self.assertEqual(e3["system"], "\n\n".join([prompts.EXT_ROLE, prompts.EXT_TARGETS, prompts.EXT_RULES,
                                                    prompts.EXT_LABEL_LINK, prompts.EXT_OUTPUT]))
        for word in ("offensive", "individual", "others", "L1_hate", "L2_hate", "political"):
            self.assertIn(word, prompts.EXT_LABEL_LINK)

    def test_v4_adds_examples_without_leakage(self):
        """v4 = v3 + few-shot 예시 블록. 예시 댓글은 평가 문항(개선용·홀드아웃)에 없어야 한다."""
        import json
        from pathlib import Path
        self.assertEqual(prompts.VERSIONS["judge"]["v4"]["system"],
                         prompts.VERSIONS["judge"]["v3"]["system"].replace(
                             prompts.JUDGE_OUTPUT, prompts.JUDGE_OUTPUT + "\n\n" + prompts.JUDGE_EXAMPLES))
        self.assertEqual(prompts.VERSIONS["ext"]["v4"]["system"],
                         prompts.VERSIONS["ext"]["v3"]["system"].replace(
                             prompts.EXT_OUTPUT, prompts.EXT_OUTPUT + "\n\n" + prompts.EXT_EXAMPLES))
        data = Path(__file__).resolve().parent.parent / "evals" / "hatejudge" / "data"
        pool = {json.loads(l)["id"]: json.loads(l)["text"] for l in open(data / "fewshot_pool.jsonl", encoding="utf-8")}
        used = [pool[i] for i in ("HJF-001", "HJF-002", "HJF-014", "HJF-015", "HJF-021", "HJF-022", "HJF-031", "HJF-032")]
        for text in used:
            self.assertIn(f"댓글: {text}", prompts.JUDGE_EXAMPLES)
        for name in ("judge.jsonl", "judge_holdout.jsonl"):
            eval_texts = {json.loads(l)["text"] for l in open(data / name, encoding="utf-8")}
            self.assertFalse(eval_texts & set(used), name)
            for text in eval_texts:
                self.assertNotIn(text, prompts.JUDGE_EXAMPLES)
                self.assertNotIn(text, prompts.EXT_EXAMPLES)


class CallTest(unittest.TestCase):
    def test_judge_ok(self):
        with PatchedClient(FakeClient('{"basis":"b","label":"normal"}')) as fake:
            res = tasks.judge("댓글")
        self.assertEqual(res.output, {"basis": "b", "label": "normal"})
        self.assertIsNone(res.error)
        self.assertEqual(res.usage, {"input": 10, "output": 5, "cache_read": 3, "cache_write": 0})
        self.assertEqual(res.meta.get("version"), prompts.DEFAULT["judge"])
        kw = fake.calls[0]
        self.assertEqual(kw["model"], "claude-haiku-5-5")
        self.assertEqual(kw["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertIs(kw["output_config"]["format"]["schema"], schemas.JUDGE)
        self.assertEqual(kw["messages"], [{"role": "user", "content": tasks.judge_message("댓글")}])
        self.assertEqual(kw["thinking"], {"type": "adaptive", "display": "summarized"})

    def test_extract_ok(self):
        out = {"targets": ["political"], "offensive_spans": ["놈"], "target_spans": ["보수"]}
        with PatchedClient(FakeClient(json.dumps(out, ensure_ascii=False))) as fake:
            res = tasks.extract("댓글", "L1_hate")
        self.assertEqual(res.output, out)
        self.assertIs(fake.calls[0]["output_config"]["format"]["schema"], schemas.EXTRACT)
        self.assertEqual(fake.calls[0]["messages"][0]["content"], tasks.extract_message("댓글", "L1_hate"))

    def test_refusal_and_truncation(self):
        with PatchedClient(FakeClient("", "refusal")):
            res = tasks.judge("x")
        self.assertIsNone(res.output)
        self.assertIn("거절", res.error)
        with PatchedClient(FakeClient('{"basis":', "max_tokens")):
            res = tasks.judge("x")
        self.assertIsNone(res.output)
        self.assertIn("잘림", res.error)
        with PatchedClient(FakeClient("{")):
            res = tasks.judge("x")
        self.assertIsNone(res.output)
        self.assertIn("JSON", res.error)

    def test_unknown_version(self):
        with self.assertRaises(ValueError):
            tasks.judge("x", version="v9")


if __name__ == "__main__":
    unittest.main()
