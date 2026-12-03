"""더미 게임 DB 접근과 사실 묶음(조회 사실) 생성. API 호출 없음.

- load_db(): data/game/game_db.json 을 읽는다.
- histories_for(db, nicknames): 대상별 신고·제재 이력 (누적 이력 점수 계산용)
- build_bundle(db, category, resolution): 채점 LLM에 넣을 사실 묶음 (유형별 Context 선별)
"""
import json
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = ROOT / "data" / "game" / "game_db.json"


@lru_cache(maxsize=4)
def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_db(path=None):
    return _load(str(path or DB_PATH))


def norm_nick(s):
    return "".join(str(s or "").split()).lower()


def find_player(db, nickname):
    key = norm_nick(nickname)
    for name, p in db["players"].items():
        if norm_nick(name) == key:
            return p
    return None


def histories_for(db, nicknames):
    out = []
    for n in nicknames or []:
        p = find_player(db, n)
        if p is not None:
            out.append({"nickname": p["nickname"],
                        "reports_received": p.get("reports_received", []),
                        "sanctions": p.get("sanctions", [])})
    return out


# ---------------------------------------------------------------------------
# 사실 묶음: 채점 LLM 입력(마크다운)과 검토 화면용 데이터
# ---------------------------------------------------------------------------
# 유형별로 넣을 섹션 (DESIGN.md §7). 신고·제재 이력은 LLM에 넣지 않고 화면에만 보여준다.
SECTIONS = {
    "욕설·비하":     {"cols": [],                    "timeline": False, "chat": "context", "profile": False},
    "고의 트롤":     {"cols": [],                    "timeline": True,  "chat": "target",  "profile": False},
    "탈주·잠수":     {"cols": ["afk"],               "timeline": True,  "chat": None,      "profile": False},
    "불법 프로그램": {"cols": ["skill"],             "timeline": False, "chat": None,      "profile": False},
    "대리 게임":     {"cols": ["login"],             "timeline": False, "chat": None,      "profile": True},
    "기타":          {"cols": [],                    "timeline": True,  "chat": "target",  "profile": "nickname"},
    "판단 불가":     {"cols": [],                    "timeline": False, "chat": None,      "profile": False},
}


def _fmt_disc(d):
    if not d:
        return "-"
    return ", ".join(f"{a}-{b or '종료'}" for a, b in d)


def _row(p, cols, mark):
    cells = [p["team"], p["role"], p["hero"], f'{mark}{p["nickname"]}',
             f'{p["kills"]}/{p["deaths"]}/{p["assists"]}', str(p["cs"]), str(p["gold"]), str(p["damage"])]
    if "afk" in cols:
        cells += [str(p["afk_sec"]), _fmt_disc(p["disconnects"])]
    if "skill" in cols:
        cells += [f'{p["skill_hit_rate"]:.2f}', str(p["avg_reaction_ms"])]
    if "login" in cols:
        lg = p["login"]
        cells += [lg["region"], lg["device"], "예" if lg.get("new_device") else "아니오"]
    return "| " + " | ".join(cells) + " |"


def build_bundle(db, category, resolution, reporter=None):
    """특정된 게임·대상으로 사실 묶음을 만든다 -> {"markdown": str, "data": dict}."""
    resolution = resolution or {}
    spec = SECTIONS.get(category, SECTIONS["판단 불가"])
    gid = resolution.get("game_id")
    match = db["matches"].get(gid) if gid else None
    targets = [t["nickname"] for t in resolution.get("targets") or []]
    tkeys = {norm_nick(t) for t in targets}
    data = {"game": None, "participants": [], "timeline": [], "chat": [], "profiles": [],
            "histories": histories_for(db, targets), "sections": spec}
    md = []

    if match is None:
        md.append("## 게임 기록\n게임을 특정하지 못해 조회한 게임 기록이 없습니다.")
        return {"markdown": "\n\n".join(md), "data": data}

    rkey = norm_nick(reporter)
    data["game"] = {k: match[k] for k in ("game_id", "started_at", "duration", "mode", "winner")}
    for p in match["participants"]:
        data["participants"].append({**p, "is_target": norm_nick(p["nickname"]) in tkeys,
                                     "is_reporter": bool(reporter) and norm_nick(p["nickname"]) == rkey})

    head = ["팀", "역할", "영웅", "닉네임", "K/D/A", "CS", "골드", "피해량"]
    if "afk" in spec["cols"]:
        head += ["잠수(초)", "접속 끊김"]
    if "skill" in spec["cols"]:
        head += ["스킬 명중률", "평균 반응(ms)"]
    if "login" in spec["cols"]:
        head += ["접속 지역", "기기", "새 기기"]
    lines = [
        "## 게임 기록",
        f'- 게임: {match["game_id"]} · {match["mode"]} · {match["started_at"].replace("T", " ")} 시작 · {match["duration"]} · {match["winner"]} 승',
        f'- 신고 대상(★): {", ".join(targets) if targets else "특정하지 못함"}',
    ]
    me = next((p for p in match["participants"] if reporter and norm_nick(p["nickname"]) == rkey), None)
    if me:
        lines.append(f'- 신고자: {me["nickname"]} ({me["team"]} {me["role"]})')
    lines += [
        "",
        "| " + " | ".join(head) + " |",
        "|" + "---|" * len(head),
    ]
    for p in match["participants"]:
        lines.append(_row(p, spec["cols"], "★" if norm_nick(p["nickname"]) in tkeys else ""))
    if "skill" in spec["cols"]:
        ref = db["meta"]["reference"]
        lines += ["", f'- 기준값: 스킬 명중률 평균 {ref["skill_hit_rate_avg"]:.2f}, 상위 1% {ref["skill_hit_rate_top1pct"]:.2f} / '
                      f'평균 반응 속도 평균 {ref["avg_reaction_ms_avg"]}ms, 상위 1% {ref["avg_reaction_ms_top1pct"]}ms (낮을수록 빠름)']
    md.append("\n".join(lines))

    if spec["timeline"]:
        evs = [e for e in match.get("timeline", []) if norm_nick(e["nickname"]) in tkeys]
        data["timeline"] = evs
        body = "\n".join(f'- {e["time"]} {e["nickname"]} {e["event"]}: {e.get("detail", "")}' for e in evs) or "- 대상의 기록된 이벤트 없음"
        md.append(f"## 대상 타임라인 (게임 전체 이벤트 {len(match.get('timeline', []))}건 중 대상 {len(evs)}건)\n{body}")

    if spec["chat"]:
        chat = match.get("chat", [])
        idx = [i for i, c in enumerate(chat) if norm_nick(c["nickname"]) in tkeys]
        if spec["chat"] == "context":
            keep = sorted({j for i in idx for j in (i - 1, i, i + 1) if 0 <= j < len(chat)})
        else:
            keep = idx
        picked = [{**chat[j], "is_target": j in idx} for j in keep]
        data["chat"] = picked
        body = "\n".join(f'- [{c["time"]} {c["scope"]}] {"★" if c["is_target"] else ""}{c["nickname"]}: {c["text"]}' for c in picked) \
            or "- 대상의 채팅 발언 없음"
        title = "대상 채팅과 앞뒤 맥락" if spec["chat"] == "context" else "대상 채팅"
        md.append(f"## {title} (게임 전체 채팅 {len(chat)}줄 중 대상 발언 {len(idx)}줄, 음성 채팅은 기록되지 않음)\n{body}")

    if spec["profile"]:
        rows = []
        for t in targets:
            p = find_player(db, t)
            if not p:
                continue
            data["profiles"].append(p)
            if spec["profile"] == "nickname":
                rows.append(f'- {p["nickname"]}: 닉네임 "{p["nickname"]}", 계정 생성 {p["created_at"]}')
            else:
                ul = p["usual_login"]
                rows.append(f'- {p["nickname"]}: 현재 티어 {p["tier"]}, 주 포지션 {", ".join(p["main_roles"])}, '
                            f'평소 접속 {ul["region"]} / {ul["device"]}, 시즌 이력 {", ".join(p.get("season_history", [])) or "없음"}, '
                            f'계정 생성 {p["created_at"]}')
        md.append("## 대상 프로필\n" + ("\n".join(rows) or "- 프로필 없음"))

    return {"markdown": "\n\n".join(md), "data": data}
