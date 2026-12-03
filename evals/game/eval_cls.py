"""게임 신고 분류(1단계) 평가 스크립트.

gamesvc.tasks.classify 로 평가 데이터(evals/game/data/cls.jsonl)의 신고문을 7개 유형으로 분류하고,
accuracy, macro/weighted F1, 유형별 P/R/F1, 난이도별 accuracy, 혼동 행렬, 속도와 비용을 계산해
evals/game/results 에 저장한다. 실행할 때마다 cls_runs.csv 에 한 줄이 추가된다.

사용 예:
    .venv/bin/python evals/game/eval_cls.py --change "경계 규칙 예시 추가"
    .venv/bin/python evals/game/eval_cls.py --change "분산 확인" --repeat 3
    .venv/bin/python evals/game/eval_cls.py --history
"""

import sys
from pathlib import Path

_GAME_DIR = Path(__file__).resolve().parent
if str(_GAME_DIR) not in sys.path:
    sys.path.insert(0, str(_GAME_DIR))

import game_common as gc  # noqa: E402
from game_common import ERROR, fmt, format_table, rubric  # noqa: E402

TASK = "cls"
LABELS = list(rubric.CATEGORIES)  # 순서 고정 (7종)
PRED_COLUMNS = LABELS + [ERROR]
DEFAULT_DATA = gc.DATA_DIR / "cls.jsonl"

METRIC_COLUMNS = (
    ["accuracy", "macro_f1", "weighted_f1"]
    + [f"f1_{gc.label_key(label)}" for label in LABELS]
    + ["acc_easy", "acc_medium", "acc_hard"]
)


# ---------------------------------------------------------------------------
# 데이터 검증
# ---------------------------------------------------------------------------

def _check_row(row):
    if row.get("label") not in LABELS:
        return [f"label이 허용 유형이 아닙니다 ({row.get('label')!r})"]
    return []


def validate_rows(rows, db=None):
    """평가 데이터를 검증해 오류 메시지 리스트를 돌려준다(없으면 빈 리스트)."""
    return gc.validate_game_rows(rows, _check_row)


# ---------------------------------------------------------------------------
# 문항 하나 처리
# ---------------------------------------------------------------------------

def call(task_fn, row, version):
    return task_fn(row["report"], version=version)


def build_result(row, meas, db=None):
    """문항, 측정값으로 결과 dict 를 만든다. 오류이거나 유형이 7종이 아니면 예측은 '오류'."""
    pred, basis, error = ERROR, "", meas["error"]
    if error is None:
        category = meas["output"].get("category")
        basis = meas["output"].get("basis") or ""
        if category in LABELS:
            pred = category
        else:
            error = f"허용되지 않은 유형: {category!r}"
    return {
        "id": row["id"], "report": row["report"], "difficulty": row.get("difficulty"),
        "tags": row.get("tags", []), "gold": row["label"], "pred": pred, "basis": basis,
        "correct": pred == row["label"],
        **gc.item_common(meas, error),
    }


# ---------------------------------------------------------------------------
# 지표 계산 (순수 함수)
# ---------------------------------------------------------------------------

def compute_metrics(results):
    """accuracy, 유형별 P/R/F1, macro/weighted F1, 난이도별 accuracy.

    오류 예측은 어떤 유형도 맞히지 못한 오답이며 분모에 포함된다. P/R/F1 은 분모가 0이면 0.
    macro_f1 은 정답이 없는 유형까지 포함한 7개 평균, weighted_f1 은 support 가중 평균.
    """
    n = len(results)
    golds = [r["gold"] for r in results]
    preds = [r["pred"] for r in results]
    per_label = gc.class_prf(golds, preds, LABELS)
    return {
        "n": n,
        "n_errors": sum(r["error"] is not None for r in results),
        "accuracy": gc.div(sum(r["correct"] for r in results), n),
        "macro_f1": sum(m["f1"] for m in per_label.values()) / len(LABELS),
        "weighted_f1": gc.div(sum(m["f1"] * m["support"] for m in per_label.values()), n),
        "per_label": per_label,
        "acc_by_difficulty": gc.acc_by_difficulty(results, lambda r: r["correct"]),
    }


def metric_values(metrics):
    out = {k: metrics[k] for k in ("accuracy", "macro_f1", "weighted_f1")}
    for label in LABELS:
        out[f"f1_{gc.label_key(label)}"] = metrics["per_label"][label]["f1"]
    for d, v in metrics["acc_by_difficulty"].items():
        out[f"acc_{d}"] = v
    return out


def confusion_rows(results):
    """혼동 행렬. 행=정답 7유형, 열=예측 7유형 + 오류 + 합계."""
    rows = [["정답\\예측"] + PRED_COLUMNS + ["합계"]]
    for g in LABELS:
        counts = [sum(r["gold"] == g and r["pred"] == p for r in results) for p in PRED_COLUMNS]
        rows.append([g] + counts + [sum(counts)])
    return rows


# ---------------------------------------------------------------------------
# 저장과 출력
# ---------------------------------------------------------------------------

def prediction_record(r):
    return {
        "id": r["id"], "input": {"report": r["report"]}, "difficulty": r["difficulty"], "tags": r["tags"],
        "gold": {"label": r["gold"]}, "pred": {"category": r["pred"], "basis": r["basis"]},
        "correct": r["correct"],
        **gc.record_common(r),
    }


def print_summary(metrics, results):
    print(f"accuracy    {metrics['accuracy']:.4f}")
    print(f"macro_f1    {metrics['macro_f1']:.4f}")
    print(f"weighted_f1 {metrics['weighted_f1']:.4f}")
    print("난이도별 accuracy: " + ", ".join(f"{d} {fmt(v)}" for d, v in metrics["acc_by_difficulty"].items()))

    print("\n[유형별 지표]")
    table = [["유형", "precision", "recall", "f1", "support"]]
    for label in LABELS:
        m = metrics["per_label"][label]
        table.append([label, fmt(m["precision"]), fmt(m["recall"]), fmt(m["f1"]), m["support"]])
    print(format_table(table))

    print("\n[혼동 행렬] (행=정답, 열=예측)")
    print(format_table(confusion_rows(results)))
    gc.print_errors_and_wrong(results, [r for r in results if not r["correct"]],
                              lambda r: f"{r['gold']} -> {r['pred']}")


SPEC = gc.TaskSpec(
    task=TASK, title="게임 신고 분류 평가", fn_name="classify", default_data=DEFAULT_DATA,
    metric_columns=METRIC_COLUMNS, validate=validate_rows, call=call, build=build_result,
    compute=compute_metrics, metric_values=metric_values, confusion=confusion_rows,
    record=prediction_record, print_summary=print_summary,
)
COLUMNS = SPEC.columns
RUNS_CSV = SPEC.runs_csv


def main(argv=None, task_fn=None, fingerprint_fn=None, model=None, db=None, now=None, versions=None):
    """평가를 실행한다. task_fn(report, version=)->TaskResult 를 주입하면 gamesvc.tasks 를 import 하지 않는다."""
    return gc.run_main(SPEC, argv, task_fn=task_fn, fingerprint_fn=fingerprint_fn, model=model, db=db,
                       now=now, versions=versions)


if __name__ == "__main__":
    sys.exit(main())
