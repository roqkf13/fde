"""조회 도구 실행부 (더미 DB). 신고자 닉네임은 서버 세션에서 주입한다.

신고자는 자기가 참가한 게임만 조회할 수 있다(로그인 상태값으로 DB 접근 범위를 제한).
"""
import json

from .facts import load_db, norm_nick
from .rubric import normalize_game_id


def _participant_brief(p):
    return {"nickname": p["nickname"], "team": p["team"], "role": p["role"], "hero": p["hero"]}


def _joined(match, reporter):
    key = norm_nick(reporter)
    return any(norm_nick(p["nickname"]) == key for p in match["participants"])


def recent_matches(db, reporter, limit=5):
    key = norm_nick(reporter)
    rows = []
    for m in db["matches"].values():
        me = next((p for p in m["participants"] if norm_nick(p["nickname"]) == key), None)
        if me:
            rows.append((m, me))
    rows.sort(key=lambda r: r[0]["started_at"], reverse=True)
    out = []
    for m, me in rows[: max(1, min(int(limit or 5), 10))]:
        out.append({
            "game_id": m["game_id"], "started_at": m["started_at"], "mode": m["mode"], "duration": m["duration"],
            "my_team": me["team"], "my_role": me["role"], "my_hero": me["hero"],
            "result": "승" if m["winner"] == me["team"] else "패",
            "participants": [_participant_brief(p) for p in m["participants"]],
        })
    return out


def _similar_ids(db, game_id):
    digits = "".join(ch for ch in str(game_id) if ch.isdigit())
    out = []
    for gid in db["matches"]:
        d = gid[2:]
        if len(digits) == len(d) and sum(a != b for a, b in zip(digits, d)) == 1:
            out.append(gid)
        elif abs(len(digits) - len(d)) == 1 and (d.startswith(digits) or digits.startswith(d) or d.endswith(digits) or digits.endswith(d)):
            out.append(gid)
    return out[:5]


def get_match(db, reporter, game_id):
    gid = normalize_game_id(game_id)
    m = db["matches"].get(gid)
    if m is None or not _joined(m, reporter):
        cands = [c for c in _similar_ids(db, game_id) if _joined(db["matches"][c], reporter)]
        reason = "DB에 없는 게임 번호" if m is None else "신고자가 참가하지 않은 게임"
        return {"error": f"{reason}: {game_id}", "similar_game_ids_of_reporter": cands}, True
    return {
        "game_id": m["game_id"], "started_at": m["started_at"], "duration": m["duration"],
        "mode": m["mode"], "winner": m["winner"],
        "participants": [{**_participant_brief(p), "kda": f'{p["kills"]}/{p["deaths"]}/{p["assists"]}',
                          "afk_sec": p["afk_sec"], "disconnects": p["disconnects"]} for p in m["participants"]],
        "timeline": m["timeline"],
    }, False


def get_chat_log(db, reporter, game_id, nickname=None):
    gid = normalize_game_id(game_id)
    m = db["matches"].get(gid)
    if m is None or not _joined(m, reporter):
        return {"error": f"조회할 수 없는 게임 번호: {game_id}"}, True
    lines = m.get("chat", [])
    if nickname:
        key = norm_nick(nickname)
        lines = [c for c in lines if norm_nick(c["nickname"]) == key]
    return {"game_id": gid, "nickname": nickname, "count": len(lines), "lines": lines,
            "note": "음성 채팅은 기록되지 않습니다."}, False


def execute(reporter, name, tool_input, db=None):
    """도구 실행 -> (json 문자열, is_error)."""
    db = db or load_db()
    try:
        if name == "list_recent_matches":
            out, err = {"matches": recent_matches(db, reporter, tool_input.get("limit", 5))}, False
        elif name == "get_match":
            out, err = get_match(db, reporter, tool_input["game_id"])
        elif name == "get_chat_log":
            out, err = get_chat_log(db, reporter, tool_input["game_id"], tool_input.get("nickname"))
        else:
            out, err = {"error": f"알 수 없는 도구: {name}"}, True
    except Exception as e:  # 도구 실패는 모델에 오류로 돌려주고 루프는 계속한다
        out, err = {"error": f"{type(e).__name__}: {e}"}, True
    return json.dumps(out, ensure_ascii=False), err
