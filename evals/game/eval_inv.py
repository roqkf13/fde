"""게임 신고 조회(3단계, Function calling) 평가 스크립트.

gamesvc.tasks.investigate 로 평가 데이터(evals/game/data/inv.jsonl)의 신고에서 게임과 대상을 DB 로 특정하고,
게임 ID 정확도, 게임 특정 근거(game_id_source) 정확도, 대상 집합 일치율, 대상 근거(source) 정확도,
문항 완전 일치율, 평균 도구 호출 수/라운드 수, 혼동 행렬(game_id_source), 속도와 비용을 evals/game/results 에 저장한다.
실행할 때마다 inv_runs.csv 에 한 줄이 추가된다.

사용 예:
    .venv/bin/python evals/game/eval_inv.py --change "get_match 후보 안내 문구 개선"
    .venv/bin/python evals/game/eval_inv.py --history
"""

import sys
from pathlib import Path

_GAME_DIR = Path(__file__).resolve().parent
if str(_GAME_DIR) not in sys.path:
    sys.path.insert(0, str(_GAME_DIR))

import game_common as gc  # noqa: E402
from game_common import ERROR, facts, fmt, format_table, rubric  # noqa: E402

TASK = "inv"
DEFAULT_DATA = gc.DATA_DIR / "inv.jsonl"
SOURCES = list(rubric.GAME_SOURCES)  # 신고문, 조회, 특정 불가

METRIC_COLUMNS = [
    "game_id_acc", "game_source_acc", "target_set_exact_acc", "target_source_acc", "item_exact_acc",
    "avg_tool_calls", "avg_rounds", "acc_easy", "acc_medium", "acc_hard",
]


# ---------------------------------------------------------------------------
# 데이터 검증
# ---------------------------------------------------------------------------

def _check_row(row, db):
    errs = []
    up = row.get("upstream")
    if not isinstance(up, dict):
        errs.append("upstream이 객체가 아닙니다")
    else:
        if up.get("category") not in rubric.CATEGORIES:
            errs.append(f"upstream.category가 허용 유형이 아닙니다 ({up.get('category')!r})")
        if not isinstance(up.get("extraction"), dict):
            errs.append("upstream.extraction이 객체가 아닙니다")
    account = row.get("reporter_account")
    if not gc.nonblank(account):
        errs.append("reporter_account가 비어 있습니다")
    elif "accounts" in db and account not in db["accounts"]:
        errs.append(f"reporter_account {account!r}가 DB 계정에 없습니다")

    gold = row.get("gold")
    if not isinstance(gold, dict):
        return errs + ["gold가 객체가 아닙니다"]
    gid, src = gold.get("game_id"), gold.get("game_id_source")
    if gid is not None and not gc.nonblank(gid):
        errs.append(f"gold.game_id가 문자열 또는 null이 아닙니다 ({gid!r})")
    if src not in SOURCES:
        errs.append(f"gold.game_id_source가 {'|'.join(SOURCES)}가 아닙니다 ({src!r})")
    elif (src == "특정 불가") != (gid is None):
        errs.append("gold.game_id는 game_id_source가 특정 불가일 때만 null이어야 합니다")
    nicks, sources = gold.get("target_nicknames"), gold.get("target_sources")
    if not (isinstance(nicks, list) and all(gc.nonblank(n) for n in nicks)):
        return errs + ["gold.target_nicknames가 비어 있지 않은 문자열 리스트가 아닙니다"]
    if not isinstance(sources, dict):
        return errs + ["gold.target_sources가 객체가 아닙니다"]
    if {facts.norm_nick(k) for k in sources} != {facts.norm_nick(n) for n in nicks}:
        errs.append("gold.target_sources의 닉네임이 target_nicknames와 다릅니다")
    bad = {k: v for k, v in sources.items() if v not in rubric.TARGET_SOURCES}
    if bad:
        errs.append(f"gold.target_sources 값이 신고문|조회가 아닙니다 ({bad!r})")
    if isinstance(gid, str):
        errs += gc.check_match_refs(db, gid, nicks, "gold")
    return errs


def validate_rows(rows, db):
    """평가 데이터를 검증해 오류 메시지 리스트를 돌려준다. 정답 게임이 DB 에 있고 대상이 참가자인지도 본다."""
    return gc.validate_game_rows(rows, lambda row: _check_row(row, db))


# ---------------------------------------------------------------------------
# 출력 해석과 비교 (순수 함수)
# ---------------------------------------------------------------------------

def parse_output(out):
    """조회 출력(resolution)을 비교용 예측으로 바꾼다. 스키마와 다르면 ValueError. game_id 빈 문자열은 null 로 본다."""
    if isinstance(out, dict) and isinstance(out.get("game_id"), str) and not out["game_id"].strip():
        out = {**out, "game_id": None}
    errs = gc.check_resolution(out, "출력")
    if errs:
        raise ValueError("; ".join(errs))
    targets = {}
    for t in out["targets"]:
        targets.setdefault(facts.norm_nick(t["nickname"]), t["source"])  # 같은 닉네임이 또 나오면 처음 것
    return {"game_id": rubric.normalize_game_id(out.get("game_id")), "game_id_source": out["game_id_source"],
            "targets": targets}


def gold_targets(gold):
    """정답 대상 {norm_nick: source}."""
    by_norm = {facts.norm_nick(k): v for k, v in gold["target_sources"].items()}
    return {facts.norm_nick(n): by_norm.get(facts.norm_nick(n)) for n in gold["target_nicknames"]}


def build_result(row, meas, db=None):
    """문항, 측정값으로 결과 dict 를 만든다. 오류(거절, 예외, 출력 없음, 스키마 불일치)면 모든 항목이 오답."""
    g = row["gold"]
    gold = {"game_id": rubric.normalize_game_id(g["game_id"]), "game_id_source": g["game_id_source"],
            "targets": gold_targets(g)}
    error, pred = meas["error"], None
    if error is None:
        try:
            pred = parse_output(meas["output"])
        except ValueError as e:
            error = f"출력 형식 오류: {e}"
    ok = error is None
    pred_targets = pred["targets"] if ok else {}
    # 대상 근거: 정답 대상 중 예측에도 있는 닉네임만 비교한다
    source_pairs = {n: pred_targets[n] == src for n, src in gold["targets"].items() if n in pred_targets}
    correct = {
        "game_id": ok and pred["game_id"] == gold["game_id"],
        "game_id_source": ok and pred["game_id_source"] == gold["game_id_source"],
        "target_set": ok and set(pred_targets) == set(gold["targets"]),
    }
    correct["target_sources"] = correct["target_set"] and all(source_pairs.values())
    correct["item"] = all(correct.values())
    meta = meas["meta"]
    tool_calls = meta.get("tool_calls") if isinstance(meta.get("tool_calls"), list) else []
    rounds = meta.get("rounds") if gc.is_int_in(meta.get("rounds"), 0, 10 ** 6) else 0
    return {
        "id": row["id"], "report": row["report"], "upstream": row["upstream"],
        "reporter_account": row["reporter_account"], "difficulty": row.get("difficulty"),
        "tags": row.get("tags", []), "gold_raw": g, "gold": gold, "pred": pred,
        "output": meas["output"], "source_state": pred["game_id_source"] if ok else ERROR,
        "source_pairs": source_pairs, "correct": correct, "tool_calls": tool_calls, "rounds": rounds,
        **gc.item_common(meas, error),
    }


def call(task_fn, row, version):
    up = row["upstream"]
    return task_fn(row["report"], up["category"], up["extraction"], row["reporter_account"], version=version)


# ---------------------------------------------------------------------------
# 지표 계산 (순수 함수)
# ---------------------------------------------------------------------------

def compute_metrics(results):
    """문항별 결과로 지표를 계산한다. 비율의 분모가 0이면 None(빈 칸).

    target_source_acc: 문항 x 정답 대상 쌍 중 예측에도 있는 대상만 분모, 예측 source == 정답 source 비율.
    avg_tool_calls / avg_rounds: 전체 문항 평균 (TaskResult 가 없거나 meta 에 값이 없으면 0).
    """
    n = len(results)
    pairs = [v for r in results for v in r["source_pairs"].values()]

    def acc(key):
        return gc.div(sum(r["correct"][key] for r in results), n)

    return {
        "n": n,
        "n_errors": sum(r["error"] is not None for r in results),
        "game_id_acc": acc("game_id"),
        "game_source_acc": acc("game_id_source"),
        "target_set_exact_acc": acc("target_set"),
        "target_source_acc": gc.rate(pairs),
        "item_exact_acc": acc("item"),
        "avg_tool_calls": gc.div(sum(len(r["tool_calls"]) for r in results), n),
        "avg_rounds": gc.div(sum(r["rounds"] for r in results), n),
        "acc_by_difficulty": gc.acc_by_difficulty(results, lambda r: r["correct"]["item"]),
    }


def metric_values(metrics):
    out = {c: metrics[c] for c in METRIC_COLUMNS if not c.startswith("acc_")}
    for d, v in metrics["acc_by_difficulty"].items():
        out[f"acc_{d}"] = v
    return out


def confusion_rows(results):
    """game_id_source 혼동 행렬. 행=정답 3종, 열=예측 3종 + 오류 + 합계."""
    cols = SOURCES + [ERROR]
    rows = [["정답\\예측"] + cols + ["합계"]]
    for g in SOURCES:
        counts = [sum(r["gold"]["game_id_source"] == g and r["source_state"] == c for r in results) for c in cols]
        rows.append([g] + counts + [sum(counts)])
    return rows


# ---------------------------------------------------------------------------
# 저장과 출력
# ---------------------------------------------------------------------------

def prediction_record(r):
    up = r["upstream"]
    return {
        "id": r["id"],
        "input": {"report": r["report"], "category": up["category"], "extraction": up["extraction"],
                  "reporter_account": r["reporter_account"]},
        "difficulty": r["difficulty"], "tags": r["tags"],
        "gold": r["gold_raw"], "pred": gc.jsonable(r["output"]) if r["pred"] is not None else None,
        "pred_normalized": r["pred"], "correct": r["correct"], "target_source_match": r["source_pairs"],
        "tool_calls": gc.jsonable(r["tool_calls"]), "rounds": r["rounds"],
        **gc.record_common(r),
    }


def print_summary(metrics, results):
    m = metrics
    print(f"item_exact_acc        {m['item_exact_acc']:.4f}")
    print(f"game_id_acc           {m['game_id_acc']:.4f}")
    print(f"game_source_acc       {m['game_source_acc']:.4f}")
    print(f"target_set_exact_acc  {m['target_set_exact_acc']:.4f}")
    print(f"target_source_acc     {fmt(m['target_source_acc'])}")
    print(f"avg_tool_calls        {m['avg_tool_calls']:.2f}   avg_rounds {m['avg_rounds']:.2f}")
    print("난이도별 item_exact_acc: " + ", ".join(f"{d} {fmt(v)}" for d, v in m["acc_by_difficulty"].items()))

    print("\n[혼동 행렬: game_id_source] (행=정답, 열=예측)")
    print(format_table(confusion_rows(results)))

    def describe(r):
        bad = [k for k in ("game_id", "game_id_source", "target_set", "target_sources") if not r["correct"][k]]
        return f"틀린 항목 {', '.join(bad)} (도구 {len(r['tool_calls'])}회)"

    gc.print_errors_and_wrong(results, [r for r in results if not r["correct"]["item"]], describe)


SPEC = gc.TaskSpec(
    task=TASK, title="게임 신고 조회 평가", fn_name="investigate", default_data=DEFAULT_DATA,
    metric_columns=METRIC_COLUMNS, validate=validate_rows, call=call, build=build_result,
    compute=compute_metrics, metric_values=metric_values, confusion=confusion_rows,
    record=prediction_record, print_summary=print_summary, needs_db=True,
)
COLUMNS = SPEC.columns
RUNS_CSV = SPEC.runs_csv


def main(argv=None, task_fn=None, fingerprint_fn=None, model=None, db=None, now=None, versions=None):
    """평가를 실행한다. task_fn(report, category, extraction, reporter_account, version=)->TaskResult 와
    db 를 주입하면 gamesvc.tasks 를 import 하지 않고 DB 파일도 읽지 않는다."""
    return gc.run_main(SPEC, argv, task_fn=task_fn, fingerprint_fn=fingerprint_fn, model=model, db=db,
                       now=now, versions=versions)


if __name__ == "__main__":
    sys.exit(main())
