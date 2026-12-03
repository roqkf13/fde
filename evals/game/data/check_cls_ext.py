"""cls.jsonl / ext.jsonl 정합성 검사 (표준 라이브러리만, API 호출 없음).

실행: .venv/bin/python evals/game/data/check_cls_ext.py
오류가 하나라도 있거나 유사 문항 쌍(바이그램 Jaccard > 0.6)이 있으면 종료 코드 1.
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

CLS_PATH = HERE / "cls.jsonl"
EXT_PATH = HERE / "ext.jsonl"
PROMPTS_PATH = ROOT / "gamesvc" / "prompts.py"

CLS_LABEL_COUNTS = {"욕설·비하": 14, "고의 트롤": 13, "탈주·잠수": 12, "불법 프로그램": 11,
                    "대리 게임": 10, "기타": 11, "판단 불가": 9}
CLS_DIFF_COUNTS = {"easy": 28, "medium": 28, "hard": 24}   # 35% / 35% / 30%
EXT_DIFF_COUNTS = {"easy": 15, "medium": 20, "hard": 15}   # 30% / 40% / 30%
CLS_N, EXT_N = 80, 50
DIFFS = ("easy", "medium", "hard")

RESERVED_NICKS = ["푸른늑대", "달토끼", "검은고양이", "철벽수비", "하늘다람쥐",
                  "노을빛", "여우비", "산들바람", "붉은매", "은하수"]
# 실제 게임 고유 용어(가상 게임이므로 쓰지 않는다)
BANNED_TERMS = ["리그오브레전드", "리그 오브 레전드", "LoL", "롤토체스", "협곡", "바론", "내셔",
                "소환사", "점멸", "오버워치", "발로란트", "배그", "도타", "칼바람"]
ID_MIN, ID_MAX = 100000, 899999
SIM_THRESHOLD = 0.6

# 판단 불가에 꼭 있어야 하는 유형(태그)
CLS_UNDECIDABLE_REQUIRED = {"empty", "matchmaking", "luck-complaint", "rule4-skill-complaint",
                            "own-account-hacked", "payment-inquiry", "plain-bug-report"}
CLS_RULE_PREFIXES = [f"rule{i}" for i in range(1, 8)]
EXT_REQUIRED_TAGS = {
    "id-standard", "id-lowercase", "id-space", "id-korean-label", "id-match", "id-5digit-typo",
    "id-7digit-typo", "two-ids", "no-id", "time-only", "single-target", "two-targets",
    "description-only", "nickname-plus-description", "mixed-nickname-description",
    "victim-excluded", "witness-excluded", "reporter-self-excluded", "no-target", "no-content",
    "nickname-space", "nickname-english", "nickname-special",
}

# 신고문 안의 게임 번호 후보: G 접두(대소문자, 공백/하이픈 허용) + 숫자, 또는 5-7자리 단독 숫자
_G_CAND = re.compile(r"[Gg]\s*-?\s*\d+")
_BARE_NUM = re.compile(r"(?<![\dA-Za-z\-])\d{5,7}(?!\d)")

errors = []


def err(where, msg):
    errors.append(f"[{where}] {msg}")


def squash(s):
    return re.sub(r"\s+", "", s or "").lower()


def load(path, prefix):
    rows = []
    if not path.exists():
        err(path.name, "파일 없음")
        return rows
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
    ids = [r.get("id") for r in rows]
    for i, c in Counter(ids).items():
        if c > 1:
            err(path.name, f"id 중복: {i} x{c}")
    for n, r in enumerate(rows, 1):
        if r.get("id") != f"{prefix}-{n:03d}":
            err(path.name, f"{n}번째 줄 id가 {prefix}-{n:03d}가 아님: {r.get('id')}")
    return rows


def game_id_candidates(text):
    """(원문 조각, 숫자 자릿수) 목록. G 접두 후보와 겹치는 단독 숫자는 한 번만 센다."""
    out, spans = [], []
    for m in _G_CAND.finditer(text):
        digits = re.sub(r"\D", "", m.group())
        out.append((m.group(), len(digits)))
        spans.append(m.span())
    for m in _BARE_NUM.finditer(text):
        if any(a <= m.start() < b for a, b in spans):
            continue
        out.append((m.group(), len(m.group())))
    return out


def check_common(where, row):
    report = row.get("report")
    if not isinstance(report, str) or not report.strip():
        err(where, "report가 비어 있음")
        return
    for nick in RESERVED_NICKS:
        if nick in report:
            err(where, f"예시 전용 닉네임 사용: {nick}")
    for term in BANNED_TERMS:
        if term in report:
            err(where, f"실제 게임 용어 사용: {term}")
    if '"' in report:
        err(where, "report에 큰따옴표가 있음(인용은 작은따옴표로)")
    for raw, ndig in game_id_candidates(report):
        digits = re.sub(r"\D", "", raw)
        if ndig == 6:
            v = int(digits)
            if not (ID_MIN <= v <= ID_MAX):
                err(where, f"허용 범위 밖 게임 번호: {raw!r}")
        elif digits.startswith("9"):
            err(where, f"오타 번호가 G-9xxxxx(예시 전용) 대역: {raw!r}")
    tags = row.get("tags")
    if not isinstance(tags, list) or not all(isinstance(t, str) and t for t in tags):
        err(where, "tags가 문자열 리스트가 아님")
    elif len(set(tags)) != len(tags):
        err(where, "tags 중복")
    if row.get("difficulty") not in DIFFS:
        err(where, f"difficulty 값 오류: {row.get('difficulty')}")
    if not isinstance(row.get("rationale"), str) or not row["rationale"].strip():
        err(where, "rationale가 비어 있음")


# ---------------------------------------------------------------------------
# cls
# ---------------------------------------------------------------------------

def check_cls(rows):
    keys = {"id", "report", "label", "difficulty", "tags", "rationale"}
    for r in rows:
        w = f"cls {r.get('id')}"
        if set(r) != keys:
            err(w, f"키 불일치: {sorted(set(r) ^ keys)}")
        check_common(w, r)
        if r.get("label") not in CATEGORIES:
            err(w, f"label enum 밖: {r.get('label')}")
        rat = r.get("rationale") or ""
        quotes = re.findall(r"“([^”]+)”", rat)
        if not quotes:
            err(w, "rationale에 “인용” 없음")
        elif not any(all(squash(seg) in squash(r.get("report")) for seg in re.split(r"\.\.\.|…", q) if seg.strip())
                     for q in quotes):
            err(w, f"rationale 인용이 report에 없음: {quotes}")
        tags = r.get("tags") or []
        if r.get("difficulty") == "hard":
            if not any(t.startswith("rule") or t == "implied-no-keyword" or t.startswith("other-")
                       or t in {"own-account-hacked", "plain-bug-report"} for t in tags):
                err(w, f"hard 문항에 경계 규칙/암시 태그 없음: {tags}")
            if not re.search(r"규칙\s*\d|정의|§3", rat):
                err(w, "hard rationale에 적용 규칙 언급 없음")
        for t in tags:
            m = re.match(r"rule(\d)", t)
            if m and m.group(1) not in "1234567":
                err(w, f"없는 규칙 태그: {t}")

    if len(rows) != CLS_N:
        err("cls", f"문항 수 {len(rows)} != {CLS_N}")
    lc = Counter(r.get("label") for r in rows)
    for lab, n in CLS_LABEL_COUNTS.items():
        if lc.get(lab, 0) != n:
            err("cls", f"label {lab}: {lc.get(lab, 0)} != {n}")
    dc = Counter(r.get("difficulty") for r in rows)
    for d, n in CLS_DIFF_COUNTS.items():
        if dc.get(d, 0) != n:
            err("cls", f"difficulty {d}: {dc.get(d, 0)} != {n}")

    hard_tags = [t for r in rows if r.get("difficulty") == "hard" for t in r.get("tags", [])]
    for p in CLS_RULE_PREFIXES:
        if not any(t.startswith(p + "-") for t in hard_tags):
            err("cls", f"hard 문항 중 {p} 태그가 없음")
    if "implied-no-keyword" not in hard_tags:
        err("cls", "hard 문항 중 implied-no-keyword 없음")
    und_tags = {t for r in rows if r.get("label") == "판단 불가" for t in r.get("tags", [])}
    missing = CLS_UNDECIDABLE_REQUIRED - und_tags
    if missing:
        err("cls", f"판단 불가에 없는 하위 유형: {sorted(missing)}")
    return lc, dc


# ---------------------------------------------------------------------------
# ext
# ---------------------------------------------------------------------------

def check_game_id(w, report, gold_id, tags):
    cands = game_id_candidates(report)
    distinct = {normalize_game_id(raw) for raw, _ in cands}
    if gold_id is None:
        if cands:
            err(w, f"game_id가 null인데 신고문에 번호 후보가 있음: {[c for c, _ in cands]}")
        if "no-id" not in tags:
            err(w, "game_id null인데 no-id 태그 없음")
        return
    if not isinstance(gold_id, str) or not gold_id:
        err(w, f"game_id 타입 오류: {gold_id!r}")
        return
    normalized = {normalize_game_id(raw.strip()) for raw, _ in cands}
    if gold_id not in normalized and gold_id not in report:
        err(w, f"game_id {gold_id}가 신고문의 어떤 번호({[c for c, _ in cands]})의 정규화 값/원문과도 다름")
    m = re.fullmatch(r"G-(\d+)", gold_id)
    ndig = len(re.sub(r"\D", "", gold_id))
    if m and ndig == 6:
        if not (ID_MIN <= int(m.group(1)) <= ID_MAX):
            err(w, f"game_id 범위 밖: {gold_id}")
        if normalize_game_id(gold_id) != gold_id:
            err(w, f"game_id가 정규형이 아님: {gold_id}")
    else:
        # 자릿수가 6이 아니면 원문 표기 그대로여야 한다
        if gold_id not in report:
            err(w, f"6자리가 아닌 game_id는 원문 표기 그대로여야 함: {gold_id}")
        want = "id-5digit-typo" if ndig == 5 else "id-7digit-typo" if ndig == 7 else None
        if want is None or want not in tags:
            err(w, f"{ndig}자리 game_id인데 태그({want}) 없음")
    if len(distinct) > 1 and "two-ids" not in tags:
        err(w, f"번호 후보가 여러 개인데 two-ids 태그 없음: {sorted(distinct)}")
    if len(distinct) == 1 and "two-ids" in tags:
        err(w, "two-ids 태그인데 번호가 하나")
    if "no-id" in tags:
        err(w, "game_id가 있는데 no-id 태그")


def check_ext(rows):
    keys = {"id", "report", "upstream", "gold", "difficulty", "tags", "rationale"}
    gold_keys = {"game_id", "target_nicknames", "target_description_only",
                 "content_present", "content_keywords"}
    all_tags = set()
    for r in rows:
        w = f"ext {r.get('id')}"
        if set(r) != keys:
            err(w, f"키 불일치: {sorted(set(r) ^ keys)}")
        check_common(w, r)
        report = r.get("report") or ""
        tags = r.get("tags") or []
        all_tags |= set(tags)
        up = r.get("upstream")
        if not isinstance(up, dict) or set(up) != {"category"} or up.get("category") not in CATEGORIES:
            err(w, f"upstream 형식/enum 오류: {up}")
            up = {"category": None}
        g = r.get("gold")
        if not isinstance(g, dict) or set(g) != gold_keys:
            err(w, f"gold 키 불일치: {g if not isinstance(g, dict) else sorted(set(g) ^ gold_keys)}")
            continue

        check_game_id(w, report, g["game_id"], tags)

        # --- targets
        nicks = g["target_nicknames"]
        desc_only = g["target_description_only"]
        if not isinstance(nicks, list) or not all(isinstance(n, str) and n.strip() for n in nicks):
            err(w, "target_nicknames가 비어 있지 않은 문자열 리스트가 아님")
            nicks = []
        if len(set(nicks)) != len(nicks):
            err(w, "target_nicknames 중복")
        for n in nicks:
            if n not in report:
                err(w, f"닉네임이 신고문에 원문 그대로 없음: {n!r}")
            if n != n.strip() or n[:1] in "'\"[(「『<" or n[-1:] in "'\"])」』>":
                err(w, f"닉네임에 따옴표/괄호/공백이 남아 있음: {n!r}")
            if any(res in n for res in RESERVED_NICKS):
                err(w, f"예시 전용 닉네임: {n}")
        if not isinstance(desc_only, bool):
            err(w, "target_description_only가 bool이 아님")
        # 묘사 일관성: 태그와 gold 값이 서로 맞아야 한다
        if "description-only" in tags and not (desc_only and not nicks):
            err(w, "description-only 태그인데 닉네임이 있거나 description_only가 false")
        if "mixed-nickname-description" in tags and not (desc_only and nicks):
            err(w, "mixed 태그인데 (닉네임 있음 + description_only true)가 아님")
        if desc_only and not ({"description-only", "mixed-nickname-description"} & set(tags)):
            err(w, "description_only true인데 description-only/mixed 태그 없음")
        if not nicks and not desc_only and "no-target" not in tags:
            err(w, "대상이 전혀 없는데 no-target 태그 없음")
        if "no-target" in tags and (nicks or desc_only):
            err(w, "no-target 태그인데 대상이 있음")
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
        if "nickname-special" in tags and not any(re.search(r"[^0-9A-Za-z가-힣 ]", n) for n in nicks):
            err(w, "nickname-special 태그인데 특수문자/자모 닉 없음")
        # 제외해야 할 이름(피해자·목격자·본인·칭찬)이 있다는 태그면 대상이 아닌 이름이 신고문에 있어야 한다
        if {"victim-excluded", "witness-excluded", "reporter-self-excluded", "praised-excluded"} & set(tags):
            names = set(re.findall(r"'([^']+)'", report)) | set(re.findall(r"\(([^)]+)\)", report))
            if not (names - set(nicks)):
                err(w, "제외 대상 태그가 있는데 대상 밖의 이름이 신고문에 없음")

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
        else:
            if kws:
                err(w, "content_present false인데 content_keywords가 비어 있지 않음")
            if "no-content" not in tags:
                err(w, "content_present false인데 no-content 태그 없음")
            if up.get("category") != "판단 불가":
                err(w, "행위 서술이 없는데 upstream이 판단 불가가 아님")
        if up.get("category") == "판단 불가" and cp:
            err(w, "upstream 판단 불가인데 content_present true (행위가 있으면 유형이 정해져야 함)")

    if len(rows) != EXT_N:
        err("ext", f"문항 수 {len(rows)} != {EXT_N}")
    dc = Counter(r.get("difficulty") for r in rows)
    for d, n in EXT_DIFF_COUNTS.items():
        if dc.get(d, 0) != n:
            err("ext", f"difficulty {d}: {dc.get(d, 0)} != {n}")
    missing = EXT_REQUIRED_TAGS - all_tags
    if missing:
        err("ext", f"커버리지 태그 누락: {sorted(missing)}")
    cc = Counter((r.get("upstream") or {}).get("category") for r in rows)
    return dc, cc


# ---------------------------------------------------------------------------
# 유사도
# ---------------------------------------------------------------------------

def bigrams(s):
    s = re.sub(r"\s+", "", s)
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def jaccard(a, b):
    return len(a & b) / len(a | b) if (a or b) else 0.0


def similarity_report(name, rows):
    grams = [(r.get("id"), bigrams(r.get("report") or "")) for r in rows]
    best, high = (0.0, None, None), []
    for (ia, ga), (ib, gb) in itertools.combinations(grams, 2):
        j = jaccard(ga, gb)
        if j > best[0]:
            best = (j, ia, ib)
        if j > SIM_THRESHOLD:
            high.append((j, ia, ib))
    print(f"  {name}: 최대 바이그램 Jaccard = {best[0]:.3f} ({best[1]} / {best[2]})")
    for j, ia, ib in sorted(high, reverse=True):
        print(f"    > {SIM_THRESHOLD}: {ia} / {ib} = {j:.3f}")
    return high


def prompt_overlap(rows_by_file):
    """프롬프트 few-shot 신고문과 너무 비슷한 문항(평가 누수) 확인."""
    if not PROMPTS_PATH.exists():
        return []
    shots = re.findall(r"^신고문: (.+)$", PROMPTS_PATH.read_text(encoding="utf-8"), re.M)
    shot_grams = [bigrams(s) for s in shots]
    high, best = [], (0.0, None)
    for name, rows in rows_by_file.items():
        for r in rows:
            g = bigrams(r.get("report") or "")
            for si, sg in enumerate(shot_grams):
                j = jaccard(g, sg)
                if j > best[0]:
                    best = (j, f"{r.get('id')} vs few-shot #{si + 1}")
                if j > SIM_THRESHOLD:
                    high.append((j, r.get("id"), shots[si][:40]))
    print(f"  few-shot 대비 최대 Jaccard = {best[0]:.3f} ({best[1]})")
    for j, i, s in high:
        print(f"    > {SIM_THRESHOLD}: {i} ~ '{s}...' = {j:.3f}")
    return high


def main():
    cls_rows = load(CLS_PATH, "GCLS")
    ext_rows = load(EXT_PATH, "GEXT")
    lc, cdc = check_cls(cls_rows)
    edc, ecc = check_ext(ext_rows)

    print("cls.jsonl")
    print("  label:", dict(lc))
    print("  difficulty:", dict(cdc))
    print("ext.jsonl")
    print("  upstream.category:", dict(ecc))
    print("  difficulty:", dict(edc))
    g = [r["gold"] for r in ext_rows if isinstance(r.get("gold"), dict)]
    print("  game_id null:", sum(x["game_id"] is None for x in g),
          "| 대상 없음:", sum(not x["target_nicknames"] and not x["target_description_only"] for x in g),
          "| description_only:", sum(bool(x["target_description_only"]) for x in g),
          "| 닉 2명:", sum(len(x["target_nicknames"]) == 2 for x in g),
          "| content 없음:", sum(not x["content_present"] for x in g))
    print("유사도")
    high = similarity_report("cls", cls_rows) + similarity_report("ext", ext_rows)
    high += prompt_overlap({"cls": cls_rows, "ext": ext_rows})

    if errors:
        print(f"\n오류 {len(errors)}개")
        for e in errors:
            print("  -", e)
    if errors or high:
        sys.exit(1)
    print("\nOK: 오류 없음, 유사 문항 쌍 없음")


if __name__ == "__main__":
    main()
