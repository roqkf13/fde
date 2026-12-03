"""대상·근거 추출(2단계) 평가 스크립트 — K-HATERS 2.0 실데이터.

hatejudge.tasks.extract 에 댓글과 정답 등급을 넣어(앞 단계와 따로 잰다) 공격 대상 유형과 근거 구간을 뽑고,
대상 유형 완전 일치율·micro F1, 근거 구간의 글자 단위 F1, 속도와 비용을 계산해 evals/hatejudge/results 에 저장한다.

- 근거 구간: 모델이 옮긴 문자열을 댓글에서 찾아 글자 위치로 바꿔 정답 오프셋과 비교한다(hj_common.spans_to_chars).
  못 찾은 문자열은 그 길이만큼 오답(FP)이다. 정답 구간이 비어 있는 문항(작업자가 표시하지 않음)은 구간 지표에서 뺀다.
- 오류 문항: 대상 유형은 정답 개수만큼 FN, 정답 구간이 있으면 그 글자 전부 FN.

사용 예:
    .venv/bin/python evals/hatejudge/eval_ext.py --change "기준선" --name baseline --repeat 3
"""

import sys
from pathlib import Path

_HJ_DIR = Path(__file__).resolve().parent
if str(_HJ_DIR) not in sys.path:
    sys.path.insert(0, str(_HJ_DIR))

import hj_common as hc  # noqa: E402
from hj_common import TARGETS, fmt, format_table  # noqa: E402

TASK = "ext"
DEFAULT_DATA = hc.DATA_DIR / "ext.jsonl"
METRIC_COLUMNS = ["target_exact", "target_micro_f1", "target_precision", "target_recall",
                  "off_span_f1", "tgt_span_f1", "n_off_span_rows", "n_tgt_span_rows", "span_missing_rate"]
HEADLINE = ["target_micro_f1", "off_span_f1", "tgt_span_f1"]
SPANS = {"off": ("offensive_offsets", "offensive_spans"), "tgt": ("target_offsets", "target_spans")}


def _offsets_ok(offsets, n):
    return isinstance(offsets, list) and all(
        isinstance(o, list) and len(o) == 2 and all(isinstance(x, int) for x in o) and 0 <= o[0] < o[1] <= n
        for o in offsets)


def _check_row(row):
    errors = []
    targets = row.get("targets")
    if not isinstance(targets, list) or any(t not in TARGETS for t in targets):
        errors.append(f"targets가 허용 대상 유형 목록이 아닙니다 ({targets!r})")
    n = len(row.get("text") or "")
    for key in ("offensive_offsets", "target_offsets"):
        if not _offsets_ok(row.get(key), n):
            errors.append(f"{key}가 [start, end] 목록이 아니거나 댓글 길이를 넘습니다")
    return errors


def validate_rows(rows):
    return hc.validate_rows(rows, _check_row)


def call(task_fn, row, version):
    return task_fn(row["text"], row["label"], version=version)


def build_result(row, meas):
    """문항, 측정값으로 결과 dict. 출력 형식이 틀리거나 허용 밖 대상 유형이면 오류."""
    error, out = meas["error"], meas["output"] or {}
    pred_targets, pred_spans = [], {"off": [], "tgt": []}
    if error is None:
        targets = out.get("targets")
        spans = {k: out.get(field) for k, (_, field) in SPANS.items()}
        if not isinstance(targets, list) or any(not isinstance(s, list) for s in spans.values()):
            error = "출력 형식이 다름 (targets/offensive_spans/target_spans 가 목록이 아님)"
        elif any(t not in TARGETS for t in targets):
            error = f"허용되지 않은 대상 유형: {[t for t in targets if t not in TARGETS]!r}"
        else:
            pred_targets, pred_spans = list(targets), {k: [str(s) for s in v] for k, v in spans.items()}
    gold_targets = list(row["targets"])
    return {
        "id": row["id"], "text": row["text"], "label": row["label"],
        "gold_targets": gold_targets, "pred_targets": pred_targets,
        "gold_offsets": {k: row[off] for k, (off, _) in SPANS.items()}, "pred_spans": pred_spans,
        "target_exact": error is None and set(pred_targets) == set(gold_targets),
        **hc.item_common(meas, error),
    }


def _span_scores(r, kind):
    """(char_prf dict, 못 찾은 span 수, 예측 span 수). 오류 문항은 예측 없음으로 본다."""
    gold = hc.offsets_to_chars(r["gold_offsets"][kind])
    spans = [] if r["error"] else r["pred_spans"][kind]
    pred, missing_chars = hc.spans_to_chars(r["text"], spans, gold)
    n_missing = sum(1 for s in spans if s.strip(hc._QUOTES) and s.strip(hc._QUOTES) not in r["text"])
    return hc.char_prf(pred, missing_chars, gold), n_missing, len([s for s in spans if s.strip(hc._QUOTES)])


def compute_metrics(results):
    n = len(results)
    tp = sum(len(set(r["pred_targets"]) & set(r["gold_targets"])) for r in results)
    fp = sum(len(set(r["pred_targets"]) - set(r["gold_targets"])) for r in results)
    fn = sum(len(set(r["gold_targets"]) - set(r["pred_targets"])) for r in results)
    p, rc, f = hc.prf(tp, fp, fn)
    metrics = {
        "n": n, "n_errors": sum(r["error"] is not None for r in results),
        "target_exact": hc.div(sum(r["target_exact"] for r in results), n),
        "target_micro_f1": f, "target_precision": p, "target_recall": rc,
    }
    missing = predicted = 0
    for kind in SPANS:
        totals, n_rows = {"tp": 0, "fp": 0, "fn": 0}, 0
        for r in results:
            score, n_missing, n_pred = _span_scores(r, kind)
            missing, predicted = missing + n_missing, predicted + n_pred
            if r["gold_offsets"][kind]:  # 정답 구간이 있는 문항만 구간 지표에 넣는다
                n_rows += 1
                for key in totals:
                    totals[key] += score[key]
        metrics[f"n_{kind}_span_rows"] = n_rows
        metrics[f"{kind}_span_f1"] = hc.prf(totals["tp"], totals["fp"], totals["fn"])[2] if n_rows else None
        metrics[f"{kind}_span_counts"] = totals
    metrics["span_missing_rate"] = missing / predicted if predicted else None
    return metrics


def metric_values(metrics):
    return {k: metrics[k] for k in METRIC_COLUMNS}


def confusion_rows(results):
    """대상 유형별 TP/FP/FN/support (long 형식)."""
    rows = [["대상 유형", "TP", "FP", "FN", "support"]]
    for t in TARGETS:
        g = [t in r["gold_targets"] for r in results]
        p = [t in r["pred_targets"] for r in results]
        rows.append([t, sum(a and b for a, b in zip(g, p)), sum(b and not a for a, b in zip(g, p)),
                     sum(a and not b for a, b in zip(g, p)), sum(g)])
    return rows


def prediction_record(r):
    return {
        "id": r["id"], "input": {"text": r["text"], "label": r["label"]},
        "gold": {"targets": r["gold_targets"], "offensive_offsets": r["gold_offsets"]["off"],
                 "target_offsets": r["gold_offsets"]["tgt"]},
        "pred": {"targets": r["pred_targets"], "offensive_spans": r["pred_spans"]["off"],
                 "target_spans": r["pred_spans"]["tgt"]},
        "target_exact": r["target_exact"],
        **hc.record_common(r),
    }


def print_summary(metrics, results):
    for k in METRIC_COLUMNS:
        v = metrics[k]
        print(f"{k:<18}{fmt(v) if isinstance(v, float) else v}")
    print("\n[대상 유형별] TP/FP/FN")
    print(format_table(confusion_rows(results)))
    hc.print_errors_and_wrong(results, [r for r in results if not r["target_exact"]],
                              lambda r: f"{sorted(r['gold_targets'])} -> {sorted(r['pred_targets'])}")


SPEC = hc.TaskSpec(
    task=TASK, title="대상·근거 추출 평가 (K-HATERS 2.0)", fn_name="extract", default_data=DEFAULT_DATA,
    metric_columns=METRIC_COLUMNS, headline=HEADLINE, validate=validate_rows, call=call, build=build_result,
    compute=compute_metrics, metric_values=metric_values, confusion=confusion_rows,
    record=prediction_record, print_summary=print_summary,
)
COLUMNS = SPEC.columns
RUNS_CSV = SPEC.runs_csv


def main(argv=None, task_fn=None, fingerprint_fn=None, model=None, now=None, versions=None):
    """평가를 실행한다. task_fn(text, label, version=)->TaskResult 를 주입하면 hatejudge.tasks 를 import 하지 않는다."""
    return hc.run_main(SPEC, argv, task_fn=task_fn, fingerprint_fn=fingerprint_fn, model=model, now=now,
                       versions=versions)


if __name__ == "__main__":
    sys.exit(main())
