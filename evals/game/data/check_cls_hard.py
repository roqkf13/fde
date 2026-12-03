"""cls_hard.jsonl 정합성 검사 (표준 라이브러리만, API 호출 없음).

실행: .venv/bin/python evals/game/data/check_cls_hard.py
라벨 7종과 예시 전용 닉네임은 gamesvc/DESIGN.md §2, §3에서 읽는다.
오류가 하나라도 있거나 바이그램 Jaccard >= 0.6인 쌍(cls.jsonl 대비, cls_hard 내부)이 있으면 종료 코드 1.
"""
import itertools
import json
import re
import sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]  # 저장소 루트
DESIGN_PATH = ROOT / "gamesvc" / "DESIGN.md"
HARD_PATH = HERE / "cls_hard.jsonl"
BASE_PATH = HERE / "cls.jsonl"

N_ITEMS = 40
LABEL_MIN, LABEL_MAX = 3, 9
ID_MIN, ID_MAX = 100000, 899999
SIM_THRESHOLD = 0.6
KEYS = {"id", "report", "label", "difficulty", "tags", "rationale"}
ID_RE = re.compile(r"^GCLH-(\d{3})$")

# DESIGN.md를 못 읽을 때만 쓰는 값(읽으면 서로 같은지도 확인)
FALLBACK_LABELS = ["욕설·비하", "고의 트롤", "탈주·잠수", "불법 프로그램", "대리 게임", "기타", "판단 불가"]
FALLBACK_RESERVED = ["푸른늑대", "달토끼", "검은고양이", "철벽수비", "하늘다람쥐",
                     "노을빛", "여우비", "산들바람", "붉은매", "은하수"]
# 실제 게임 고유 용어(가상 게임이므로 쓰지 않는다)
BANNED_TERMS = ["리그오브레전드", "리그 오브 레전드", "LoL", "롤토체스", "협곡", "바론", "내셔",
                "소환사", "점멸", "오버워치", "발로란트", "배그", "도타", "칼바람"]
# 규칙 태그 외에 문항의 함정 묶음을 나타내는 태그(문항마다 규칙 태그나 이 중 하나는 있어야 함)
TRAP_GROUP_TAGS = {"non-report-inquiry", "praise", "unclear-act"}
RULE_TAG = re.compile(r"^rule([1-7])-[a-z0-9-]+$")
TAG_FORMAT = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")

_G_CAND = re.compile(r"[Gg]\s*-?\s*\d+")
_BARE_NUM = re.compile(r"(?<![\dA-Za-z\-])\d{5,}(?!\d)")
_QUOTE = re.compile(r"“([^”]+)”")
_RULE_REF = re.compile(r"규칙\s*(\d+)")

errors = []


def err(where, msg):
    errors.append(f"[{where}] {msg}")


def squash(s):
    return re.sub(r"\s+", "", s or "")


# ---------- DESIGN.md에서 기준 읽기 ----------

def design_section(text, num):
    m = re.search(rf"^## {num}\..*?(?=^## \d+\.|\Z)", text, re.M | re.S)
    return m.group(0) if m else ""


def load_design():
    if not DESIGN_PATH.exists():
        err("DESIGN.md", "파일 없음, 내장 기준값 사용")
        return FALLBACK_LABELS, FALLBACK_RESERVED
    text = DESIGN_PATH.read_text(encoding="utf-8")
    labels = []
    for line in design_section(text, 3).splitlines():
        m = re.match(r"^\|\s*([^|]+?)\s*\|\s*[^|]+\|\s*$", line)
        if m and m.group(1) not in ("유형",) and not set(m.group(1)) <= set("-: "):
            labels.append(m.group(1))
    reserved = []
    m = re.search(r"예시 전용 닉네임[^:]*:\s*(.+)$", design_section(text, 2), re.M)
    if m:
        reserved = [s.strip() for s in m.group(1).split(",") if s.strip()]
    if len(labels) != 7:
        err("DESIGN.md", f"§3 표에서 유형 7개를 못 읽음: {labels}")
        labels = FALLBACK_LABELS
    elif labels != FALLBACK_LABELS:
        err("DESIGN.md", f"§3 유형이 내장 기준값과 다름: {labels}")
    if not reserved:
        err("DESIGN.md", "§2 예시 전용 닉네임을 못 읽음")
        reserved = FALLBACK_RESERVED
    elif set(reserved) != set(FALLBACK_RESERVED):
        err("DESIGN.md", f"§2 예시 전용 닉네임이 내장 기준값과 다름: {reserved}")
    return labels, reserved


# ---------- 파일 읽기 ----------

def load(path):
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
    return rows


# ---------- 문항 검사 ----------

def check_game_ids(where, text):
    for m in _G_CAND.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if len(digits) != 6 or not (ID_MIN <= int(digits) <= ID_MAX):
            err(where, f"게임 ID 범위 밖(G-{ID_MIN}..G-{ID_MAX}만 허용): {m.group(0)!r}")
    rest = _G_CAND.sub(" ", text)
    for m in _BARE_NUM.finditer(rest):
        err(where, f"G- 없는 5자리 이상 숫자(게임 번호로 읽힐 수 있음): {m.group(0)!r}")


def check_rationale(where, report, rationale):
    quotes = _QUOTE.findall(rationale)
    if not quotes:
        err(where, "rationale에 “인용구”가 없음")
    rep = squash(report)
    for q in quotes:
        for part in re.split(r"\.\.\.|…", q):
            part = part.strip()
            if part and squash(part) not in rep:
                err(where, f"rationale 인용구가 신고문에 없음: “{part}”")
    nums = [int(n) for n in _RULE_REF.findall(rationale)]
    if not nums and "§3" not in rationale:
        err(where, "rationale에 규칙 번호(규칙 N) 또는 §3 인용이 없음")
    for n in nums:
        if not 1 <= n <= 7:
            err(where, f"존재하지 않는 규칙 번호: 규칙 {n}")


def check_rows(rows, labels, reserved):
    ids = []
    for i, row in enumerate(rows, 1):
        rid = row.get("id")
        where = rid if isinstance(rid, str) else f"line {i}"
        keys = set(row)
        if keys != KEYS:
            missing, extra = KEYS - keys, keys - KEYS
            if missing:
                err(where, f"키 누락: {sorted(missing)}")
            if extra:
                err(where, f"알 수 없는 키: {sorted(extra)}")
        if not isinstance(rid, str) or not ID_RE.match(rid):
            err(where, f"id 형식 오류(GCLH-NNN): {rid!r}")
        ids.append(rid)
        report, rationale = row.get("report"), row.get("rationale")
        if not isinstance(report, str) or not report.strip():
            err(where, "report가 비었거나 문자열이 아님")
            report = ""
        if not isinstance(rationale, str) or not rationale.strip():
            err(where, "rationale이 비었거나 문자열이 아님")
            rationale = ""
        if row.get("label") not in labels:
            err(where, f"라벨이 DESIGN §3 7종이 아님: {row.get('label')!r}")
        if row.get("difficulty") != "hard":
            err(where, f"difficulty는 hard여야 함: {row.get('difficulty')!r}")
        tags = row.get("tags")
        if not isinstance(tags, list) or not tags or not all(isinstance(t, str) for t in tags):
            err(where, "tags는 비어 있지 않은 문자열 목록이어야 함")
            tags = []
        if len(set(tags)) != len(tags):
            err(where, f"중복 태그: {tags}")
        for t in tags:
            if not TAG_FORMAT.match(t):
                err(where, f"태그 형식 오류(소문자-하이픈): {t!r}")
            if t.startswith("rule") and not RULE_TAG.match(t):
                err(where, f"규칙 태그 형식 오류(rule1-7-설명): {t!r}")
        if not any(RULE_TAG.match(t) or t in TRAP_GROUP_TAGS for t in tags):
            err(where, f"규칙 태그나 판단 불가 함정 태그가 없음: {tags}")
        for name in reserved:
            if name in report or name in rationale:
                err(where, f"예시 전용 닉네임 사용: {name}")
        for term in BANNED_TERMS:
            if term in report:
                err(where, f"실제 게임 용어 사용: {term}")
        check_game_ids(where, report)
        check_rationale(where, report, rationale)

    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        err("ids", f"중복 id: {dup}")
    expected = [f"GCLH-{n:03d}" for n in range(1, len(rows) + 1)]
    if ids != expected and not dup:
        err("ids", "id가 GCLH-001부터 순서대로가 아님")
    if len(rows) != N_ITEMS:
        err("count", f"문항 수 {len(rows)} (기대 {N_ITEMS})")

    lc = Counter(r.get("label") for r in rows)
    for lab in labels:
        if not LABEL_MIN <= lc.get(lab, 0) <= LABEL_MAX:
            err("label-count", f"{lab}: {lc.get(lab, 0)} (허용 {LABEL_MIN}-{LABEL_MAX})")
    reports = [squash(r.get("report")) for r in rows]
    for k, v in Counter(reports).items():
        if v > 1:
            err("report", f"같은 신고문 {v}개: {k[:30]}")
    return lc


# ---------- 유사도 ----------

def bigrams(s):
    s = re.sub(r"\s+", "", s or "")
    return {s[i:i + 2] for i in range(len(s) - 1)} or {s}


def jaccard(a, b):
    return len(a & b) / len(a | b) if (a or b) else 0.0


def similarity(hard, base):
    hg = [(r.get("id"), bigrams(r.get("report"))) for r in hard]
    bg = [(r.get("id"), bigrams(r.get("report"))) for r in base]
    within = (0.0, None, None)
    for (ia, ga), (ib, gb) in itertools.combinations(hg, 2):
        j = jaccard(ga, gb)
        if j > within[0]:
            within = (j, ia, ib)
        if j >= SIM_THRESHOLD:
            err("similarity", f"cls_hard 내부 {ia} / {ib} = {j:.3f}")
    cross = (0.0, None, None)
    for ia, ga in hg:
        for ib, gb in bg:
            j = jaccard(ga, gb)
            if j > cross[0]:
                cross = (j, ia, ib)
            if j >= SIM_THRESHOLD:
                err("similarity", f"cls.jsonl 대비 {ia} / {ib} = {j:.3f}")
    return within, cross


# ---------- 출력 ----------

def main():
    labels, reserved = load_design()
    hard = load(HARD_PATH)
    base = load(BASE_PATH)
    lc = check_rows(hard, labels, reserved)
    within, cross = similarity(hard, base)

    print(f"cls_hard.jsonl: {len(hard)}문항 (비교 기준 cls.jsonl {len(base)}문항)")
    print("라벨 분포:")
    for lab in labels:
        print(f"  {lab}: {lc.get(lab, 0)}")
    rule_items = Counter()
    for r in hard:
        for n in {RULE_TAG.match(t).group(1) for t in r.get("tags", []) if RULE_TAG.match(t)}:
            rule_items[n] += 1
    print("규칙별 문항 수(한 문항이 여러 규칙에 걸칠 수 있음):")
    for n in map(str, range(1, 8)):
        print(f"  규칙 {n}: {rule_items.get(n, 0)}")
    trap = sum(1 for r in hard if TRAP_GROUP_TAGS & set(r.get("tags", [])))
    print(f"  판단 불가 함정(non-report-inquiry/praise/unclear-act): {trap}")
    tc = Counter(t for r in hard for t in r.get("tags", []))
    print("태그 분포:")
    for t, c in sorted(tc.items(), key=lambda x: (-x[1], x[0])):
        print(f"  {t}: {c}")
    print("바이그램 Jaccard 최댓값:")
    print(f"  cls_hard 내부: {within[0]:.3f} ({within[1]} / {within[2]})")
    print(f"  cls.jsonl 대비: {cross[0]:.3f} ({cross[1]} / {cross[2]})")

    if errors:
        print(f"\n오류 {len(errors)}건:")
        for e in errors:
            print("  " + e)
        sys.exit(1)
    print("\nOK: 오류 없음")


if __name__ == "__main__":
    main()
