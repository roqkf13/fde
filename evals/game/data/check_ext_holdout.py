"""ext_holdout.jsonl 정합성 검사 (표준 라이브러리 + gamesvc.rubric만, API 호출 없음).

실행: .venv/bin/python evals/game/data/check_ext_holdout.py
오류가 하나라도 있거나 ext.jsonl 문항과 바이그램 Jaccard >= 0.6인 문항이 있으면 종료 코드 1.
"""
import itertools
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # 저장소 루트
sys.path.insert(0, str(ROOT))
from gamesvc.rubric import CATEGORIES, normalize_game_id  # noqa: E402

HOLD_PATH = HERE / "ext_holdout.jsonl"
EXT_PATH = HERE / "ext.jsonl"
CLS_PATH = HERE / "cls.jsonl"

N_ITEMS = 24
PREFIX = "GEXH"
DIFFS = ("easy", "medium", "hard")
HARD_RANGE = (7, 9)          # 약 1/3
ID_MIN, ID_MAX = 100000, 899999
SIM_THRESHOLD = 0.6

RESERVED_NICKS = ["푸른늑대", "달토끼", "검은고양이", "철벽수비", "하늘다람쥐",
                  "노을빛", "여우비", "산들바람", "붉은매", "은하수"]
BANNED_TERMS = ["리그오브레전드", "리그 오브 레전드", "LoL", "롤토체스", "협곡", "바론", "내셔",
                "소환사", "점멸", "오버워치", "발로란트", "배그", "도타", "칼바람"]
HEROES = ["강철수호자", "서리마녀", "그림자추적자", "화염술사", "바람검객", "대지거인", "독안개약사",
          "번개창병", "달빛사수", "빛의성기사", "폭풍주술사", "모래전갈", "철갑포수", "숲의정령", "핏빛광전사"]

# 신고 행위가 일어난 게임 번호의 원문 표기(gold.game_id가 null이면 None)
NOTATION = {
    "GEXH-001": "G-361820", "GEXH-002": "g-547931", "GEXH-003": "G615284",
    "GEXH-004": "G -260447", "GEXH-005": "게임 번호: 381906", "GEXH-006": "매치ID 507713",
    "GEXH-007": "G-4471028", "GEXH-008": "G-553190", "GEXH-009": "G-684382",
    "GEXH-010": None, "GEXH-011": None, "GEXH-012": "G-702164",
    "GEXH-013": "G-829437", "GEXH-014": "매치 번호는 433650", "GEXH-015": "G- 295518",
    "GEXH-016": None, "GEXH-017": "G-176203", "GEXH-018": "판번호 368021",
    "GEXH-019": "G-485736", "GEXH-020": None, "GEXH-021": "겜 번호 463781",
    "GEXH-022": "G-337452", "GEXH-023": None, "GEXH-024": "G-150927",
}

# 신고문에 나오지만 대상이 아닌 닉네임(피해자·목격자·질문만 한 팀원·칭찬 대상·신고자 본인)
EXCLUDED_NAMES = {
    "GEXH-011": ["월요병환자"],
    "GEXH-013": ["녹슨나침반"],
    "GEXH-014": ["Hyperion"],
    "GEXH-017": ["별헤는밤"],
    "GEXH-018": ["mellow_j"],
    "GEXH-022": ["말랑한구름"],
    "GEXH-024": ["오후의홍차", "콧수염아저씨", "도라지꽃"],
}
EXCLUDE_TAGS = {"victim-excluded", "witness-excluded", "reporter-self-excluded",
                "praised-excluded", "asker-excluded"}

# ext/cls에서 따옴표 없이 쓰였거나 대상이 아닌 이름(자동 추출을 보완)
KNOWN_EXISTING_NAMES = [
    "콩자반", "우유식빵", "꼬마감자", "강된장", "해바라기씨", "밤톨이", "졸린판다", "소금빵러버",
    "라면사리", "보리차", "콩떡", "계란말이",
    "사과농장", "치킨은반반", "귤까먹기", "빨간벽돌", "콩나물국밥", "고등어구이", "야식은치킨", "김치볶음밥",
]

# 요청된 케이스 유형 -> 그 유형으로 인정하는 태그
COVERAGE = {
    "id G- 표준": {"id-standard"},
    "id 소문자": {"id-lowercase"},
    "id 하이픈 없음": {"id-nohyphen"},
    "id 공백": {"id-space"},
    "id 한글 라벨(게임번호/매치/판 번호)": {"id-korean-label", "id-match"},
    "id 자릿수 오류(원문 유지)": {"id-5digit-typo", "id-7digit-typo"},
    "id 두 개(하나는 지난 판)": {"two-ids"},
    "시간 표현만 -> null": {"time-only"},
    "닉네임만": {"single-target"},
    "닉네임 + 역할/영웅": {"nickname-plus-description"},
    "역할/영웅만 묘사": {"description-only"},
    "대상 두 명": {"two-targets"},
    "닉 + 묘사 대상 혼합": {"mixed-nickname-description"},
    "피해자 제외": {"victim-excluded"},
    "목격자 제외": {"witness-excluded"},
    "질문만 한 팀원 제외": {"asker-excluded"},
    "칭찬 대상 제외": {"praised-excluded"},
    "신고자 본인 제외": {"reporter-self-excluded"},
    "행위 없음(content_present false)": {"no-content"},
}

_G_CAND = re.compile(r"[Gg]\s*-?\s*\d+")
_BARE_NUM = re.compile(r"(?<![\dA-Za-z\-])\d{5,7}(?!\d)")

errors = []


def err(where, msg):
    errors.append(f"[{where}] {msg}")


def squash(s):
    return re.sub(r"\s+", "", s or "").lower()


def load(path):
    rows = []
    for ln, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            err(f"{path.name}:{ln}", "빈 줄")
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError as e:
            err(f"{path.name}:{ln}", f"JSON 파싱 실패: {e}")
            continue
        if not isinstance(row, dict):
            err(f"{path.name}:{ln}", "객체가 아님")
            continue
        rows.append(row)
    return rows


def game_id_candidates(text):
    """(원문 조각, 숫자 자릿수) 목록. G 접두 후보와 겹치는 단독 숫자는 한 번만 센다."""
    out, spans = [], []
    for m in _G_CAND.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        out.append((m.group().strip(), len(digits)))
        spans.append(m.span())
    for m in _BARE_NUM.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        out.append((m.group(), len(m.group())))
    return out


def existing_names(ext_rows, cls_rows):
    """(정확히 일치하면 안 되는 문자열 집합, 포함 관계도 보면 안 되는 닉네임 집합)."""
    exact, known = set(), set(KNOWN_EXISTING_NAMES)
    for r in ext_rows:
        known |= set((r.get("gold") or {}).get("target_nicknames") or [])
    for r in ext_rows + cls_rows:
        rep = r.get("report") or ""
        exact |= set(re.findall(r"'([^']+)'", rep))
        exact |= set(re.findall(r"\(([^)]+)\)", rep))
    exact |= known
    return exact, known


def check_game_id(w, rid, report, gold_id, tags):
    cands = game_id_candidates(report)
    if rid not in NOTATION:
        err(w, "NOTATION 표에 항목 없음")
        return
    notation = NOTATION[rid]
    # 범위: 신고문의 모든 번호 후보
    for raw, ndig in cands:
        digits = re.sub(r"\D", "", raw)
        if ndig == 6 and not (ID_MIN <= int(digits) <= ID_MAX):
            err(w, f"허용 범위 밖 게임 번호: {raw!r}")
        if ndig != 6 and digits.startswith("9"):
            err(w, f"자릿수 오류 번호가 9 대역(예시 전용): {raw!r}")

    if gold_id is None:
        if notation is not None:
            err(w, f"gold null인데 NOTATION={notation!r}")
        if cands:
            err(w, f"game_id null인데 신고문에 번호 후보가 있음: {[c for c, _ in cands]}")
        if "no-id" not in tags:
            err(w, "game_id null인데 no-id 태그 없음")
        return
    if not isinstance(gold_id, str) or not gold_id:
        err(w, f"game_id 타입 오류: {gold_id!r}")
        return
    if notation is None or notation not in report:
        err(w, f"NOTATION {notation!r}이 신고문에 원문 그대로 없음")
        return
    ndig = len(re.sub(r"\D", "", notation))
    if ndig == 6:
        if normalize_game_id(notation) != gold_id:
            err(w, f"normalize_game_id({notation!r})={normalize_game_id(notation)!r} != gold {gold_id!r}")
        if not re.fullmatch(r"G-\d{6}", gold_id) or normalize_game_id(gold_id) != gold_id:
            err(w, f"6자리 game_id가 정규형이 아님: {gold_id}")
        elif not (ID_MIN <= int(gold_id[2:]) <= ID_MAX):
            err(w, f"game_id 범위 밖: {gold_id}")
    else:
        if gold_id != notation:
            err(w, f"{ndig}자리 번호는 원문 표기 그대로여야 함: gold {gold_id!r} != {notation!r}")
        if normalize_game_id(notation) != notation:
            err(w, f"자릿수 오류 번호인데 normalize_game_id가 바꿔버림: {normalize_game_id(notation)!r}")
        want = {5: "id-5digit-typo", 7: "id-7digit-typo"}.get(ndig)
        if want is None or want not in tags:
            err(w, f"{ndig}자리 game_id인데 태그({want}) 없음")
    # 후보 중 하나여야 한다
    if gold_id not in {normalize_game_id(raw) for raw, _ in cands} | {raw for raw, _ in cands}:
        err(w, f"gold {gold_id}가 신고문 번호 후보 {[c for c, _ in cands]}에 없음")
    distinct = {normalize_game_id(raw) for raw, _ in cands}
    if len(distinct) > 1 and "two-ids" not in tags:
        err(w, f"번호 후보가 여러 개인데 two-ids 태그 없음: {sorted(distinct)}")
    if len(distinct) == 1 and "two-ids" in tags:
        err(w, "two-ids 태그인데 번호가 하나")
    if "no-id" in tags:
        err(w, "game_id가 있는데 no-id 태그")


def check_rows(rows, exact_existing, known_existing):
    keys = {"id", "report", "upstream", "gold", "difficulty", "tags", "rationale"}
    gold_keys = {"game_id", "target_nicknames", "target_description_only",
                 "content_present", "content_keywords"}
    ids = [r.get("id") for r in rows]
    for i, c in Counter(ids).items():
        if c > 1:
            err("holdout", f"id 중복: {i} x{c}")
    for n, r in enumerate(rows, 1):
        if r.get("id") != f"{PREFIX}-{n:03d}":
            err("holdout", f"{n}번째 줄 id가 {PREFIX}-{n:03d}가 아님: {r.get('id')}")
    if len(rows) != N_ITEMS:
        err("holdout", f"문항 수 {len(rows)} != {N_ITEMS}")

    all_names = Counter()
    for r in rows:
        rid = r.get("id")
        w = f"holdout {rid}"
        if set(r) != keys:
            err(w, f"키 불일치: {sorted(set(r) ^ keys)}")
        report = r.get("report")
        if not isinstance(report, str) or not report.strip():
            err(w, "report가 비어 있음")
            continue
        tags = r.get("tags")
        if not isinstance(tags, list) or not all(isinstance(t, str) and t for t in tags) or len(set(tags)) != len(tags):
            err(w, "tags가 중복 없는 문자열 리스트가 아님")
            tags = []
        if r.get("difficulty") not in DIFFS:
            err(w, f"difficulty 값 오류: {r.get('difficulty')}")
        if not isinstance(r.get("rationale"), str) or not r["rationale"].strip():
            err(w, "rationale가 비어 있음")
        if '"' in report:
            err(w, "report에 큰따옴표가 있음(인용은 작은따옴표로)")
        for nick in RESERVED_NICKS:
            if nick in report:
                err(w, f"예시 전용 닉네임 사용: {nick}")
        for term in BANNED_TERMS:
            if term in report:
                err(w, f"실제 게임 용어 사용: {term}")
        up = r.get("upstream")
        if not isinstance(up, dict) or set(up) != {"category"} or up.get("category") not in CATEGORIES:
            err(w, f"upstream 형식/enum 오류: {up}")
            up = {"category": None}
        g = r.get("gold")
        if not isinstance(g, dict) or set(g) != gold_keys:
            err(w, f"gold 키 불일치: {g}")
            continue

        check_game_id(w, rid, report, g["game_id"], tags)

        # --- targets
        nicks, desc_only = g["target_nicknames"], g["target_description_only"]
        if not isinstance(nicks, list) or not all(isinstance(n, str) and n.strip() for n in nicks):
            err(w, "target_nicknames가 비어 있지 않은 문자열 리스트가 아님")
            nicks = []
        if len(set(nicks)) != len(nicks):
            err(w, "target_nicknames 중복")
        if not isinstance(desc_only, bool):
            err(w, "target_description_only가 bool이 아님")
        excluded = EXCLUDED_NAMES.get(rid, [])
        for n in nicks:
            if n not in report:
                err(w, f"대상 닉네임이 신고문에 원문 그대로 없음: {n!r}")
            if n != n.strip() or n[:1] in "'\"[(「『<" or n[-1:] in "'\"])」』>":
                err(w, f"닉네임에 따옴표/괄호/공백이 남아 있음: {n!r}")
        for n in excluded:
            if n not in report:
                err(w, f"제외 이름이 신고문에 없음: {n!r}")
            if n in nicks:
                err(w, f"제외 이름이 대상 목록에 있음: {n!r}")
        if (EXCLUDE_TAGS & set(tags)) and not excluded:
            err(w, "제외 태그가 있는데 EXCLUDED_NAMES 항목 없음")
        if excluded and not (EXCLUDE_TAGS & set(tags)):
            err(w, "제외 이름이 있는데 제외 태그 없음")
        for n in nicks + excluded:
            all_names[n] += 1
            if any(res in n or n in res for res in RESERVED_NICKS):
                err(w, f"예시 전용 닉네임과 겹침: {n}")
            if n in HEROES:
                err(w, f"닉네임이 영웅 이름: {n}")
            if n in exact_existing:
                err(w, f"ext/cls에 이미 쓰인 이름: {n}")
            for old in known_existing:
                if len(min(n, old, key=len)) >= 2 and (n in old or old in n):
                    err(w, f"ext/cls 닉네임과 포함 관계: {n} ~ {old}")
        if "description-only" in tags and not (desc_only and not nicks):
            err(w, "description-only 태그인데 닉네임이 있거나 description_only false")
        if "mixed-nickname-description" in tags and not (desc_only and nicks):
            err(w, "mixed 태그인데 (닉 있음 + description_only true)가 아님")
        if desc_only and not ({"description-only", "mixed-nickname-description"} & set(tags)):
            err(w, "description_only true인데 description-only/mixed 태그 없음")
        if not nicks and not desc_only and "no-target" not in tags:
            err(w, "대상이 전혀 없는데 no-target 태그 없음")
        if "single-target" in tags and not (len(nicks) == 1 and not desc_only):
            err(w, "single-target 태그인데 닉 대상이 정확히 하나가 아님")
        if "two-targets" in tags and len(nicks) != 2:
            err(w, "two-targets 태그인데 닉 대상이 둘이 아님")
        if "nickname-plus-description" in tags and (len(nicks) != 1 or desc_only):
            err(w, "nickname-plus-description은 닉 하나 + description_only false여야 함")
        if "nickname-space" in tags and not any(" " in n for n in nicks):
            err(w, "nickname-space 태그인데 공백 닉 없음")
        if "nickname-english" in tags and not any(re.search(r"[A-Za-z]", n) for n in nicks):
            err(w, "nickname-english 태그인데 영문 닉 없음")
        if "nickname-special" in tags and not any(re.search(r"[^0-9A-Za-z가-힣 _]", n) for n in nicks):
            err(w, "nickname-special 태그인데 특수문자/자모 닉 없음")

        # --- content
        cp, kws = g["content_present"], g["content_keywords"]
        if not isinstance(cp, bool):
            err(w, "content_present가 bool이 아님")
        if not isinstance(kws, list):
            err(w, "content_keywords가 리스트가 아님")
            kws = []
        if cp:
            if not (2 <= len(kws) <= 4):
                err(w, f"content_keywords 그룹 수 {len(kws)} (2-4여야 함)")
            for gi, grp in enumerate(kws):
                if not isinstance(grp, list) or not grp or not all(isinstance(k, str) and k.strip() for k in grp):
                    err(w, f"키워드 그룹 {gi} 형식 오류: {grp}")
                    continue
                if not any(squash(k) in squash(report) for k in grp):
                    err(w, f"키워드 그룹 {gi}의 어떤 표현도 신고문에 없음: {grp}")
            if "no-content" in tags:
                err(w, "no-content 태그인데 content_present true")
            if up.get("category") == "판단 불가":
                err(w, "행위가 있는데 upstream이 판단 불가")
        else:
            if kws:
                err(w, "content_present false인데 content_keywords가 비어 있지 않음")
            if "no-content" not in tags:
                err(w, "content_present false인데 no-content 태그 없음")
            if up.get("category") != "판단 불가":
                err(w, "행위 서술이 없는데 upstream이 판단 불가가 아님")

    for n, c in all_names.items():
        if c > 1:
            err("holdout", f"닉네임이 여러 문항에 재사용됨: {n} x{c}")
    return all_names


def bigrams(s):
    s = re.sub(r"\s+", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def jaccard(a, b):
    return len(a & b) / len(a | b) if (a or b) else 0.0


def max_sim(rows, others):
    best, high = (0.0, None, None), []
    og = [(o.get("id"), bigrams(o.get("report") or "")) for o in others]
    for r in rows:
        g = bigrams(r.get("report") or "")
        for oid, ogr in og:
            if oid == r.get("id"):
                continue
            j = jaccard(g, ogr)
            if j > best[0]:
                best = (j, r.get("id"), oid)
            if j >= SIM_THRESHOLD:
                high.append((j, r.get("id"), oid))
    return best, high


def main():
    rows = load(HOLD_PATH)
    ext_rows, cls_rows = load(EXT_PATH), load(CLS_PATH)
    exact_existing, known_existing = existing_names(ext_rows, cls_rows)
    names = check_rows(rows, exact_existing, known_existing)

    print(f"ext_holdout.jsonl: {len(rows)}문항, 닉네임(대상+제외) {len(names)}개")
    dc = Counter(r.get("difficulty") for r in rows)
    print("  difficulty:", dict(sorted(dc.items(), key=lambda kv: DIFFS.index(kv[0]) if kv[0] in DIFFS else 9)))
    if not (HARD_RANGE[0] <= dc.get("hard", 0) <= HARD_RANGE[1]):
        err("holdout", f"hard 문항 {dc.get('hard', 0)}개 (약 1/3: {HARD_RANGE})")
    cc = Counter((r.get("upstream") or {}).get("category") for r in rows)
    print("  category:", dict(cc))
    cp = Counter(bool((r.get("gold") or {}).get("content_present")) for r in rows)
    gid = Counter("null" if (r.get("gold") or {}).get("game_id") is None else "id" for r in rows)
    print(f"  content_present: true {cp[True]} / false {cp[False]};  game_id: {dict(gid)}")
    tagc = Counter(t for r in rows for t in r.get("tags") or [])
    print("  coverage:")
    for label, tset in COVERAGE.items():
        hit = [r.get("id") for r in rows if tset & set(r.get("tags") or [])]
        print(f"    {label}: {len(hit)} {hit}")
        if not hit:
            err("holdout", f"커버리지 누락: {label}")
    print("  기타 태그:", {t: c for t, c in tagc.items() if not any(t in s for s in COVERAGE.values())})

    best, high = max_sim(rows, ext_rows)
    print(f"  vs ext.jsonl 최대 바이그램 Jaccard = {best[0]:.3f} ({best[1]} / {best[2]})")
    for j, a, b in high:
        err("similarity", f"{a} ~ {b} = {j:.3f} >= {SIM_THRESHOLD}")
    best_c, _ = max_sim(rows, cls_rows)
    print(f"  vs cls.jsonl 최대 바이그램 Jaccard = {best_c[0]:.3f} ({best_c[1]} / {best_c[2]}) [참고]")
    best_s, high_s = (0.0, None, None), []
    for a, b in itertools.combinations(rows, 2):
        j = jaccard(bigrams(a["report"]), bigrams(b["report"]))
        if j > best_s[0]:
            best_s = (j, a["id"], b["id"])
        if j >= SIM_THRESHOLD:
            high_s.append((j, a["id"], b["id"]))
    print(f"  holdout 내부 최대 바이그램 Jaccard = {best_s[0]:.3f} ({best_s[1]} / {best_s[2]})")
    for j, a, b in high_s:
        err("similarity", f"holdout 내부 {a} ~ {b} = {j:.3f} >= {SIM_THRESHOLD}")

    if errors:
        print(f"\n오류 {len(errors)}건:")
        for e in errors:
            print("  " + e)
        sys.exit(1)
    print("\nOK: 오류 없음")


if __name__ == "__main__":
    main()
