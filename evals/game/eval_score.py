"""게임 신고 채점(5단계) 평가 스크립트.

gamesvc.tasks.score_case 로 평가 데이터(evals/game/data/score.jsonl)의 사건을 채점하고, LLM 이 판단하는 3항목
(행위 구체성, 기록 대조, 심각도)의 정확도/MAE/F1 과, 그 판단으로 코드가 계산하는 값(증거 완성도, 검토 우선순위,
보완 필요)을 정답 판단으로 계산한 값과 비교한다. 혼동 행렬 2종, 속도와 비용을 evals/game/results 에 저장하고
실행할 때마다 score_runs.csv 에 한 줄이 추가된다.

계산 값은 태스크 meta 를 믿지 않고 rubric.derive 로 다시 계산한다(정답/예측 모두 같은 누적 이력 H 사용).

사용 예:
    .venv/bin/python evals/game/eval_score.py --change "기록 대조 예시 보강"
    .venv/bin/python evals/game/eval_score.py --history
"""

import sys
from pathlib import Path

_GAME_DIR = Path(__file__).resolve().parent
if str(_GAME_DIR) not in sys.path:
    sys.path.insert(0, str(_GAME_DIR))

import game_common as gc  # noqa: E402
from game_common import ERROR, facts, fmt, format_table, rubric  # noqa: E402

TASK = "score"
DEFAULT_DATA = gc.DATA_DIR / "score.jsonl"
VERDICTS = list(rubric.VERDICTS)  # 순서 고정 (4종)
JUDGED = {"specificity": (0, 2), "corroboration": None, "severity": (0, 3)}  # 판단 항목과 점수 범위
TOP_QUEUE = {name for _, name in rubric.PRIORITY_LEVELS[:2]}  # 상위 대기열: P1 긴급, P2 높음

METRIC_COLUMNS = (
    ["item_exact_acc", "acc_excl_low", "specificity_acc", "specificity_mae", "severity_acc", "severity_mae",
     "corroboration_acc", "corroboration_macro_f1"]
    + [f"f1_{gc.label_key(v)}" for v in VERDICTS]
    + ["evidence_total_mae", "evidence_level_acc", "priority_score_mae", "priority_level_acc",
       "priority_spearman", "top_queue_recall", "top_queue_precision", "needs_supplement_acc",
       "acc_easy", "acc_medium", "acc_hard"]
)


# ---------------------------------------------------------------------------
# 데이터 검증
# ---------------------------------------------------------------------------

def _check_gold(gold):
    errs = []
    if not gc.is_int_in(gold.get("specificity"), 0, 2):
        errs.append(f"gold.specificity가 0~2 정수가 아닙니다 ({gold.get('specificity')!r})")
    if gold.get("corroboration") not in VERDICTS:
        errs.append(f"gold.corroboration이 {'|'.join(VERDICTS)}가 아닙니다 ({gold.get('corroboration')!r})")
    if not gc.is_int_in(gold.get("severity"), 0, 3):
        errs.append(f"gold.severity가 0~3 정수가 아닙니다 ({gold.get('severity')!r})")
    return errs


def _check_row(row, db):
    errs = []
    if row.get("confidence") not in gc.CONFIDENCES:
        errs.append(f"confidence가 high|medium|low가 아닙니다 ({row.get('confidence')!r})")
    if "reporter_account" in row and not gc.nonblank(row["reporter_account"]):
        errs.append("reporter_account가 비어 있습니다")
    up = row.get("upstream")
    if not isinstance(up, dict):
        errs.append("upstream이 객체가 아닙니다")
    else:
        if up.get("category") not in rubric.CATEGORIES:
            errs.append(f"upstream.category가 허용 유형이 아닙니다 ({up.get('category')!r})")
        if not isinstance(up.get("extraction"), dict):
            errs.append("upstream.extraction이 객체가 아닙니다")
        res_errs = gc.check_resolution(up.get("resolution"), "upstream.resolution")
        errs += res_errs
        if not res_errs:
            res = up["resolution"]
            errs += gc.check_match_refs(db, res.get("game_id"), [t["nickname"] for t in res["targets"]],
                                        "upstream.resolution")
    gold = row.get("gold")
    errs += _check_gold(gold) if isinstance(gold, dict) else ["gold가 객체가 아닙니다"]
    return errs


def validate_rows(rows, db):
    """평가 데이터를 검증한다: 정답 범위, 조회 결과 구조, 조회된 게임이 DB 에 있는지, 대상이 그 게임 참가자인지."""
    return gc.validate_game_rows(rows, lambda row: _check_row(row, db))


# ---------------------------------------------------------------------------
# 출력 해석과 비교 (순수 함수)
# ---------------------------------------------------------------------------

def parse_output(out):
    """채점 출력 -> judged {specificity, corroboration, severity}. 범위 밖이거나 구조가 다르면 ValueError."""
    def part(key, field):
        obj = out.get(key)
        if not isinstance(obj, dict) or field not in obj:
            raise ValueError(f"{key}.{field}가 없음")
        return obj[field]

    judged = {"specificity": part("specificity", "score"), "corroboration": part("corroboration", "verdict"),
              "severity": part("severity", "score")}
    if not gc.is_int_in(judged["specificity"], 0, 2):
        raise ValueError(f"specificity.score가 0~2 정수가 아님 ({judged['specificity']!r})")
    if judged["corroboration"] not in VERDICTS:
        raise ValueError(f"corroboration.verdict가 허용 값이 아님 ({judged['corroboration']!r})")
    if not gc.is_int_in(judged["severity"], 0, 3):
        raise ValueError(f"severity.score가 0~3 정수가 아님 ({judged['severity']!r})")
    return judged


def history_of(db, resolution):
    """특정된 대상들의 누적 이력 점수 H (rubric.history_score, 기준일 rubric.TODAY)."""
    return rubric.history_score(facts.histories_for(db, [t["nickname"] for t in resolution["targets"]]))


def build_result(row, meas, db):
    """문항, 측정값, DB 로 결과 dict 를 만든다. 정답/예측 판단 각각에 rubric.derive 를 적용해 비교한다."""
    up = row["upstream"]
    category, resolution = up["category"], up["resolution"]
    h = history_of(db, resolution)
    gold_judged = {k: row["gold"][k] for k in JUDGED}
    gold_derived = rubric.derive(category, resolution, gold_judged, h)
    error, pred_judged, pred_derived = meas["error"], None, None
    if error is None:
        try:
            pred_judged = parse_output(meas["output"])
        except ValueError as e:
            error = f"출력 형식 오류: {e}"
    ok = error is None
    if ok:
        pred_derived = rubric.derive(category, resolution, pred_judged, h)
    correct = {k: ok and pred_judged[k] == gold_judged[k] for k in JUDGED}
    correct["item"] = all(correct[k] for k in JUDGED)
    for k in ("evidence_level", "priority_level", "needs_supplement"):
        correct[k] = ok and pred_derived[k] == gold_derived[k]
    states = {k: pred_judged[k] if ok else ERROR for k in JUDGED}
    return {
        "id": row["id"], "report": row["report"], "upstream": up, "difficulty": row.get("difficulty"),
        "confidence": row.get("confidence"), "tags": row.get("tags", []), "h": h,
        "gold": gold_judged, "gold_derived": gold_derived, "pred": pred_judged, "pred_derived": pred_derived,
        "output": meas["output"], "states": states, "correct": correct,
        **gc.item_common(meas, error),
    }


def call(task_fn, row, version):
    up = row["upstream"]
    case = {"report": row["report"], "category": up["category"], "extraction": up["extraction"],
            "resolution": up["resolution"]}
    if row.get("reporter_account"):
        case["reporter_account"] = row["reporter_account"]   # 사실 묶음에 신고자(팀·역할)를 표시하려고 넘긴다
    return task_fn(case, version=version)


# ---------------------------------------------------------------------------
# 지표 계산 (순수 함수)
# ---------------------------------------------------------------------------

def compute_metrics(results):
    """문항별 결과로 지표를 계산한다.

    정확도(acc)는 전체 문항이 분모이고 오류는 오답. MAE 와 스피어만은 오류가 아닌 문항만 계산한다.
    분모가 0이면 None(빈 칸). 기록 대조의 P/R/F1 은 분모가 0이면 0.
    """
    n = len(results)
    ok = [r for r in results if r["error"] is None]

    def acc(key):
        return gc.div(sum(r["correct"][key] for r in results), n)

    def mae(gold_of, pred_of):
        return gc.mean_or_none(abs(pred_of(r) - gold_of(r)) for r in ok)

    per_verdict = gc.class_prf([r["gold"]["corroboration"] for r in results],
                               [r["states"]["corroboration"] for r in results], VERDICTS)
    gold_top = [r for r in results if r["gold_derived"]["priority_level"] in TOP_QUEUE]
    pred_top = [r for r in ok if r["pred_derived"]["priority_level"] in TOP_QUEUE]
    return {
        "n": n,
        "n_errors": n - len(ok),
        "item_exact_acc": acc("item"),
        "acc_excl_low": gc.rate(r["correct"]["item"] for r in results if r["confidence"] != "low"),
        "specificity_acc": acc("specificity"),
        "specificity_mae": mae(lambda r: r["gold"]["specificity"], lambda r: r["pred"]["specificity"]),
        "severity_acc": acc("severity"),
        "severity_mae": mae(lambda r: r["gold"]["severity"], lambda r: r["pred"]["severity"]),
        "corroboration_acc": acc("corroboration"),
        "corroboration_macro_f1": sum(m["f1"] for m in per_verdict.values()) / len(VERDICTS),
        "per_verdict": per_verdict,
        "evidence_total_mae": mae(lambda r: r["gold_derived"]["evidence_total"],
                                  lambda r: r["pred_derived"]["evidence_total"]),
        "evidence_level_acc": acc("evidence_level"),
        "priority_score_mae": mae(lambda r: r["gold_derived"]["priority_score"],
                                  lambda r: r["pred_derived"]["priority_score"]),
        "priority_level_acc": acc("priority_level"),
        "priority_spearman": gc.spearman([r["gold_derived"]["priority_score"] for r in ok],
                                         [r["pred_derived"]["priority_score"] for r in ok]),
        "top_queue_recall": gc.rate(r["error"] is None and r["pred_derived"]["priority_level"] in TOP_QUEUE
                                    for r in gold_top),
        "top_queue_precision": gc.rate(r["gold_derived"]["priority_level"] in TOP_QUEUE for r in pred_top),
        "needs_supplement_acc": acc("needs_supplement"),
        "acc_by_difficulty": gc.acc_by_difficulty(results, lambda r: r["correct"]["item"]),
    }


def metric_values(metrics):
    out = {c: metrics[c] for c in METRIC_COLUMNS if not c.startswith(("acc_easy", "acc_medium", "acc_hard", "f1_"))}
    for v in VERDICTS:
        out[f"f1_{gc.label_key(v)}"] = metrics["per_verdict"][v]["f1"]
    for d, v in metrics["acc_by_difficulty"].items():
        out[f"acc_{d}"] = v
    return out


def confusion_rows(results):
    """기록 대조 혼동 행렬. 행=정답 4종, 열=예측 4종 + 오류 + 합계."""
    cols = VERDICTS + [ERROR]
    rows = [["정답\\예측"] + cols + ["합계"]]
    for g in VERDICTS:
        counts = [sum(r["gold"]["corroboration"] == g and r["states"]["corroboration"] == c for r in results)
                  for c in cols]
        rows.append([g] + counts + [sum(counts)])
    return rows


JUDGED_HEADER = ["항목", "정답", "0", "1", "2", "3", ERROR, "합계"]


def judged_confusion_rows(results):
    """행위 구체성/심각도 혼동 행렬(long 형식): 항목, 정답 점수, 예측 0~3 + 오류 개수, 합계. 구체성의 3 열은 빈 칸."""
    rows = [JUDGED_HEADER]
    for key in ("specificity", "severity"):
        lo, hi = JUDGED[key]
        for score in range(lo, hi + 1):
            states = [r["states"][key] for r in results if r["gold"][key] == score]
            cells = [sum(s == v for s in states) if v <= hi else "" for v in range(4)]
            rows.append([key, score] + cells + [sum(s == ERROR for s in states), len(states)])
    return rows


# ---------------------------------------------------------------------------
# 저장과 출력
# ---------------------------------------------------------------------------

def prediction_record(r):
    up = r["upstream"]
    out = r["output"] if r["pred"] is not None else None
    return {
        "id": r["id"],
        "input": {"report": r["report"], "category": up["category"], "extraction": up["extraction"],
                  "resolution": up["resolution"]},
        "difficulty": r["difficulty"], "confidence": r["confidence"], "tags": r["tags"],
        "history_score": r["h"],
        "gold": r["gold"], "gold_derived": r["gold_derived"],
        "pred": r["pred"], "pred_derived": r["pred_derived"],
        "pred_output": gc.jsonable(out),  # basis, supplement_requests, review_note 포함
        "correct": r["correct"],
        **gc.record_common(r),
    }


def print_summary(metrics, results):
    m = metrics
    print(f"item_exact_acc (판단 3항목)  {m['item_exact_acc']:.4f}   acc_excl_low {fmt(m['acc_excl_low'])}")
    print(f"specificity                  acc {m['specificity_acc']:.4f}   mae {fmt(m['specificity_mae'])}")
    print(f"severity                     acc {m['severity_acc']:.4f}   mae {fmt(m['severity_mae'])}")
    print(f"corroboration                acc {m['corroboration_acc']:.4f}   macro_f1 {m['corroboration_macro_f1']:.4f}")
    print(f"evidence(증거 완성도)        level_acc {m['evidence_level_acc']:.4f}   total_mae {fmt(m['evidence_total_mae'])}")
    print(f"priority(검토 우선순위)      level_acc {m['priority_level_acc']:.4f}   score_mae {fmt(m['priority_score_mae'])}"
          f"   spearman {fmt(m['priority_spearman'])}")
    print(f"상위 대기열(P1/P2)           recall {fmt(m['top_queue_recall'])}   precision {fmt(m['top_queue_precision'])}")
    print(f"needs_supplement_acc         {m['needs_supplement_acc']:.4f}")
    print("난이도별 item_exact_acc: " + ", ".join(f"{d} {fmt(v)}" for d, v in m["acc_by_difficulty"].items()))

    print("\n[기록 대조 판정별 지표]")
    table = [["판정", "precision", "recall", "f1", "support"]]
    for v in VERDICTS:
        c = m["per_verdict"][v]
        table.append([v, fmt(c["precision"]), fmt(c["recall"]), fmt(c["f1"]), c["support"]])
    print(format_table(table))

    print("\n[혼동 행렬: 기록 대조] (행=정답, 열=예측)")
    print(format_table(confusion_rows(results)))
    print("\n[혼동 행렬: 행위 구체성 / 심각도] (행=정답 점수, 열=예측 점수)")
    print(format_table(judged_confusion_rows(results)))

    def describe(r):
        p = r["states"]
        g = r["gold"]
        return (f"구체성 {g['specificity']}->{p['specificity']}, 대조 {g['corroboration']}->{p['corroboration']}, "
                f"심각도 {g['severity']}->{p['severity']}")

    gc.print_errors_and_wrong(results, [r for r in results if not r["correct"]["item"]], describe)


SPEC = gc.TaskSpec(
    task=TASK, title="게임 신고 채점 평가", fn_name="score_case", default_data=DEFAULT_DATA,
    metric_columns=METRIC_COLUMNS, validate=validate_rows, call=call, build=build_result,
    compute=compute_metrics, metric_values=metric_values, confusion=confusion_rows,
    record=prediction_record, print_summary=print_summary, needs_db=True,
    extra_tables={"judged_confusion_file": ("judged_confusion", judged_confusion_rows)},
)
COLUMNS = SPEC.columns
RUNS_CSV = SPEC.runs_csv


def main(argv=None, task_fn=None, fingerprint_fn=None, model=None, db=None, now=None, versions=None):
    """평가를 실행한다. task_fn(case, version=)->TaskResult 와 db 를 주입하면
    gamesvc.tasks 를 import 하지 않고 DB 파일도 읽지 않는다."""
    return gc.run_main(SPEC, argv, task_fn=task_fn, fingerprint_fn=fingerprint_fn, model=model, db=db,
                       now=now, versions=versions)


if __name__ == "__main__":
    sys.exit(main())
