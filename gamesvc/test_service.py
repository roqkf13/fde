"""서비스의 API 없는 부분 테스트: 규칙 계산, 사실 묶음, 도구 접근 제한, 조회 결과 정리, 대기열 정렬.

실행: .venv/bin/python -m unittest gamesvc.test_service -v
"""
import json
import tempfile
import unittest
from pathlib import Path

from gamesvc import facts, pipeline, rubric, tasks, tools


def participant(nick, team, role, **kw):
    base = {"nickname": nick, "team": team, "role": role, "hero": "강철수호자", "kills": 1, "deaths": 2, "assists": 3,
            "cs": 100, "gold": 8000, "damage": 9000, "afk_sec": 0, "disconnects": [],
            "login": {"region": "서울", "device": "PC-1", "new_device": False},
            "skill_hit_rate": 0.4, "avg_reaction_ms": 250}
    base.update(kw)
    return base


ROLES = ["탑", "정글", "미드", "원딜", "서포터"]


def fixture_db():
    blue = ["신고자A", "블루정글", "블루미드", "블루원딜", "블루서폿"]
    red = ["레드탑", "욕쟁이", "레드미드", "레드원딜", "레드서폿"]
    parts = [participant(n, "블루", r) for n, r in zip(blue, ROLES)]
    parts += [participant(n, "레드", r) for n, r in zip(red, ROLES)]
    parts[1].update(afk_sec=540, disconnects=[["10:00", None]])
    match = {"game_id": "G-111111", "started_at": "2026-11-23T21:00", "duration": "30:00", "mode": "랭크", "winner": "레드",
             "participants": parts,
             "timeline": [{"time": "10:00", "nickname": "블루정글", "event": "접속 종료", "detail": ""}],
             "chat": [{"time": "05:00", "nickname": "레드탑", "scope": "전체", "text": "ㅎㅇ"},
                      {"time": "05:10", "nickname": "욕쟁이", "scope": "전체", "text": "ㅂㅅ들"},
                      {"time": "05:20", "nickname": "블루미드", "scope": "전체", "text": "신고함"},
                      {"time": "06:00", "nickname": "레드원딜", "scope": "팀", "text": "ㄱㄱ"}]}
    players = {p["nickname"]: {"nickname": p["nickname"], "tier": "골드 1", "level": 50, "created_at": "2024-01-01",
                               "main_roles": ["탑"], "usual_login": {"region": "서울", "device": "PC-1"},
                               "season_history": [], "reports_received": [], "sanctions": []} for p in parts}
    players["욕쟁이"]["sanctions"] = [{"date": "2026-10-01", "action": "채팅 제한 3일", "reason": "욕설·비하"}]
    return {"meta": {"today": "2026-11-24", "reference": {"skill_hit_rate_avg": 0.38, "skill_hit_rate_top1pct": 0.62,
                                                          "avg_reaction_ms_avg": 260, "avg_reaction_ms_top1pct": 180}},
            "accounts": {"1": {"nickname": "신고자A", "role": "reporter"}, "9": {"nickname": "외부인", "role": "reporter"}},
            "players": players, "matches": {"G-111111": match}, "samples": {}}


class RubricTest(unittest.TestCase):
    def test_normalize(self):
        self.assertEqual(rubric.normalize_game_id("g111111"), "G-111111")
        self.assertEqual(rubric.normalize_game_id("게임번호 G 111111"), "G-111111")
        self.assertEqual(rubric.normalize_game_id("111111"), "G-111111")
        self.assertEqual(rubric.normalize_game_id("G-11111"), "G-11111")
        self.assertIsNone(rubric.normalize_game_id("  "))

    def test_scores_and_levels(self):
        res = {"game_id": "G-1", "game_id_source": "조회", "targets": [{"nickname": "a", "source": "신고문"}], "unresolved": ["우리팀 정글"]}
        d = rubric.derive("탈주·잠수", res, {"specificity": 1, "corroboration": "일부 확인", "severity": 1}, 0)
        self.assertEqual((d["e1"], d["e2"], d["e4"]), (1, 1, 1))
        self.assertEqual(d["evidence_total"], 4)
        self.assertEqual(d["evidence_level"], "보통")
        self.assertEqual(d["priority_score"], 2)
        self.assertEqual(d["priority_level"], "P3 보통")
        self.assertFalse(d["needs_supplement"])

    def test_unresolved_game_needs_supplement(self):
        res = {"game_id": None, "game_id_source": "특정 불가", "targets": [], "unresolved": []}
        d = rubric.derive("욕설·비하", res, {"specificity": 2, "corroboration": "확인 불가", "severity": 2}, 0)
        self.assertEqual((d["e1"], d["e2"], d["evidence_total"]), (0, 0, 2))
        self.assertTrue(d["needs_supplement"])

    def test_history_edges(self):
        H = rubric.history_score
        self.assertEqual(H([{"sanctions": [{"date": "2026-06-01"}], "reports_received": []}]), 2)   # 176일 전
        self.assertEqual(H([{"sanctions": [{"date": "2026-05-01"}], "reports_received": []}]), 0)   # 207일 전
        three = [{"date": "2026-11-10", "result": r} for r in ("경고", "검토중", "제재")]
        self.assertEqual(H([{"sanctions": [], "reports_received": three}]), 2)
        self.assertEqual(H([{"sanctions": [], "reports_received": three[:2]}]), 1)
        self.assertEqual(H([{"sanctions": [], "reports_received": [{"date": "2026-11-10", "result": "기각"}] * 5}]), 0)
        self.assertEqual(H([{"sanctions": [], "reports_received": [{"date": "2026-07-01", "result": "경고"}]}]), 0)  # 146일 전

    def test_false_report_flag(self):
        res = {"game_id": "G-1", "game_id_source": "신고문", "targets": [{"nickname": "a", "source": "신고문"}], "unresolved": []}
        d = rubric.derive("탈주·잠수", res, {"specificity": 2, "corroboration": "기록과 다름", "severity": 1}, 0)
        self.assertTrue(d["false_report_suspected"])
        self.assertEqual(d["e4"], 0)


class ToolsTest(unittest.TestCase):
    def setUp(self):
        self.db = fixture_db()

    def test_recent_matches_only_mine(self):
        out, err = tools.execute("신고자A", "list_recent_matches", {"limit": 5}, db=self.db)
        self.assertFalse(err)
        self.assertEqual(json.loads(out)["matches"][0]["game_id"], "G-111111")
        out, _ = tools.execute("외부인", "list_recent_matches", {"limit": 5}, db=self.db)
        self.assertEqual(json.loads(out)["matches"], [])

    def test_get_match_access_control(self):
        out, err = tools.execute("외부인", "get_match", {"game_id": "G-111111"}, db=self.db)
        self.assertTrue(err)
        self.assertIn("참가하지 않은", json.loads(out)["error"])

    def test_get_match_similar(self):
        out, err = tools.execute("신고자A", "get_match", {"game_id": "G-111112"}, db=self.db)
        self.assertTrue(err)
        self.assertEqual(json.loads(out)["similar_game_ids_of_reporter"], ["G-111111"])
        out, err = tools.execute("신고자A", "get_match", {"game_id": "g111111"}, db=self.db)
        self.assertFalse(err)

    def test_chat_filter(self):
        out, _ = tools.execute("신고자A", "get_chat_log", {"game_id": "G-111111", "nickname": "욕쟁이"}, db=self.db)
        self.assertEqual(json.loads(out)["count"], 1)


class FactsTest(unittest.TestCase):
    def setUp(self):
        self.db = fixture_db()
        self.res = {"game_id": "G-111111", "game_id_source": "신고문", "targets": [{"nickname": "욕쟁이", "source": "신고문"}], "unresolved": []}

    def test_abuse_bundle_has_chat_context_not_history(self):
        b = facts.build_bundle(self.db, "욕설·비하", self.res, "신고자A")
        md = b["markdown"]
        self.assertIn("★욕쟁이: ㅂㅅ들", md)
        self.assertIn("레드탑: ㅎㅇ", md)          # 앞 맥락
        self.assertIn("블루미드: 신고함", md)      # 뒤 맥락
        self.assertNotIn("레드원딜: ㄱㄱ", md)     # 맥락 밖
        self.assertNotIn("채팅 제한", md)          # 제재 이력은 LLM에 넣지 않음
        self.assertNotIn("명중률", md)
        self.assertEqual(b["data"]["histories"][0]["sanctions"][0]["action"], "채팅 제한 3일")

    def test_afk_bundle_columns(self):
        res = {**self.res, "targets": [{"nickname": "블루정글", "source": "조회"}]}
        md = facts.build_bundle(self.db, "탈주·잠수", res)["markdown"]
        self.assertIn("잠수(초)", md)
        self.assertIn("| 540 | 10:00-종료 |", md)
        self.assertIn("접속 종료", md)
        self.assertNotIn("ㅂㅅ", md)

    def test_no_game(self):
        md = facts.build_bundle(self.db, "욕설·비하", {"game_id": None, "targets": []})["markdown"]
        self.assertIn("게임을 특정하지 못해", md)


class CleanResolutionTest(unittest.TestCase):
    def setUp(self):
        self.db = fixture_db()

    def test_unknown_game_moves_targets_to_unresolved(self):
        r = tasks._clean_resolution({"game_id": "G-999999", "game_id_source": "신고문", "targets": [{"nickname": "욕쟁이", "source": "신고문"}], "unresolved": []}, self.db)
        self.assertEqual((r["game_id"], r["game_id_source"], r["targets"]), (None, "특정 불가", []))
        self.assertEqual(r["unresolved"], ["욕쟁이"])

    def test_non_participant_dropped_and_canonical_name(self):
        r = tasks._clean_resolution({"game_id": "g111111", "game_id_source": "신고문",
                                     "targets": [{"nickname": "욕 쟁이", "source": "신고문"}, {"nickname": "유령", "source": "조회"}], "unresolved": []}, self.db)
        self.assertEqual(r["game_id"], "G-111111")
        self.assertEqual(r["targets"], [{"nickname": "욕쟁이", "source": "신고문"}])
        self.assertEqual(r["unresolved"], ["유령"])


class StoreTest(unittest.TestCase):
    def test_queue_order_and_public_view(self):
        with tempfile.TemporaryDirectory() as d:
            st = pipeline.Store(Path(d) / "r.json")
            a = st.create("1", "신고자A", "a")
            b = st.create("1", "신고자A", "b")
            c = st.create("1", "신고자A", "c")
            a["result"] = {"derived": {"priority_score": 3, "evidence_total": 5}}
            b["result"] = {"derived": {"priority_score": 6, "evidence_total": 2}}
            c["result"] = {"derived": {"priority_score": 6, "evidence_total": 7}}
            for r in (a, b, c):
                r["status"] = "검토 대기"
            self.assertEqual([r["id"] for r in st.queue()], [c["id"], b["id"], a["id"]])
            c["status"] = "처리 완료"
            self.assertEqual(st.queue()[-1]["id"], c["id"])
            pv = pipeline.public_view(b)
            self.assertNotIn("result", pv)
            self.assertNotIn("stages", pv)
            st.save()
            st2 = pipeline.Store(Path(d) / "r.json")
            self.assertEqual(len(st2.reports), 3)

    def test_restart_marks_running_as_error(self):
        with tempfile.TemporaryDirectory() as d:
            st = pipeline.Store(Path(d) / "r.json")
            r = st.create("1", "신고자A", "x")
            st.save()
            st2 = pipeline.Store(Path(d) / "r.json")
            self.assertEqual(st2.get(r["id"])["status"], "오류")

    def test_full_text_with_supplements(self):
        r = {"text": "원문", "supplements": [{"text": "게임번호 G-111111"}]}
        self.assertEqual(pipeline.full_text(r), "원문\n\n[추가 입력 1] 게임번호 G-111111")


class FingerprintTest(unittest.TestCase):
    def test_versions_differ(self):
        fps = {tasks.fingerprint("cls", v) for v in tasks.VERSIONS["cls"]}
        self.assertEqual(len(fps), len(tasks.VERSIONS["cls"]))


if __name__ == "__main__":
    unittest.main()
