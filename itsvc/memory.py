"""세션 상태와 단기 메모리.

LLM에는 대화 원본을 보내지 않는다. 대신 아래 세 가지만 골라서 컨텍스트로 보낸다.
  - 확정 상태: 현재 문의에서 확정된 분류, asset_id, os, 증상
  - 조회된 사실: 앞선 턴에서 도구로 조회해 둔 결과 (오래되면 버림)
  - 최근 대화: 직전 RECENT_TURNS턴의 요약
원본 이력은 서버(data/history)에 따로 보관한다.
"""
import copy
import json
import re
import time
from dataclasses import dataclass, field

RECENT_TURNS = 3        # 단기 메모리에 남기는 최근 대화 턴 수
FACT_TTL_SEC = 600      # 조회된 사실을 재사용하는 시간 (10분이 지나면 다시 조회)
USER_CLIP = 300
BOT_CLIP = 500

_ASSET_RE = re.compile(r"[A-Za-z]{2,4}-\d{3,5}")


def normalize_asset_id(value):
    """추출 결과 문자열에서 자산번호만 꺼낸다. 없으면 빈 문자열."""
    m = _ASSET_RE.search(value or "")
    return m.group(0).upper() if m else ""


def clip(text, n):
    text = " ".join((text or "").split())
    return text if len(text) <= n else text[: n - 1] + "…"


@dataclass
class Memory:
    case_text: list = field(default_factory=list)   # 현재 문의에 대한 사용자 입력 모음
    category: str = ""
    asset_id: str = ""
    os: str = ""
    symptom: str = ""
    to_check: str = ""
    score: dict = field(default_factory=dict)       # total, ratio, verdict, supplement
    facts: dict = field(default_factory=dict)       # asset_id -> {"fetched_at": ts, "calls": {도구명: 결과 문자열}}
    recent: list = field(default_factory=list)      # [{"user": str, "bot": str}]

    @property
    def active(self):
        return bool(self.case_text)

    def copy(self):
        return copy.deepcopy(self)

    def reset_case(self):
        """새 문의를 시작한다. 조회된 사실은 사용자 단위 캐시라 남긴다."""
        self.case_text = []
        self.category = self.asset_id = self.os = self.symptom = self.to_check = ""
        self.score = {}
        self.recent = []

    def remember_turn(self, user_text, bot_text):
        self.recent.append({"user": clip(user_text, USER_CLIP), "bot": clip(bot_text, BOT_CLIP)})
        self.recent = self.recent[-RECENT_TURNS:]

    def remember_facts(self, asset_id, calls):
        key = asset_id.upper()
        entry = self.facts.setdefault(key, {"fetched_at": time.time(), "calls": {}})
        entry["fetched_at"] = time.time()
        entry["calls"].update(calls)

    # ----- 컨텍스트 조각 (사용자 메시지에 들어가는 동적 suffix) -----
    def state_text(self):
        if not self.active:
            return ""
        return "\n".join([
            f"- 분류: {self.category or '(빈값)'}",
            f"- asset_id: {self.asset_id or '없음'}",
            f"- os: {self.os or '없음'}",
            f"- 증상: {self.symptom or '없음'}",
        ])

    def fresh_facts(self):
        """현재 문의의 자산에 대한, 아직 신선한 조회 사실만 돌려준다."""
        if not self.asset_id:
            return None
        entry = self.facts.get(self.asset_id.upper())
        if not entry or time.time() - entry["fetched_at"] > FACT_TTL_SEC:
            return None
        return entry

    def facts_text(self):
        entry = self.fresh_facts()
        if not entry:
            return ""
        lines = [f"- {self.asset_id.upper()}"]
        for name, result in entry["calls"].items():
            lines.append(f"  - {name}: {result}")
        return "\n".join(lines)

    def recent_text(self):
        lines = []
        for t in self.recent:
            lines.append(f"- 사용자: {t['user']}")
            lines.append(f"  챗봇: {t['bot']}")
        return "\n".join(lines)

    def snapshot(self):
        """화면의 단기 메모리 패널에 보여 줄 값."""
        facts = []
        for aid, entry in self.facts.items():
            st = entry["calls"].get("get_asset_status")
            inc = entry["calls"].get("get_known_incidents")
            try:
                st = json.loads(st) if st else None
                inc = json.loads(inc) if inc else None
            except ValueError:
                st = inc = None
            facts.append({
                "asset_id": aid,
                "found": bool(st and st.get("found")),
                "status": st["asset"]["status"] if st and st.get("found") else "",
                "incident_count": inc.get("incident_count", 0) if inc else 0,
                "age_sec": int(time.time() - entry["fetched_at"]),
                "fresh": time.time() - entry["fetched_at"] <= FACT_TTL_SEC,
            })
        return {
            "active": self.active,
            "inputs": len(self.case_text),
            "category": self.category,
            "asset_id": self.asset_id,
            "os": self.os,
            "symptom": self.symptom,
            "score": self.score,
            "facts": facts,
            "recent_turns": len(self.recent),
            "recent_limit": RECENT_TURNS,
        }


@dataclass
class Session:
    sid: str
    user_id: str
    profile: dict
    memory: Memory = field(default_factory=Memory)
    messages: list = field(default_factory=list)     # 화면 복원용 대화 (이 세션의 것)
    busy: bool = False
    usage_total: dict = field(default_factory=lambda: {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0})
