"""댓글 판정(1단계) 평가 스크립트 — K-HATERS 2.0 실데이터.

hatejudge.tasks.judge 로 evals/hatejudge/data/judge.jsonl 의 댓글을 네 등급(normal / offensive / L1_hate / L2_hate)으로
판정하고 accuracy, macro/weighted F1, 등급별 F1, 이진 정확도(normal vs 나머지), 혼동 행렬, 속도와 비용을 계산해
evals/hatejudge/results 에 저장한다. 실행할 때마다 judge_runs.csv 에 한 줄이 추가된다.

사용 예:
    .venv/bin/python evals/hatejudge/eval_judge.py --change "기준선" --name baseline --repeat 3 --version v1
    .venv/bin/python evals/hatejudge/eval_judge.py --history
"""

import sys
from pathlib import Path

_HJ_DIR = Path(__file__).resolve().parent
if str(_HJ_DIR) not in sys.path:
    sys.path.insert(0, str(_HJ_DIR))

import hj_common as hc  # noqa: E402
from hj_common import ERROR, LABELS, fmt, format_table  # noqa: E402

TASK = "judge"
PRED_COLUMNS = LABELS + [ERROR]
DEFAULT_DATA = hc.DATA_DIR / "judge.jsonl"
METRIC_COLUMNS = ["accuracy", "macro_f1", "weighted_f1", "binary_acc",
                  "f1_normal", "f1_offensive", "f1_L1_hate", "f1_L2_hate"]
HEADLINE = ["accuracy", "macro_f1", "binary_acc"]


def validate_rows(rows):
    return hc.validate_rows(rows, lambda row: [])


def call(task_fn, row, version):
    return task_fn(row["text"], version=version)


def build_result(row, meas):
    """문항, 측정값으로 결과 dict 를 만든다. 오류이거나 등급이 4종이 아니면 예측은 '오류'."""
    pred, basis, error = ERROR, "", meas["error"]
    if error is None:
        label = meas["output"].get("label")
        basis = meas["output"].get("basis") or ""
        if label in LABELS:
            pred = label
        else:
            error = f"허용되지 않은 등급: {label!r}"
    gold = row["label"]
    return {
        "id": row["id"], "text": row["text"], "gold": gold, "pred": pred, "basis": basis,
        "correct": pred == gold,
        # 이진(normal vs 나머지): 오류는 틀린 것으로 센다
        "bin_correct": pred != ERROR and (pred == "normal") == (gold == "normal"),
        **hc.item_common(meas, error),
    }


def compute_metrics(results):
    n = len(results)
    golds = [r["gold"] for r in results]
    preds = [r["pred"] for r in results]
    per_label = hc.class_prf(golds, preds, LABELS)
    return {
        "n": n,
        "n_errors": sum(r["error"] is not None for r in results),
        "accuracy": hc.div(sum(r["correct"] for r in results), n),
        "macro_f1": sum(m["f1"] for m in per_label.values()) / len(LABELS),
        "weighted_f1": hc.div(sum(m["f1"] * m["support"] for m in per_label.values()), n),
        "binary_acc": hc.div(sum(r["bin_correct"] for r in results), n),
        "per_label": per_label,
    }


def metric_values(metrics):
    out = {k: metrics[k] for k in ("accuracy", "macro_f1", "weighted_f1", "binary_acc")}
    for label in LABELS:
        out[f"f1_{label}"] = metrics["per_label"][label]["f1"]
    return out


def confusion_rows(results):
    """혼동 행렬. 행=정답 4등급, 열=예측 4등급 + 오류 + 합계."""
    rows = [["정답\\예측"] + PRED_COLUMNS + ["합계"]]
    for g in LABELS:
        counts = [sum(r["gold"] == g and r["pred"] == p for r in results) for p in PRED_COLUMNS]
        rows.append([g] + counts + [sum(counts)])
    return rows


def prediction_record(r):
    return {
        "id": r["id"], "input": {"text": r["text"]}, "gold": {"label": r["gold"]},
        "pred": {"label": r["pred"], "basis": r["basis"]}, "correct": r["correct"],
        "bin_correct": r["bin_correct"],
        **hc.record_common(r),
    }


def print_summary(metrics, results):
    for k in ("accuracy", "macro_f1", "weighted_f1", "binary_acc"):
        print(f"{k:<12}{metrics[k]:.4f}")
    print("\n[등급별 지표]")
    table = [["등급", "precision", "recall", "f1", "support"]]
    for label in LABELS:
        m = metrics["per_label"][label]
        table.append([label, fmt(m["precision"]), fmt(m["recall"]), fmt(m["f1"]), m["support"]])
    print(format_table(table))
    print("\n[혼동 행렬] (행=정답, 열=예측)")
    print(format_table(confusion_rows(results)))
    hc.print_errors_and_wrong(results, [r for r in results if not r["correct"]],
                              lambda r: f"{r['gold']} -> {r['pred']}")


SPEC = hc.TaskSpec(
    task=TASK, title="댓글 판정 평가 (K-HATERS 2.0)", fn_name="judge", default_data=DEFAULT_DATA,
    metric_columns=METRIC_COLUMNS, headline=HEADLINE, validate=validate_rows, call=call, build=build_result,
    compute=compute_metrics, metric_values=metric_values, confusion=confusion_rows,
    record=prediction_record, print_summary=print_summary,
)
COLUMNS = SPEC.columns
RUNS_CSV = SPEC.runs_csv


def main(argv=None, task_fn=None, fingerprint_fn=None, model=None, now=None, versions=None):
    """평가를 실행한다. task_fn(text, version=)->TaskResult 를 주입하면 hatejudge.tasks 를 import 하지 않는다."""
    return hc.run_main(SPEC, argv, task_fn=task_fn, fingerprint_fn=fingerprint_fn, model=model, now=now,
                       versions=versions)


if __name__ == "__main__":
    sys.exit(main())
