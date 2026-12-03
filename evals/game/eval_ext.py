"""게임 신고 추출(2단계) 평가 스크립트.

gamesvc.tasks.extract 로 평가 데이터(evals/game/data/ext.jsonl)에서 게임 ID, 신고 대상, 신고 내용을 추출하고,
게임 ID 정확도/P/R/F1/환각률, 대상 집합 일치율/P/R/F1/환각률, 묘사 대상 재현율, 내용 유무 정확도,
내용 키워드 재현율, 문항 완전 일치율, 혼동 행렬(long 형식), 속도와 비용을 계산해 evals/game/results 에 저장한다.
실행할 때마다 ext_runs.csv 에 한 줄이 추가된다.

사용 예:
    .venv/bin/python evals/game/eval_ext.py --change "닉네임 따옴표 제거 규칙 추가"
    .venv/bin/python evals/game/eval_ext.py --history
"""

import sys
from pathlib import Path

_GAME_DIR = Path(__file__).resolve().parent
if str(_GAME_DIR) not in sys.path:
    sys.path.insert(0, str(_GAME_DIR))

import game_common as gc  # noqa: E402
from game_common import ERROR, facts, fmt, format_table, rubric  # noqa: E402

TASK = "ext"
DEFAULT_DATA = gc.DATA_DIR / "ext.jsonl"
# 혼동 행렬의 예측 상태
MATCH, PARTIAL, OTHER, YES, NONE = "일치", "부분 일치", "다른 값", "있음", "없음"

METRIC_COLUMNS = [
    "game_id_acc", "game_id_precision", "game_id_recall", "game_id_f1", "game_id_hallucination_rate",
    "target_set_exact_acc", "target_precision", "target_recall", "target_f1", "target_hallucination_rate",
    "desc_only_recall", "content_presence_acc", "content_kw_recall", "item_exact_acc",
    "acc_easy", "acc_medium", "acc_hard",
]


# ---------------------------------------------------------------------------
# 데이터 검증
# ---------------------------------------------------------------------------

def _check_row(row):
    errs = []
    up = row.get("upstream")
    if not isinstance(up, dict):
        errs.append("upstream이 객체가 아닙니다")
    elif up.get("category") not in rubric.CATEGORIES:
        errs.append(f"upstream.category가 허용 유형이 아닙니다 ({up.get('category')!r})")
    gold = row.get("gold")
    if not isinstance(gold, dict):
        return errs + ["gold가 객체가 아닙니다"]
    gid = gold.get("game_id")
    if gid is not None and not gc.nonblank(gid):
        errs.append(f"gold.game_id가 문자열 또는 null이 아닙니다 ({gid!r})")
    nicks = gold.get("target_nicknames")
    if not (isinstance(nicks, list) and all(gc.nonblank(n) for n in nicks)):
        errs.append("gold.target_nicknames가 비어 있지 않은 문자열 리스트가 아닙니다")
    for key in ("target_description_only", "content_present"):
        if not isinstance(gold.get(key), bool):
            errs.append(f"gold.{key}가 true/false가 아닙니다")
    groups = gold.get("content_keywords")
    if not (isinstance(groups, list) and all(
            isinstance(g, list) and g and all(gc.nonblank(k) for k in g) for g in groups)):
        errs.append("gold.content_keywords가 '비어 있지 않은 문자열 리스트'의 리스트가 아닙니다")
    elif gold.get("content_present") is True and not groups:
        errs.append("gold.content_present가 true인데 content_keywords가 비어 있습니다")
    return errs


def validate_rows(rows, db=None):
    """평가 데이터를 검증해 오류 메시지 리스트를 돌려준다(없으면 빈 리스트)."""
    return gc.validate_game_rows(rows, _check_row)


# ---------------------------------------------------------------------------
# 출력 해석과 비교 (순수 함수)
# ---------------------------------------------------------------------------

def nick_set(nicknames):
    """닉네임 리스트 -> norm_nick(공백 제거, 소문자) 집합. 비었거나 null 인 닉네임은 뺀다."""
    return {facts.norm_nick(n) for n in nicknames if gc.nonblank(n)}


def parse_output(out):
    """추출 출력을 비교용 예측으로 바꾼다. 스키마와 다르면 ValueError."""
    gid = out.get("game_id")
    if gid is not None and not isinstance(gid, str):
        raise ValueError(f"game_id가 문자열/null이 아님 ({gid!r})")
    targets = out.get("targets")
    if not isinstance(targets, list) or not all(isinstance(t, dict) for t in targets):
        raise ValueError("targets가 객체 리스트가 아님")
    for t in targets:
        for k in ("nickname", "description"):
            if t.get(k) is not None and not isinstance(t.get(k), str):
                raise ValueError(f"targets.{k}가 문자열/null이 아님 ({t.get(k)!r})")
    content = out.get("content")
    if not isinstance(content, dict):
        raise ValueError("content가 객체가 아님")
    summary, claims = content.get("summary"), content.get("claims") or []
    if summary is not None and not isinstance(summary, str):
        raise ValueError("content.summary가 문자열/null이 아님")
    if not isinstance(claims, list) or not all(isinstance(c, str) for c in claims):
        raise ValueError("content.claims가 문자열 리스트가 아님")
    nicknames = [t.get("nickname") for t in targets if gc.nonblank(t.get("nickname"))]
    return {
        "game_id_raw": gid, "game_id": rubric.normalize_game_id(gid),
        "targets": targets, "nicknames": nicknames,
        "desc_only": any(not gc.nonblank(t.get("nickname")) and gc.nonblank(t.get("description"))
                         for t in targets),
        "summary": summary, "claims": claims, "content_present": gc.nonblank(summary),
    }


def keyword_hits(groups, summary, claims):
    """키워드 그룹(대체 표현 목록)별 적중 여부. summary + claims 를 norm_nick 으로 합친 텍스트에서 찾는다."""
    text = facts.norm_nick((summary or "") + " " + " ".join(claims or []))
    return [any(facts.norm_nick(k) in text for k in g) for g in groups]


def game_state(gold, pred, error):
    if error:
        return ERROR
    if pred is None:
        return NONE
    return MATCH if gold is not None and pred == gold else OTHER


def target_state(gold, pred, error):
    if error:
        return ERROR
    if not pred:
        return NONE
    if gold and pred == gold:
        return MATCH
    return PARTIAL if pred & gold else OTHER


def build_result(row, meas, db=None):
    """문항, 측정값으로 결과 dict 를 만든다. 오류(거절, 예외, 출력 없음, 스키마 불일치)면 모든 필드가 오답."""
    g = row["gold"]
    gold = {"game_id": rubric.normalize_game_id(g["game_id"]), "nick_set": nick_set(g["target_nicknames"]),
            "target_nicknames": g["target_nicknames"], "desc_only": g["target_description_only"],
            "content_present": g["content_present"], "content_keywords": g["content_keywords"]}
    error, pred = meas["error"], None
    if error is None:
        try:
            pred = parse_output(meas["output"])
        except ValueError as e:
            error = f"출력 형식 오류: {e}"
    ok = error is None
    pred_set = nick_set(pred["nicknames"]) if ok else set()
    report_norm = facts.norm_nick(row["report"])
    hallucinated = sorted(n for n in pred_set if n not in report_norm)
    states = {
        "game_id": game_state(gold["game_id"], pred["game_id"] if ok else None, not ok),
        "targets": target_state(gold["nick_set"], pred_set, not ok),
        "desc_only": ERROR if not ok else (YES if pred["desc_only"] else NONE),
        "content": ERROR if not ok else (YES if pred["content_present"] else NONE),
    }
    correct = {
        "game_id": ok and pred["game_id"] == gold["game_id"],
        "target_set": ok and pred_set == gold["nick_set"],
        "content_presence": ok and pred["content_present"] == gold["content_present"],
        # 정답에 묘사로만 지목된 대상이 있으면 예측에도 닉네임 null + 묘사가 있는 대상이 있어야 한다
        "desc_only": ok and (not gold["desc_only"] or pred["desc_only"]),
    }
    correct["item"] = all(correct.values())
    hits = None  # 키워드: 정답에 내용이 있는 문항만 채점 (오류 문항은 0개 적중)
    if gold["content_present"]:
        hits = (keyword_hits(gold["content_keywords"], pred["summary"], pred["claims"]) if ok
                else [False] * len(gold["content_keywords"]))
    return {
        "id": row["id"], "report": row["report"], "upstream": row["upstream"],
        "difficulty": row.get("difficulty"), "tags": row.get("tags", []),
        "gold": gold, "pred": pred, "pred_set": pred_set, "states": states, "correct": correct,
        "hallucinated": hallucinated, "kw_hit_groups": hits,
        "kw_recall": None if hits is None else gc.div(sum(hits), len(hits)),
        **gc.item_common(meas, error),
    }


def call(task_fn, row, version):
    return task_fn(row["report"], row["upstream"]["category"], version=version)


# ---------------------------------------------------------------------------
# 지표 계산 (순수 함수)
# ---------------------------------------------------------------------------

def compute_metrics(results):
    """문항별 결과로 지표를 계산한다. P/R/F1 은 분모가 0이면 0, 그 외 비율은 분모가 0이면 None(빈 칸).

    게임 ID: TP = 정답이 값이고 예측(정규화)이 같음, FP = 예측이 값인데 TP 아님, FN = 정답이 값인데 TP 아님.
    대상: 문항마다 norm_nick 집합으로 TP = |예측∩정답|, FP = |예측-정답|, FN = |정답-예측| 를 모두 더한다(micro).
    """
    n = len(results)
    ok = [r["error"] is None for r in results]
    g_tp = sum(r["states"]["game_id"] == MATCH for r in results)
    g_fp = sum(r["states"]["game_id"] == OTHER for r in results)
    g_fn = sum(r["gold"]["game_id"] is not None for r in results) - g_tp
    gp, gr, gf = gc.prf(g_tp, g_fp, g_fn)
    gold_null = [r for r in results if r["gold"]["game_id"] is None]

    t_tp = sum(len(r["pred_set"] & r["gold"]["nick_set"]) for r in results)
    t_fp = sum(len(r["pred_set"] - r["gold"]["nick_set"]) for r in results)
    t_fn = sum(len(r["gold"]["nick_set"] - r["pred_set"]) for r in results)
    tp_, tr_, tf_ = gc.prf(t_tp, t_fp, t_fn)
    n_pred_nicks = sum(len(r["pred_set"]) for r in results)
    n_halluc = sum(len(r["hallucinated"]) for r in results)

    return {
        "n": n,
        "n_errors": n - sum(ok),
        "game_id_acc": gc.div(sum(r["correct"]["game_id"] for r in results), n),
        "game_id_precision": gp, "game_id_recall": gr, "game_id_f1": gf,
        "game_id_counts": {"tp": g_tp, "fp": g_fp, "fn": g_fn},
        "game_id_hallucination_rate": gc.rate(r["states"]["game_id"] == OTHER for r in gold_null),
        "target_set_exact_acc": gc.div(sum(r["correct"]["target_set"] for r in results), n),
        "target_precision": tp_, "target_recall": tr_, "target_f1": tf_,
        "target_counts": {"tp": t_tp, "fp": t_fp, "fn": t_fn},
        "target_hallucination_rate": gc.div(n_halluc, n_pred_nicks) if n_pred_nicks else None,
        "desc_only_recall": gc.rate(r["states"]["desc_only"] == YES for r in results if r["gold"]["desc_only"]),
        "content_presence_acc": gc.div(sum(r["correct"]["content_presence"] for r in results), n),
        "content_kw_recall": gc.mean_or_none(r["kw_recall"] for r in results if r["kw_recall"] is not None),
        "item_exact_acc": gc.div(sum(r["correct"]["item"] for r in results), n),
        "acc_by_difficulty": gc.acc_by_difficulty(results, lambda r: r["correct"]["item"]),
    }


def metric_values(metrics):
    out = {c: metrics[c] for c in METRIC_COLUMNS if not c.startswith("acc_")}
    for d, v in metrics["acc_by_difficulty"].items():
        out[f"acc_{d}"] = v
    return out


CONFUSION_HEADER = ["field", "정답", MATCH, PARTIAL, OTHER, YES, NONE, ERROR, "합계"]
_FIELD_COLUMNS = {  # field -> (정답 상태 판별, 이 field 에 쓰는 예측 상태 열)
    "game_id": ((("값 있음", lambda r: r["gold"]["game_id"] is not None),
                 ("없음", lambda r: r["gold"]["game_id"] is None)), (MATCH, OTHER, NONE, ERROR)),
    "targets": ((("닉네임 있음", lambda r: bool(r["gold"]["nick_set"])),
                 ("없음", lambda r: not r["gold"]["nick_set"])), (MATCH, PARTIAL, OTHER, NONE, ERROR)),
    "desc_only": ((("묘사 대상 있음", lambda r: r["gold"]["desc_only"]),
                   ("없음", lambda r: not r["gold"]["desc_only"])), (YES, NONE, ERROR)),
    "content": ((("있음", lambda r: r["gold"]["content_present"]),
                 ("없음", lambda r: not r["gold"]["content_present"])), (YES, NONE, ERROR)),
}


def confusion_rows(results):
    """필드별 혼동 행렬(long 형식): field, 정답 상태, 예측 상태별 개수, 합계. 그 field 에 없는 예측 상태는 빈 칸.

    game_id: 예측 일치/다른 값/없음/오류. targets(닉네임 집합): 일치/부분 일치(겹치지만 다름)/다른 값(안 겹침)/없음/오류.
    desc_only(닉네임 없이 묘사만 있는 예측 대상), content(summary 유무): 있음/없음/오류.
    """
    rows = [CONFUSION_HEADER]
    for f, (gold_states, pred_states) in _FIELD_COLUMNS.items():
        for gold_label, pick in gold_states:
            sel = [r["states"][f] for r in results if pick(r)]
            cells = [sum(s == c for s in sel) if c in pred_states else "" for c in CONFUSION_HEADER[2:-1]]
            rows.append([f, gold_label] + cells + [len(sel)])
    return rows


# ---------------------------------------------------------------------------
# 저장과 출력
# ---------------------------------------------------------------------------

def prediction_record(r):
    g, p = r["gold"], r["pred"]
    return {
        "id": r["id"], "input": {"report": r["report"], "category": r["upstream"]["category"]},
        "difficulty": r["difficulty"], "tags": r["tags"],
        "gold": {"game_id": g["game_id"], "target_nicknames": g["target_nicknames"],
                 "target_description_only": g["desc_only"], "content_present": g["content_present"],
                 "content_keywords": g["content_keywords"]},
        "pred": None if p is None else gc.jsonable({
            "game_id_raw": p["game_id_raw"], "game_id": p["game_id"], "targets": p["targets"],
            "content": {"summary": p["summary"], "claims": p["claims"]}}),
        "pred_nick_set": sorted(r["pred_set"]), "states": r["states"], "correct": r["correct"],
        "hallucinated_nicknames": r["hallucinated"],
        "kw_hit_groups": r["kw_hit_groups"], "kw_recall": r["kw_recall"],
        **gc.record_common(r),
    }


def print_summary(metrics, results):
    m = metrics
    print(f"item_exact_acc             {m['item_exact_acc']:.4f}")
    print(f"game_id_acc                {m['game_id_acc']:.4f}   P {m['game_id_precision']:.4f}"
          f" / R {m['game_id_recall']:.4f} / F1 {m['game_id_f1']:.4f}")
    print(f"game_id_hallucination_rate {fmt(m['game_id_hallucination_rate'])}")
    print(f"target_set_exact_acc       {m['target_set_exact_acc']:.4f}   P {m['target_precision']:.4f}"
          f" / R {m['target_recall']:.4f} / F1 {m['target_f1']:.4f}")
    print(f"target_hallucination_rate  {fmt(m['target_hallucination_rate'])}")
    print(f"desc_only_recall           {fmt(m['desc_only_recall'])}")
    print(f"content_presence_acc       {m['content_presence_acc']:.4f}")
    print(f"content_kw_recall          {fmt(m['content_kw_recall'])}")
    print("난이도별 item_exact_acc: " + ", ".join(f"{d} {fmt(v)}" for d, v in m["acc_by_difficulty"].items()))

    print("\n[혼동 행렬] (행=정답 상태, 열=예측 상태)")
    print(format_table(confusion_rows(results)))

    def describe(r):
        return "틀린 항목 " + ", ".join(k for k in ("game_id", "target_set", "content_presence", "desc_only")
                                       if not r["correct"][k])

    gc.print_errors_and_wrong(results, [r for r in results if not r["correct"]["item"]], describe)


SPEC = gc.TaskSpec(
    task=TASK, title="게임 신고 추출 평가", fn_name="extract", default_data=DEFAULT_DATA,
    metric_columns=METRIC_COLUMNS, validate=validate_rows, call=call, build=build_result,
    compute=compute_metrics, metric_values=metric_values, confusion=confusion_rows,
    record=prediction_record, print_summary=print_summary,
)
COLUMNS = SPEC.columns
RUNS_CSV = SPEC.runs_csv


def main(argv=None, task_fn=None, fingerprint_fn=None, model=None, db=None, now=None, versions=None):
    """평가를 실행한다. task_fn(report, category, version=)->TaskResult 를 주입하면 gamesvc.tasks 를 import 하지 않는다."""
    return gc.run_main(SPEC, argv, task_fn=task_fn, fingerprint_fn=fingerprint_fn, model=model, db=db,
                       now=now, versions=versions)


if __name__ == "__main__":
    sys.exit(main())
