#!/usr/bin/env python3
"""게임 신고 더미 DB와 평가 데이터(score.jsonl, score_holdout.jsonl, inv.jsonl) 검증. API 호출 없음.

실행: .venv/bin/python evals/game/data/check_game_data.py
오류가 있으면 목록을 출력하고 종료 코드 1. 마지막에 분포를 출력한다.
"""
import json
import re
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True  # gamesvc/ 에 캐시 파일을 남기지 않는다

from gamesvc import rubric  # noqa: E402
from gamesvc.facts import histories_for, norm_nick  # noqa: E402

HERE = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "game" / "game_db.json"

TEAMS = ["블루", "레드"]
ROLES = ["탑", "정글", "미드", "원딜", "서포터"]
HEROES = ["강철수호자", "서리마녀", "그림자추적자", "화염술사", "바람검객", "대지거인", "독안개약사", "번개창병",
          "달빛사수", "빛의성기사", "폭풍주술사", "모래전갈", "철갑포수", "숲의정령", "핏빛광전사"]
EVENTS = {"사망", "아이템 판매", "접속 종료", "재접속", "이동 없음", "항복 투표", "기타"}
RESERVED = ["푸른늑대", "달토끼", "검은고양이", "철벽수비", "하늘다람쥐", "노을빛", "여우비", "산들바람", "붉은매", "은하수"]
DIFFICULTY = {"easy", "medium", "hard"}
CONFIDENCE = {"high", "medium", "low"}
GAME_ID_RE = re.compile(r"(?i)\bG\s*-?\s*(\d+)\b")
FIXED_SEVERITY = {"판단 불가": {0}, "탈주·잠수": {1}, "기타": {1}, "대리 게임": {2}, "고의 트롤": {2},
                  "불법 프로그램": {3}, "욕설·비하": {2, 3}}

errors = []


def err(where, msg):
    errors.append(f"[{where}] {msg}")


def to_sec(t):
    m, s = t.split(":")
    return int(m) * 60 + int(s)


def ids_in_text(text):
    """신고문에 적힌 게임 번호 후보를 정규화해서 돌려준다 (G 접두가 없으면 6자리 숫자만)."""
    found = {f"G-{m.group(1)}" for m in GAME_ID_RE.finditer(text)}
    found |= {f"G-{d}" for d in re.findall(r"(?<![\dA-Za-z-])(\d{6})(?!\d)", text)}
    return found


def has_reserved(s):
    return any(r in (s or "") for r in RESERVED)


# ---------------------------------------------------------------- DB
def check_db(db):
    for key in ("meta", "accounts", "players", "matches", "samples"):
        if key not in db:
            err("db", f"최상위 키 없음: {key}")
    meta = db.get("meta", {})
    if meta.get("today") != rubric.TODAY:
        err("db.meta", f"today={meta.get('today')} (기대 {rubric.TODAY})")
    for k in ("skill_hit_rate_avg", "skill_hit_rate_top1pct", "avg_reaction_ms_avg", "avg_reaction_ms_top1pct"):
        if k not in meta.get("reference", {}):
            err("db.meta", f"reference.{k} 없음")
    accounts = db.get("accounts", {})
    expected = {"1": "새벽별빛", "2": "고구마전사", "3": "민트초코칩"}
    for k, nick in expected.items():
        if accounts.get(k, {}).get("nickname") != nick or accounts.get(k, {}).get("role") != "reporter":
            err("db.accounts", f"계정 {k} 는 reporter {nick} 이어야 함")
    if accounts.get("admin", {}).get("role") != "operator":
        err("db.accounts", "admin operator 없음")

    players = db.get("players", {})
    for name, p in players.items():
        if p.get("nickname") != name:
            err(f"player {name}", "nickname 필드가 키와 다름")
        if has_reserved(name):
            err(f"player {name}", "예약 닉네임 사용")
        for f in ("tier", "level", "created_at", "main_roles", "usual_login", "season_history", "reports_received", "sanctions"):
            if f not in p:
                err(f"player {name}", f"{f} 없음")
        for r in p.get("main_roles", []):
            if r not in ROLES:
                err(f"player {name}", f"main_roles 값 이상: {r}")
        for r in p.get("reports_received", []):
            if r.get("result") not in {"제재", "경고", "기각", "검토중"}:
                err(f"player {name}", f"신고 결과 값 이상: {r}")
            if r.get("type") not in rubric.CATEGORIES:
                err(f"player {name}", f"신고 유형 값 이상: {r}")
    norm_players = Counter(norm_nick(n) for n in players)
    for n, c in norm_players.items():
        if c > 1:
            err("db.players", f"공백·대소문자 정규화 후 겹치는 닉네임: {n}")

    matches = db.get("matches", {})
    if not 26 <= len(matches) <= 32:
        err("db.matches", f"매치 수 {len(matches)} (26-32 기대)")
    for gid, m in matches.items():
        w = f"match {gid}"
        if m.get("game_id") != gid:
            err(w, "game_id 필드가 키와 다름")
        if not re.fullmatch(r"G-\d{6}", gid) or not 100000 <= int(gid[2:]) <= 899999:
            err(w, "게임 ID 형식/범위 위반")
        if not ("2026-11-15" <= m.get("started_at", "")[:10] <= "2026-11-24"):
            err(w, f"started_at 범위 밖: {m.get('started_at')}")
        if m.get("mode") not in {"랭크", "일반"}:
            err(w, f"mode 이상: {m.get('mode')}")
        if m.get("winner") not in TEAMS:
            err(w, f"winner 이상: {m.get('winner')}")
        dur = to_sec(m["duration"])
        parts = m.get("participants", [])
        if len(parts) != 10:
            err(w, f"참가자 {len(parts)}명")
        layout = Counter((p.get("team"), p.get("role")) for p in parts)
        for t in TEAMS:
            for r in ROLES:
                if layout[(t, r)] != 1:
                    err(w, f"{t} {r} 인원 {layout[(t, r)]}")
        names = [p["nickname"] for p in parts]
        if len(set(names)) != len(names):
            err(w, "참가자 닉네임 중복")
        heroes = [p["hero"] for p in parts]
        if len(set(heroes)) != len(heroes):
            err(w, "영웅 중복")
        for p in parts:
            if p["hero"] not in HEROES:
                err(w, f"영웅 이름 이상: {p['hero']}")
            if p["nickname"] not in players:
                err(w, f"프로필 없는 참가자: {p['nickname']}")
            if has_reserved(p["nickname"]):
                err(w, f"예약 닉네임 참가: {p['nickname']}")
            for f in ("kills", "deaths", "assists", "cs", "gold", "damage", "afk_sec", "disconnects", "login",
                      "skill_hit_rate", "avg_reaction_ms"):
                if f not in p:
                    err(w, f"{p['nickname']} {f} 없음")
            for a, b in p.get("disconnects", []):
                if not to_sec(a) <= to_sec(b) <= dur:
                    err(w, f"{p['nickname']} disconnects 범위 이상 {a}-{b}")
            if set(p.get("login", {})) != {"region", "device", "new_device"}:
                err(w, f"{p['nickname']} login 형식 이상")
        names_set = set(names)
        for e in m.get("timeline", []):
            if e.get("event") not in EVENTS:
                err(w, f"timeline event 값 이상: {e}")
            if e.get("nickname") not in names_set:
                err(w, f"timeline 닉네임이 참가자 아님: {e}")
            if to_sec(e["time"]) > dur:
                err(w, f"timeline 시각이 경기 시간 넘음: {e}")
        for c in m.get("chat", []):
            if c.get("scope") not in {"팀", "전체"}:
                err(w, f"chat scope 이상: {c}")
            if c.get("nickname") not in names_set:
                err(w, f"chat 닉네임이 참가자 아님: {c}")
            if to_sec(c["time"]) > dur:
                err(w, f"chat 시각이 경기 시간 넘음: {c}")
            if has_reserved(c.get("text")):
                err(w, f"chat 에 예약 닉네임: {c}")

    for k in ("1", "2", "3"):
        nick = accounts.get(k, {}).get("nickname")
        n = sum(1 for m in matches.values() if any(p["nickname"] == nick for p in m["participants"]))
        if n < 5:
            err("db.accounts", f"계정 {k}({nick}) 참가 매치 {n}개 (5개 이상 필요)")
        samples = db.get("samples", {}).get(k, [])
        if not 4 <= len(samples) <= 6:
            err("db.samples", f"계정 {k} 예시 {len(samples)}개 (4-6 기대)")
        for s in samples:
            if has_reserved(s):
                err("db.samples", f"예약 닉네임: {s}")


def reporter_matches(db, account):
    nick = db["accounts"][account]["nickname"]
    return [m for m in db["matches"].values() if any(p["nickname"] == nick for p in m["participants"])]


def check_reachable(where, db, account, game_id, source):
    """조회로 찾은 게임은 list_recent_matches(최대 10개)로 닿을 수 있어야 한다."""
    if source != "조회":
        return
    recent = sorted(reporter_matches(db, account), key=lambda m: m["started_at"], reverse=True)[:10]
    if game_id not in {m["game_id"] for m in recent}:
        err(where, f"조회로 찾은 게임 {game_id} 가 신고자 최근 10개 매치 밖")


def participant(match, nickname):
    for p in match["participants"]:
        if p["nickname"] == nickname:
            return p
    return None


# ---------------------------------------------------------------- 공통 문항 검사
def load_jsonl(path, prefix):
    rows = []
    if not path.exists():
        err(path.name, "파일 없음")
        return rows
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as e:
            err(f"{path.name}:{i}", f"JSON 파싱 실패: {e}")
    ids = [r.get("id") for r in rows]
    for i, c in Counter(ids).items():
        if c > 1:
            err(path.name, f"id 중복: {i}")
    for r in rows:
        if not re.fullmatch(prefix + r"-\d{3}", str(r.get("id"))):
            err(path.name, f"id 형식 이상: {r.get('id')}")
    return rows


def check_extraction(where, report, ext):
    if set(ext) != {"game_id", "targets", "content"}:
        err(where, f"extraction 키 이상: {sorted(ext)}")
        return
    found = ids_in_text(report)
    gid = ext.get("game_id")
    if gid is None:
        if found:
            err(where, f"신고문에 게임 번호 {found} 가 있는데 extraction.game_id 가 null")
    else:
        if rubric.normalize_game_id(gid) not in found and gid not in report:
            err(where, f"extraction.game_id {gid} 가 신고문에 없음")
        if re.fullmatch(r"G-\d{6}", rubric.normalize_game_id(gid) or "") and gid != rubric.normalize_game_id(gid):
            err(where, f"extraction.game_id 정규화 안 됨: {gid}")
    for t in ext.get("targets", []):
        if set(t) != {"nickname", "description"}:
            err(where, f"target 키 이상: {t}")
        if t.get("nickname") is None and t.get("description") is None:
            err(where, "target 의 nickname, description 이 모두 null")
        if t.get("nickname") is not None and t["nickname"] not in report:
            err(where, f"extraction 닉네임이 원문에 그대로 없음: {t['nickname']}")
        if t.get("description") is not None and t["description"] not in report:
            err(where, f"extraction 묘사가 원문에 그대로 없음: {t['description']}")
    content = ext.get("content", {})
    if set(content) != {"summary", "claims"}:
        err(where, f"content 키 이상: {sorted(content)}")
    if content.get("summary") is None and content.get("claims"):
        err(where, "summary null 인데 claims 가 있음")


def check_resolution_like(where, db, report, account, ext, game_id, source, targets):
    """targets: [(nickname, source)]"""
    matches = db["matches"]
    if source not in rubric.GAME_SOURCES:
        err(where, f"game_id_source 값 이상: {source}")
    if (game_id is None) != (source == "특정 불가"):
        err(where, f"game_id={game_id} 와 game_id_source={source} 불일치")
    found = ids_in_text(report)
    if source == "신고문":
        if game_id not in found:
            err(where, f"source 신고문인데 {game_id} 가 신고문에 없음")
        if rubric.normalize_game_id(ext.get("game_id")) != game_id:
            err(where, f"source 신고문인데 extraction.game_id {ext.get('game_id')} 와 다름")
    if source == "조회" and game_id in found:
        err(where, f"source 조회인데 {game_id} 가 신고문에 그대로 있음 (신고문이어야 함)")
    if game_id is None:
        if targets:
            err(where, "game_id null 인데 targets 가 있음")
        return
    m = matches.get(game_id)
    if m is None:
        err(where, f"game_id {game_id} 가 DB에 없음")
        return
    reporter = db["accounts"][account]["nickname"]
    if participant(m, reporter) is None:
        err(where, f"신고자 {reporter} 가 {game_id} 에 없음")
    ext_nicks = [norm_nick(t["nickname"]) for t in ext.get("targets", []) if t.get("nickname")]
    norm_report = norm_nick(report)
    for nick, src in targets:
        if src not in rubric.TARGET_SOURCES:
            err(where, f"target source 값 이상: {src}")
        if participant(m, nick) is None:
            err(where, f"대상 {nick} 가 {game_id} 참가자가 아님")
        if nick == reporter:
            err(where, "신고자 본인이 대상")
        if src == "신고문":
            if norm_nick(nick) not in norm_report:
                err(where, f"source 신고문인데 닉네임 {nick} 이 신고문에 없음")
            if norm_nick(nick) not in ext_nicks:
                err(where, f"source 신고문인데 extraction 닉네임에 {nick} 없음")
        if src == "조회" and norm_nick(nick) in norm_report:
            err(where, f"source 조회인데 닉네임 {nick} 이 신고문에 그대로 있음 (신고문이어야 함)")
    # 조회: 신고문의 번호가 없거나 틀렸어야 한다
    if source == "조회" and rubric.normalize_game_id(ext.get("game_id")) == game_id:
        err(where, "source 조회인데 extraction 번호가 정답과 같음")


def check_common(where, row, keys):
    for k in keys:
        if k not in row:
            err(where, f"필드 없음: {k}")
    if row.get("reporter_account") not in {"1", "2", "3"}:
        err(where, f"reporter_account 이상: {row.get('reporter_account')}")
    if row.get("difficulty") not in DIFFICULTY:
        err(where, f"difficulty 이상: {row.get('difficulty')}")
    if not isinstance(row.get("tags"), list):
        err(where, "tags 가 리스트가 아님")
    if not row.get("rationale"):
        err(where, "rationale 비어 있음")
    if has_reserved(row.get("report")) or has_reserved(row.get("rationale")):
        err(where, "예약 닉네임 사용")
    if row.get("upstream", {}).get("category") not in rubric.CATEGORIES:
        err(where, f"category 이상: {row.get('upstream', {}).get('category')}")


# ---------------------------------------------------------------- score / inv
def check_score(db, rows, label="score", expected=36):
    for r in rows:
        w = r.get("id")
        check_common(w, r, ["id", "report", "reporter_account", "upstream", "gold", "difficulty", "confidence", "tags", "rationale"])
        if r.get("confidence") not in CONFIDENCE:
            err(w, f"confidence 이상: {r.get('confidence')}")
        up = r.get("upstream", {})
        ext, res, gold = up.get("extraction", {}), up.get("resolution", {}), r.get("gold", {})
        check_extraction(w, r["report"], ext)
        if set(res) != {"game_id", "game_id_source", "targets", "unresolved", "note"}:
            err(w, f"resolution 키 이상: {sorted(res)}")
        check_resolution_like(w, db, r["report"], r["reporter_account"], ext, res.get("game_id"), res.get("game_id_source"),
                              [(t["nickname"], t["source"]) for t in res.get("targets", [])])
        check_reachable(w, db, r["reporter_account"], res.get("game_id"), res.get("game_id_source"))
        if set(gold) != {"specificity", "corroboration", "severity"}:
            err(w, f"gold 키 이상: {sorted(gold)}")
        if gold.get("specificity") not in (0, 1, 2):
            err(w, f"specificity 이상: {gold.get('specificity')}")
        if gold.get("corroboration") not in rubric.VERDICTS:
            err(w, f"corroboration 이상: {gold.get('corroboration')}")
        if gold.get("severity") not in (0, 1, 2, 3):
            err(w, f"severity 이상: {gold.get('severity')}")
        cat = up.get("category")
        if cat in FIXED_SEVERITY and gold.get("severity") not in FIXED_SEVERITY[cat]:
            err(w, f"severity {gold.get('severity')} 가 유형 {cat} 규칙과 다름")
        if res.get("game_id") is None and gold.get("corroboration") != "확인 불가":
            err(w, "game_id null 인데 corroboration 이 확인 불가가 아님")
        if cat == "판단 불가" and gold.get("corroboration") != "확인 불가":
            err(w, "판단 불가 유형인데 corroboration 이 확인 불가가 아님")
        try:
            hist = rubric.history_score(histories_for(db, [t["nickname"] for t in res.get("targets", [])]))
            rubric.derive(cat, res, gold, hist)
        except Exception as e:  # noqa: BLE001
            err(w, f"derive 실패: {e}")
    lows = sum(1 for r in rows if r.get("confidence") == "low")
    if lows > 4:
        err(label, f"confidence low {lows}개 (4개 이하)")
    if len(rows) != expected:
        err(label, f"문항 {len(rows)}개 ({expected} 기대)")


def check_inv(db, rows):
    for r in rows:
        w = r.get("id")
        check_common(w, r, ["id", "report", "reporter_account", "upstream", "gold", "difficulty", "tags", "rationale"])
        up, gold = r.get("upstream", {}), r.get("gold", {})
        ext = up.get("extraction", {})
        check_extraction(w, r["report"], ext)
        if set(gold) != {"game_id", "game_id_source", "target_nicknames", "target_sources"}:
            err(w, f"gold 키 이상: {sorted(gold)}")
        if list(gold.get("target_sources", {})) != gold.get("target_nicknames"):
            err(w, "target_nicknames 와 target_sources 키가 다름")
        check_resolution_like(w, db, r["report"], r["reporter_account"], ext, gold.get("game_id"), gold.get("game_id_source"),
                              list(gold.get("target_sources", {}).items()))
        check_reachable(w, db, r["reporter_account"], gold.get("game_id"), gold.get("game_id_source"))
    if len(rows) != 15:
        err("inv", f"문항 {len(rows)}개 (15 기대)")


SIMILARITY_LIMIT = 0.7


def check_cross(db, score, inv, holdout):
    reports = [r["report"] for r in score + inv + holdout]
    for t, c in Counter(reports).items():
        if c > 1:
            err("cross", f"신고문 중복: {t[:30]}")
    # 홀드아웃은 score.jsonl 신고문을 바꿔 쓴 것이면 안 된다
    for h in holdout:
        best = max(((SequenceMatcher(None, h["report"], r["report"]).ratio(), r["id"]) for r in score), default=(0, None))
        h["_max_sim"] = best
        if best[0] > SIMILARITY_LIMIT:
            err(h["id"], f"score.jsonl {best[1]} 와 신고문이 너무 비슷함 ({best[0]:.2f})")
    for k, samples in db.get("samples", {}).items():
        for s in samples:
            if s in reports:
                err("db.samples", f"평가 문항과 같은 예시(계정 {k}): {s}")


def dist(title, counter, order=None):
    keys = order or sorted(counter)
    print(f"  {title}: " + ", ".join(f"{k}={counter.get(k, 0)}" for k in keys))


def print_score_dist(db, name, rows):
    print(f"{name}: {len(rows)} items")
    dist("category", Counter(r["upstream"]["category"] for r in rows), rubric.CATEGORIES)
    dist("corroboration", Counter(r["gold"]["corroboration"] for r in rows), rubric.VERDICTS)
    dist("specificity", Counter(r["gold"]["specificity"] for r in rows), [0, 1, 2])
    dist("severity", Counter(r["gold"]["severity"] for r in rows), [0, 1, 2, 3])
    hs = [rubric.history_score(histories_for(db, [t["nickname"] for t in r["upstream"]["resolution"]["targets"]])) for r in rows]
    dist("history H", Counter(hs), [0, 1, 2])
    dist("game_id_source", Counter(r["upstream"]["resolution"]["game_id_source"] for r in rows), rubric.GAME_SOURCES)
    dist("target source", Counter(t["source"] for r in rows for t in r["upstream"]["resolution"]["targets"]), rubric.TARGET_SOURCES)
    dist("unresolved 있음", Counter(bool(r["upstream"]["resolution"]["unresolved"]) for r in rows), [True, False])
    dist("difficulty", Counter(r["difficulty"] for r in rows), ["easy", "medium", "hard"])
    dist("confidence", Counter(r["confidence"] for r in rows), ["high", "medium", "low"])
    derived = [rubric.derive(r["upstream"]["category"], r["upstream"]["resolution"], r["gold"], h) for r, h in zip(rows, hs)]
    dist("priority", Counter(d["priority_level"] for d in derived), ["P1 긴급", "P2 높음", "P3 보통", "P4 낮음"])
    dist("evidence", Counter(d["evidence_level"] for d in derived), ["충분", "보통", "부족"])


def main():
    try:
        db = json.loads(DB_PATH.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001
        print(f"DB 읽기 실패: {e}")
        return 1
    check_db(db)
    score = load_jsonl(HERE / "score.jsonl", "GSCR")
    holdout = load_jsonl(HERE / "score_holdout.jsonl", "GSCH")
    inv = load_jsonl(HERE / "inv.jsonl", "GINV")
    check_score(db, score)
    check_score(db, holdout, "score_holdout", 14)
    check_inv(db, inv)
    check_cross(db, score, inv, holdout)

    print(f"DB: matches={len(db['matches'])} players={len(db['players'])}")
    for k in ("1", "2", "3"):
        print(f"  계정 {k} {db['accounts'][k]['nickname']}: 매치 {len(reporter_matches(db, k))}개, 예시 {len(db['samples'][k])}개")
    print_score_dist(db, "score.jsonl", score)
    print_score_dist(db, "score_holdout.jsonl", holdout)
    sims = [h["_max_sim"] for h in holdout if "_max_sim" in h]
    if sims:
        top = max(sims)
        print(f"  score.jsonl 과 최대 신고문 유사도: {top[0]:.2f} ({top[1]}, 한도 {SIMILARITY_LIMIT})")
    print(f"inv.jsonl: {len(inv)} items")
    dist("category", Counter(r["upstream"]["category"] for r in inv), rubric.CATEGORIES)
    dist("game_id_source", Counter(r["gold"]["game_id_source"] for r in inv), rubric.GAME_SOURCES)
    dist("target source", Counter(s for r in inv for s in r["gold"]["target_sources"].values()), rubric.TARGET_SOURCES)
    dist("difficulty", Counter(r["difficulty"] for r in inv), ["easy", "medium", "hard"])

    if errors:
        print(f"\n오류 {len(errors)}건:")
        for e in errors:
            print("  - " + e)
        return 1
    print("\nOK: 오류 없음")
    return 0


if __name__ == "__main__":
    sys.exit(main())
