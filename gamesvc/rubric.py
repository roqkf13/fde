"""채점 규칙 중 코드가 계산하는 부분 (API 호출 없음, 서비스와 평가가 같이 쓴다).

LLM은 행위 구체성(E3), 기록 대조(E4), 심각도(S)만 판단한다.
게임 특정(E1), 대상 특정(E2), 누적 이력(H), 합계, 등급, 보완 필요 여부는 여기서 규칙으로 계산한다.
"""
import re
from datetime import date

CATEGORIES = ["욕설·비하", "고의 트롤", "탈주·잠수", "불법 프로그램", "대리 게임", "기타", "판단 불가"]
SEVERITY_ORDER = ["불법 프로그램", "대리 게임", "욕설·비하", "고의 트롤", "탈주·잠수", "기타"]
VERDICTS = ["확인됨", "일부 확인", "확인 불가", "기록과 다름"]
VERDICT_SCORE = {"확인됨": 2, "일부 확인": 1, "확인 불가": 0, "기록과 다름": 0}
GAME_SOURCES = ["신고문", "조회", "특정 불가"]
TARGET_SOURCES = ["신고문", "조회"]
NOT_DISMISSED = {"제재", "경고", "검토중"}
TODAY = "2026-11-24"

EVIDENCE_LEVELS = [(7, "충분"), (4, "보통"), (0, "부족")]
PRIORITY_LEVELS = [(6, "P1 긴급"), (4, "P2 높음"), (2, "P3 보통"), (0, "P4 낮음")]

_GAME_ID = re.compile(r"(?i)\bG\s*-?\s*(\d{6})\b")


def normalize_game_id(s):
    """'g482019', 'G 482019', 'G-482019' -> 'G-482019'. 6자리 숫자만 있으면 그것도 정규화. 못 읽으면 원문 그대로, 비면 None."""
    if s is None:
        return None
    s = str(s).strip()
    if not s:
        return None
    m = _GAME_ID.search(s)
    if m:
        return f"G-{m.group(1)}"
    # 게임 ID 필드에 "게임번호 482019", "매치 482019"처럼 접두어 없이 숫자만 온 경우
    m = re.search(r"(?<!\d)(\d{6})(?!\d)", s)
    if m and not re.search(r"(?i)G\s*-?\s*\d", s):
        return f"G-{m.group(1)}"
    return s


def game_score(resolution):
    src = (resolution or {}).get("game_id_source")
    if not (resolution or {}).get("game_id"):
        return 0
    return {"신고문": 2, "조회": 1}.get(src, 0)


def target_score(resolution):
    resolution = resolution or {}
    if not resolution.get("game_id"):
        return 0
    targets = resolution.get("targets") or []
    if not targets:
        return 0
    if all(t.get("source") == "신고문" for t in targets) and not resolution.get("unresolved"):
        return 2
    return 1


def _days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def history_score(histories, today=TODAY):
    """대상별 이력 중 가장 높은 점수. histories: [{"reports_received": [...], "sanctions": [...]}]"""
    best = 0
    for h in histories or []:
        sanctions = h.get("sanctions") or []
        reports = [r for r in (h.get("reports_received") or []) if r.get("result") in NOT_DISMISSED]
        if any(0 <= _days_between(s["date"], today) <= 180 for s in sanctions):
            return 2
        recent30 = [r for r in reports if 0 <= _days_between(r["date"], today) <= 30]
        if len(recent30) >= 3:
            return 2
        if any(0 <= _days_between(r["date"], today) <= 90 for r in reports):
            best = max(best, 1)
    return best


def level_of(value, table):
    for threshold, name in table:
        if value >= threshold:
            return name
    return table[-1][1]


def derive(category, resolution, judged, history):
    """LLM 판단(judged)과 코드 계산값을 합쳐 최종 점수와 등급을 만든다.

    judged = {"specificity": 0-2, "corroboration": VERDICTS 중 하나, "severity": 0-3}
    """
    e1 = game_score(resolution)
    e2 = target_score(resolution)
    e3 = int(judged["specificity"])
    verdict = judged["corroboration"]
    e4 = VERDICT_SCORE[verdict]
    s = int(judged["severity"])
    h = int(history)
    evidence_total = e1 + e2 + e3 + e4
    priority_score = s + e4 + h
    return {
        "e1": e1, "e2": e2, "e3": e3, "e4": e4, "corroboration": verdict, "s": s, "h": h,
        "evidence_total": evidence_total,
        "evidence_level": level_of(evidence_total, EVIDENCE_LEVELS),
        "priority_score": priority_score,
        "priority_level": level_of(priority_score, PRIORITY_LEVELS),
        "needs_supplement": e1 == 0 or e2 == 0 or e3 == 0 or category == "판단 불가",
        "false_report_suspected": verdict == "기록과 다름",
    }


def missing_fields(extraction):
    """추출 결과에서 빠진 항목 (코드 계산)."""
    extraction = extraction or {}
    out = []
    if not extraction.get("game_id"):
        out.append("game_id")
    if not extraction.get("targets"):
        out.append("target")
    if not (extraction.get("content") or {}).get("summary"):
        out.append("content")
    return out
