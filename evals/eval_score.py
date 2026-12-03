"""IT 문의 채점 태스크 평가 스크립트.

llm_scoring_<version>.score 로 평가 데이터(evals/score_eval.jsonl)를 채점하고,
처리 판정 정확도/P/R/F1, 지표별 정확 일치율과 MAE, 모델 내부 일관성, 혼동 행렬 2종,
속도와 비용을 계산해 results 폴더에 저장한다. 실행할 때마다 score_runs.csv 에 한 줄이 추가된다.

사용 예:
    .venv/bin/python evals/eval_score.py --change "게이트 지표 설명 보강"
    .venv/bin/python evals/eval_score.py --history
"""

import re
import sys
from datetime import datetime
from pathlib import Path

EVALS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = EVALS_DIR.parent
for _p in (PROJECT_ROOT, EVALS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import eval_common  # noqa: E402
from eval_common import (  # noqa: E402
    DIFFICULTIES, SPEED_COST_COLUMNS, CsvSchemaError, div, fmt, format_table, num, sha12,
)
from pricing import UnknownModelError, pricing_label  # noqa: E402

TASK = "scoring"
METRIC_NAMES = ["정보 충분성", "증상·요청 구체성", "발생 상황·재현 정보", "진단 단서", "요청 명확성",
                "긴급도·영향도 단서"]  # 순서 고정
VERDICTS = ["바로 처리 가능", "추가 확인 후 처리", "재문의 필요"]
VERDICT_SHORT = {"바로 처리 가능": "바로처리", "추가 확인 후 처리": "추가확인", "재문의 필요": "재문의"}  # CSV 컬럼용
FORMAT_ERROR = "형식오류"  # 응답을 파싱하지 못한 문항의 예측 (판정 혼동 행렬 열)
ERROR = "오류"  # 거절/API 예외인 문항의 예측
INVALID = "invalid"  # 읽을 수 없는 지표 값
CATEGORIES = ["장애", "권한", "사용법", "기타", "빈값", ""]  # 1단계 분류 (빈값은 "" 로도 허용)
CONFIDENCES = ["high", "medium", "low"]
NA_INDEXES = (2, 3)  # 장애가 아니면 해당 없음인 지표 3, 4 (0부터 센 위치)
GATE_INDEXES = (0, 4)  # 게이트 지표: 지표 1(정보 충분성), 지표 5(요청 명확성)
READY_RATIO = 70  # 바로 처리 가능의 최소 비율(%)
RAW_EXCERPT_CHARS = 2000  # 형식 오류 문항의 predictions 에 남기는 응답 길이

DEFAULT_DATA = EVALS_DIR / "score_eval.jsonl"
RUNS_CSV = "score_runs.csv"

_M = range(1, 7)
METRIC_COLUMNS = (
    ["accuracy", "macro_f1", "verdict_acc_excl_low"]
    + [f"{m}_{VERDICT_SHORT[v]}" for v in VERDICTS for m in ("precision", "recall", "f1")]
    + [f"acc_m{i}" for i in _M] + [f"mae_m{i}" for i in _M]
    + ["applicability_acc", "metric_exact_acc", "all_metrics_exact_acc", "total_mae",
       "sum_error_rate", "verdict_rule_violation_rate", "format_error_rate",
       "acc_easy", "acc_medium", "acc_hard"]
)
COLUMNS = (
    ["run_id", "date", "datetime", "task", "name", "change", "model", "prompt_sha",
     "data_file", "data_sha", "n", "n_errors", "n_format_errors"]
    + METRIC_COLUMNS + SPEED_COST_COLUMNS
    + ["confusion_file", "metric_confusion_file", "predictions_file"]
)


# ---------------------------------------------------------------------------
# 판정 규칙 (순수 함수)
# ---------------------------------------------------------------------------

def max_score(category):
    """만점: 장애는 지표 6개 모두 적용해 12점, 그 외(권한, 사용법, 기타, 빈값)는 지표 3, 4 가 빠져 8점."""
    return 12 if category == "장애" else 8


def applicable_mask(category):
    """지표 6개 각각이 적용 대상인지(True) 해당 없음인지(False)."""
    return [category == "장애" or i not in NA_INDEXES for i in range(6)]


def ratio_of(total, max_):
    """비율(%) = 합계/만점*100 을 소수점 반올림(0.5 는 올림)한 정수.

    floor(total*100/max + 0.5) 를 정수 연산으로 계산한다: (200*total + max) // (2*max).
    예: 5/8 = 62.5 -> (1000 + 8) // 16 = 63.
    """
    return (200 * total + max_) // (2 * max_)


def verdict_rule(gate1, gate5, total, max_):
    """처리 판정 규칙. 게이트 지표(1, 5) 점수와 합계/만점으로 판정 이름을 돌려준다.

    재문의 필요: 게이트 중 하나라도 0점 / 바로 처리 가능: 게이트 둘 다 2점이고 비율 >= 70 / 그 외 추가 확인 후 처리.
    """
    if gate1 == 0 or gate5 == 0:
        return "재문의 필요"
    if gate1 == 2 and gate5 == 2 and ratio_of(total, max_) >= READY_RATIO:
        return "바로 처리 가능"
    return "추가 확인 후 처리"


def expected_verdict(metrics, category):
    """정답 지표(해당 없음은 None)와 분류로 기대 판정을 계산한다. 합계는 지표 합, 만점은 분류로 정한다."""
    total = sum(m for m in metrics if m is not None)
    return verdict_rule(metrics[GATE_INDEXES[0]], metrics[GATE_INDEXES[1]], total, max_score(category))


# ---------------------------------------------------------------------------
# 데이터 검증
# ---------------------------------------------------------------------------

def _is_score(x):
    return isinstance(x, int) and not isinstance(x, bool) and 0 <= x <= 2


def _check_row(row):
    errs = []
    up = row.get("upstream")
    category = None
    if not isinstance(up, dict):
        errs.append("upstream이 객체가 아닙니다")
    else:
        category = up.get("category")
        if category not in CATEGORIES:
            errs.append(f"upstream.category가 허용 값이 아닙니다 ({category!r})")
        for k in ("basis", "extracted", "to_check"):
            if not isinstance(up.get(k), str):
                errs.append(f"upstream.{k}가 문자열이 아닙니다")
    if row.get("confidence") not in CONFIDENCES:
        errs.append(f"confidence가 high|medium|low가 아닙니다 ({row.get('confidence')!r})")

    gold = row.get("gold")
    if not isinstance(gold, dict):
        return errs + ["gold가 객체가 아닙니다"]
    metrics = gold.get("metrics")
    if not (isinstance(metrics, list) and len(metrics) == 6
            and all(m is None or _is_score(m) for m in metrics)):
        return errs + ["gold.metrics가 길이 6의 리스트(0~2 정수 또는 null)가 아닙니다"]
    if category not in CATEGORIES:
        return errs
    mask = applicable_mask(category)
    mask_errs = [f"gold.metrics[{i + 1}]이 분류({category or '빈값'})의 적용 범위와 맞지 않습니다 "
                 f"({'적용 대상인데 null' if mask[i] else '해당 없음인데 점수가 있음'})"
                 for i in range(6) if mask[i] != (metrics[i] is not None)]
    if mask_errs:
        return errs + mask_errs
    total, max_ = sum(m for m in metrics if m is not None), max_score(category)
    expected = {"total": total, "max": max_, "ratio": ratio_of(total, max_),
                "verdict": expected_verdict(metrics, category)}
    for key, value in expected.items():
        if gold.get(key) != value or isinstance(gold.get(key), bool):
            errs.append(f"gold.{key}가 지표로 계산한 값과 다릅니다 (데이터 {gold.get(key)!r}, 계산 {value!r})")
    return errs


def validate_rows(rows):
    """평가 데이터를 검증해 오류 메시지 리스트를 돌려준다(없으면 빈 리스트)."""
    return eval_common.validate_base(rows, _check_row)


# ---------------------------------------------------------------------------
# 응답 파싱과 일관성 검사 (순수 함수)
# ---------------------------------------------------------------------------

def _number(s):
    f = float(s)
    return int(f) if f == int(f) else f


def parse_score_response(text):
    """채점 응답 텍스트를 읽는다. 절대 예외를 내지 않고, 읽지 못한 부분은 format_errors 에 적는다.

    metrics: 지표 6개 각각 0~2 정수 / None(해당 없음) / INVALID(줄이 없거나 읽을 수 없음, 점수 범위 밖 포함).
    total, max: `- 합계: X/Y` 의 X, Y (못 읽으면 None). ratio: `- 비율: Z%` 의 Z.
    verdict: `- 처리 판정: 이름 — 사유` 의 이름(3종이 아니면 None).
    """
    errors = []
    scores = eval_common.get_section(text, "지표별 점수")
    metrics = []
    for name in METRIC_NAMES:
        m = re.search(rf"^- {re.escape(name)}:[ \t]*(?:(\d+)[ \t]*/[ \t]*(\d+)|해당 없음)", scores, re.MULTILINE)
        if not m:
            metrics.append(INVALID)
            errors.append(f"지표 '{name}' 줄을 읽을 수 없음")
        elif m.group(1) is None:
            metrics.append(None)
        elif m.group(2) == "2" and int(m.group(1)) <= 2:
            metrics.append(int(m.group(1)))
        else:
            metrics.append(INVALID)
            errors.append(f"지표 '{name}' 점수가 0~2/2 범위를 벗어남 ({m.group(1)}/{m.group(2)})")

    summary = eval_common.get_section(text, "종합")
    total = max_ = ratio = verdict = None
    m = re.search(r"(\d+)[ \t]*/[ \t]*(\d+)", eval_common.kv(summary, "합계"))
    if m:
        total, max_ = int(m.group(1)), int(m.group(2))
    else:
        errors.append("합계 X/Y 를 읽을 수 없음")
    m = re.search(r"(\d+(?:\.\d+)?)[ \t]*%", eval_common.kv(summary, "비율"))
    if m:
        ratio = _number(m.group(1))
    else:
        errors.append("비율을 읽을 수 없음")
    v = eval_common.kv(summary, "처리 판정").lstrip("*`\"' ")
    verdict = next((name for name in VERDICTS if v.startswith(name)), None)
    if verdict is None:
        errors.append("처리 판정 이름을 읽을 수 없음")
    return {"metrics": metrics, "total": total, "max": max_, "ratio": ratio, "verdict": verdict,
            "supplement": eval_common.get_section(text, "보충 요청"), "format_errors": errors}


def consistency(parsed):
    """모델 응답의 내부 일관성을 검사한다. 반환: (sum_error, rule_violation, rule_verdict).

    sum_error: 모델이 쓴 합계 != 모델 자신의 지표 점수 합(해당 없음 제외). 지표 6개와 합계를 모두 읽었을 때만 판단.
    rule_violation: 모델 자신의 게이트 지표와 합계/만점(비율은 모델이 쓴 합계와 만점으로 계산)에 판정 규칙을
      적용한 결과(rule_verdict) != 모델이 쓴 판정. 게이트 점수, 합계/만점, 판정을 읽었을 때만 판단.
    판단할 수 없으면 해당 값은 None.
    """
    ms, total, max_ = parsed["metrics"], parsed["total"], parsed["max"]
    sum_error = None
    if total is not None and INVALID not in ms:
        sum_error = total != sum(m for m in ms if m is not None)
    rule_verdict = violation = None
    gates = [ms[i] for i in GATE_INDEXES]
    if all(isinstance(g, int) for g in gates) and total is not None and max_ and parsed["verdict"] is not None:
        rule_verdict = verdict_rule(gates[0], gates[1], total, max_)
        violation = rule_verdict != parsed["verdict"]
    return sum_error, violation, rule_verdict


# ---------------------------------------------------------------------------
# 문항 하나 처리
# ---------------------------------------------------------------------------

def build_result(row, parsed, meas):
    """문항, 파싱 결과(API 오류면 None), 호출 측정값으로 문항별 결과 dict 를 만든다."""
    gold = row["gold"]
    if parsed is None:
        status = "error"
        pred = {"metrics": [INVALID] * 6, "total": None, "max": None, "ratio": None, "verdict": None}
        sum_error = violation = rule_verdict = None
        supplement, format_errors = "", []
    else:
        status = "format_error" if parsed["format_errors"] else "ok"
        pred = {k: parsed[k] for k in ("metrics", "total", "max", "ratio", "verdict")}
        sum_error, violation, rule_verdict = consistency(parsed)
        supplement, format_errors = parsed["supplement"], parsed["format_errors"]
    verdict_state = ERROR if status == "error" else FORMAT_ERROR if status == "format_error" else pred["verdict"]
    return {
        "id": row["id"], "question": row["question"], "upstream": row["upstream"],
        "difficulty": row.get("difficulty"), "confidence": row.get("confidence"),
        "gold": gold, "status": status, "pred": pred, "verdict_state": verdict_state,
        "verdict_correct": verdict_state == gold["verdict"],
        "metric_match": [g == p for g, p in zip(gold["metrics"], pred["metrics"])],  # None == None 도 일치
        "sum_error": sum_error, "rule_violation": violation, "rule_verdict": rule_verdict,
        "format_errors": format_errors, "supplement": supplement,
        "raw_excerpt": meas.get("raw_excerpt"),  # 형식 오류일 때만: 원인을 볼 수 있게 응답 앞부분을 남긴다
        **{k: meas[k] for k in ("latency_sec", "input_tokens", "output_tokens",
                                "cache_read_tokens", "cache_write_tokens")},
        "error": meas["error"],
    }


def predict_one(score_fn, row):
    """문항 하나를 채점하고 결과 dict 를 돌려준다. 예외는 밖으로 던지지 않는다.

    score_fn(question, category, basis, extracted, to_check) 는 API 응답 객체를 돌려주는 함수다.
    거절/예외는 오류(n_errors), 응답을 읽지 못하면 형식 오류(n_format_errors)로 센다.
    """
    up = row["upstream"]
    category = "" if up["category"] == "빈값" else up["category"]  # 서비스처럼 빈값은 "" 로 넘긴다
    meas = eval_common.call_measured(
        lambda: score_fn(row["question"], category, up["basis"], up["extracted"], up["to_check"]))
    parsed = None
    if meas["error"] is None:
        text = eval_common.response_text(meas["response"])
        parsed = parse_score_response(text)
        if parsed["format_errors"]:
            meas["raw_excerpt"] = text[:RAW_EXCERPT_CHARS]
    return build_result(row, parsed, meas)


def run_predictions(rows, score_fn, workers=8):
    """모든 문항을 병렬로 채점해 (id 순 결과 리스트, wall_sec) 를 돌려준다."""
    results, wall_sec = eval_common.run_parallel(rows, lambda r: predict_one(score_fn, r), workers)
    return sorted(results, key=lambda r: r["id"]), wall_sec


# ---------------------------------------------------------------------------
# 지표 계산 (순수 함수)
# ---------------------------------------------------------------------------

def compute_metrics(results):
    """문항별 결과 리스트(build_result)로 모든 지표를 계산한다. 분모가 0이면 P/R/F1 은 0, 그 외 비율/MAE 는 None."""
    n = len(results)
    states = [r["verdict_state"] for r in results]
    golds = [r["gold"]["verdict"] for r in results]

    per_class = {}
    for v in VERDICTS:
        tp = sum(g == v and s == v for g, s in zip(golds, states))
        p, rec = div(tp, sum(s == v for s in states)), div(tp, sum(g == v for g in golds))
        per_class[v] = {"precision": p, "recall": rec, "f1": div(2 * p * rec, p + rec),
                        "support": sum(g == v for g in golds)}

    def acc(items):
        return div(sum(r["verdict_correct"] for r in items), len(items)) if items else None

    per_metric = []
    for k in range(6):
        applicable = [r for r in results if r["gold"]["metrics"][k] is not None]
        diffs = [abs(r["pred"]["metrics"][k] - r["gold"]["metrics"][k]) for r in applicable
                 if isinstance(r["pred"]["metrics"][k], int)]  # 해당 없음/읽지 못한 예측은 MAE 에서 제외
        per_metric.append({
            "acc": div(sum(r["metric_match"][k] for r in applicable), len(applicable)) if applicable else None,
            "mae": sum(diffs) / len(diffs) if diffs else None,
            "n_applicable": len(applicable),
        })

    # 해당 없음 여부 일치: 문항 x 지표 쌍 중 (정답이 해당 없음) == (예측이 해당 없음) 이고 예측을 읽은 쌍
    app_pairs = [(g is None) == (p is None) and p != INVALID
                 for r in results for g, p in zip(r["gold"]["metrics"], r["pred"]["metrics"])]
    exact_pairs = [m for r in results for g, m in zip(r["gold"]["metrics"], r["metric_match"]) if g is not None]
    total_diffs = [abs(r["pred"]["total"] - r["gold"]["total"]) for r in results if r["pred"]["total"] is not None]
    sums = [r["sum_error"] for r in results if r["sum_error"] is not None]
    rules = [r["rule_violation"] for r in results if r["rule_violation"] is not None]
    n_format = sum(r["status"] == "format_error" for r in results)
    return {
        "n": n,
        "n_errors": sum(r["status"] == "error" for r in results),
        "n_format_errors": n_format,
        "accuracy": div(sum(r["verdict_correct"] for r in results), n),
        "macro_f1": sum(c["f1"] for c in per_class.values()) / len(VERDICTS),
        "per_class": per_class,
        "verdict_acc_excl_low": acc([r for r in results if r["confidence"] != "low"]),
        "acc_by_difficulty": {d: acc([r for r in results if r["difficulty"] == d]) for d in DIFFICULTIES},
        "per_metric": per_metric,
        "applicability_acc": div(sum(app_pairs), len(app_pairs)) if app_pairs else None,
        "metric_exact_acc": div(sum(exact_pairs), len(exact_pairs)) if exact_pairs else None,
        "all_metrics_exact_acc": div(sum(all(r["metric_match"]) for r in results), n),
        "total_mae": sum(total_diffs) / len(total_diffs) if total_diffs else None,
        "sum_error_rate": sum(sums) / len(sums) if sums else None,
        "verdict_rule_violation_rate": sum(rules) / len(rules) if rules else None,
        "format_error_rate": div(n_format, n),
    }


def verdict_confusion_rows(results):
    """처리 판정 혼동 행렬. 행=정답 3종, 열=예측 3종 + 형식오류 + 오류 + 합계."""
    cols = VERDICTS + [FORMAT_ERROR, ERROR]
    rows = [["정답\\예측"] + cols + ["합계"]]
    for g in VERDICTS:
        counts = [sum(r["gold"]["verdict"] == g and r["verdict_state"] == c for r in results) for c in cols]
        rows.append([g] + counts + [sum(counts)])
    return rows


def metric_confusion_rows(results):
    """지표별 혼동 행렬(long 형식). 정답이 적용 대상(0/1/2점)인 문항만 센다.

    pred_NA: 모델이 해당 없음이라 답함, pred_invalid: 읽을 수 없음(형식 오류와 API 오류 문항 포함).
    """
    rows = [["metric", "gold_score", "pred_0", "pred_1", "pred_2", "pred_NA", "pred_invalid", "합계"]]
    for k in range(6):
        for score in (0, 1, 2):
            preds = [r["pred"]["metrics"][k] for r in results if r["gold"]["metrics"][k] == score]
            counts = [sum(p == c for p in preds) for c in (0, 1, 2)]
            na, invalid = sum(p is None for p in preds), sum(p == INVALID for p in preds)
            rows.append([f"m{k + 1}", score] + counts + [na, invalid, len(preds)])
    return rows


# ---------------------------------------------------------------------------
# 파일 저장
# ---------------------------------------------------------------------------

def prediction_record(r):
    """predictions JSONL 한 줄: 정답/예측 지표, 합계, 판정, 지표별 일치, 일관성 위반, 보충 요청, 측정값."""
    return {
        "id": r["id"], "question": r["question"], "difficulty": r["difficulty"],
        "confidence": r["confidence"], "category": r["upstream"]["category"],
        "gold": r["gold"], "pred": r["pred"], "verdict_state": r["verdict_state"],
        "verdict_correct": r["verdict_correct"], "metric_match": r["metric_match"],
        "sum_error": r["sum_error"], "rule_violation": r["rule_violation"], "rule_verdict": r["rule_verdict"],
        "status": r["status"], "format_errors": r["format_errors"], "raw_excerpt": r["raw_excerpt"],
        "supplement": r["supplement"],
        "latency_sec": round(r["latency_sec"], 4), "input_tokens": r["input_tokens"],
        "output_tokens": r["output_tokens"], "cache_read_tokens": r["cache_read_tokens"],
        "cache_write_tokens": r["cache_write_tokens"], "cost_usd": r["cost_usd"], "error": r["error"],
    }


def build_run_row(*, run_id, now, name, change, model, prompt_sha, data_file, data_sha,
                  metrics, results, wall_sec, confusion_file, metric_confusion_file, predictions_file):
    """score_runs.csv 한 줄(dict)을 만든다."""
    row = {
        "run_id": run_id, "date": f"{now:%Y-%m-%d}", "datetime": now.isoformat(timespec="seconds"),
        "task": TASK, "name": name, "change": change, "model": model, "prompt_sha": prompt_sha,
        "data_file": data_file, "data_sha": data_sha, "n": metrics["n"], "n_errors": metrics["n_errors"],
        "n_format_errors": metrics["n_format_errors"],
        **eval_common.speed_cost_columns(results, wall_sec, model),
        "confusion_file": confusion_file, "metric_confusion_file": metric_confusion_file,
        "predictions_file": predictions_file,
    }
    for key in ("accuracy", "macro_f1", "verdict_acc_excl_low", "applicability_acc", "metric_exact_acc",
                "all_metrics_exact_acc", "total_mae", "sum_error_rate", "verdict_rule_violation_rate",
                "format_error_rate"):
        row[key] = num(metrics[key])
    for v in VERDICTS:
        for k in ("precision", "recall", "f1"):
            row[f"{k}_{VERDICT_SHORT[v]}"] = num(metrics["per_class"][v][k])
    for i, m in enumerate(metrics["per_metric"], start=1):
        row[f"acc_m{i}"] = num(m["acc"])
        row[f"mae_m{i}"] = num(m["mae"])
    for d in DIFFICULTIES:
        row[f"acc_{d}"] = num(metrics["acc_by_difficulty"][d])
    return {c: row[c] for c in COLUMNS}


# ---------------------------------------------------------------------------
# 콘솔 출력
# ---------------------------------------------------------------------------

def print_summary(*, run_id, change, name, model, prompt_sha, metrics, results, wall_sec, paths):
    eval_common.print_run_header(
        run_id=run_id, name=name, change=change, model=model, prompt_sha=prompt_sha,
        n=metrics["n"], n_errors=metrics["n_errors"], extra=f"형식 오류: {metrics['n_format_errors']}")
    print(f"accuracy (처리 판정)      {metrics['accuracy']:.4f}")
    print(f"macro_f1                  {metrics['macro_f1']:.4f}")
    print(f"verdict_acc_excl_low      {fmt(metrics['verdict_acc_excl_low'])}")
    print("난이도별 accuracy: " + ", ".join(f"{d} {fmt(v)}" for d, v in metrics["acc_by_difficulty"].items()))
    print(f"applicability_acc         {fmt(metrics['applicability_acc'])}")
    print(f"metric_exact_acc          {fmt(metrics['metric_exact_acc'])}")
    print(f"all_metrics_exact_acc     {fmt(metrics['all_metrics_exact_acc'])}")
    print(f"total_mae                 {fmt(metrics['total_mae'])}")
    print(f"sum_error_rate            {fmt(metrics['sum_error_rate'])}")
    print(f"verdict_rule_violation    {fmt(metrics['verdict_rule_violation_rate'])}")
    print(f"format_error_rate         {fmt(metrics['format_error_rate'])}")

    print("\n[판정별 지표]")
    table = [["판정", "precision", "recall", "f1", "support"]]
    for v in VERDICTS:
        m = metrics["per_class"][v]
        table.append([v, fmt(m["precision"]), fmt(m["recall"]), fmt(m["f1"]), m["support"]])
    print(format_table(table))

    print("\n[지표별 정확 일치율 / MAE]")
    table = [["지표", "acc", "mae", "적용 문항"]]
    for i, m in enumerate(metrics["per_metric"]):
        table.append([f"m{i + 1} {METRIC_NAMES[i]}", fmt(m["acc"]), fmt(m["mae"]), m["n_applicable"]])
    print(format_table(table))

    print("\n[혼동 행렬: 처리 판정] (행=정답, 열=예측)")
    print(format_table(verdict_confusion_rows(results)))

    wrong = [r for r in results if not r["verdict_correct"]]
    print(f"\n[판정이 틀린 문항] {len(wrong)}개" + (" (앞 20개만 표시)" if len(wrong) > 20 else ""))
    for r in wrong[:20]:
        extra = f"  [{r['error']}]" if r["error"] else ""
        print(f"  {r['id']}: {r['gold']['verdict']} -> {r['verdict_state']}{extra}")

    eval_common.print_speed_cost(results, wall_sec, model)
    eval_common.print_saved(paths)


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------

def build_parser():
    p = eval_common.common_parser("IT 문의 채점 태스크 평가", DEFAULT_DATA)
    p.add_argument("--version", default="v2", help="평가할 채점기 버전: llm_scoring_<version>.py (기본 v2)")
    return p


def main(argv=None, score_fn=None, model=None, now=None):
    """평가를 실행한다. score_fn(question, category, basis, extracted, to_check)->응답 을 주입하면 API를 부르지 않는다."""
    parser = build_parser()
    args = parser.parse_args(argv)
    results_dir = Path(args.results_dir)
    runs_csv = results_dir / RUNS_CSV

    if args.history:
        try:
            eval_common.print_history(runs_csv, COLUMNS, None,
                                      ["date", "change", "n", "accuracy", "macro_f1", "prompt_sha"])
        except CsvSchemaError as e:
            sys.exit(f"오류: {e}")
        return 0

    eval_common.check_run_args(parser, args)
    rows, data_path = eval_common.load_eval_rows(args, validate_rows)

    module = eval_common.load_task_module("llm_scoring", args.version)
    prompt_text = module.SYSTEM_PROMPT
    model = model or eval_common.detect_model_of(module.score)
    try:
        pricing_label(model)  # 단가 없는 모델이면 호출 비용이 들기 전에 중단한다
        eval_common.check_runs_csv(runs_csv, COLUMNS)
    except (UnknownModelError, CsvSchemaError) as e:
        sys.exit(f"오류: {e}")

    if score_fn is None:
        client = eval_common.make_client()
        score_fn = lambda q, c, b, e, t: module.score(client, q, c, b, e, t)  # noqa: E731

    now = now or datetime.now()
    prompt_sha = sha12(prompt_text.encode("utf-8"))
    data_sha = sha12(data_path.read_bytes())
    run_id = eval_common.make_run_id(
        now, prompt_sha, eval_common.taken_run_ids(
            results_dir, RUNS_CSV, COLUMNS, subdirs=("confusion", "metric_confusion", "predictions")))

    print(f"평가 시작: {len(rows)}문항, workers={args.workers}, 모델={model}", file=sys.stderr)
    results, wall_sec = run_predictions(rows, score_fn, args.workers)
    eval_common.attach_costs(results, model)
    metrics = compute_metrics(results)

    confusion_rel = f"confusion/{run_id}.csv"
    metric_confusion_rel = f"metric_confusion/{run_id}.csv"
    predictions_rel = f"predictions/{run_id}.jsonl"
    eval_common.write_matrix_csv(results_dir / confusion_rel, verdict_confusion_rows(results))
    eval_common.write_matrix_csv(results_dir / metric_confusion_rel, metric_confusion_rows(results))
    eval_common.write_jsonl(results_dir / predictions_rel, [prediction_record(r) for r in results])
    row = build_run_row(
        run_id=run_id, now=now, name=args.name, change=args.change, model=model,
        prompt_sha=prompt_sha, data_file=eval_common.relative_to_root(data_path), data_sha=data_sha,
        metrics=metrics, results=results, wall_sec=wall_sec, confusion_file=confusion_rel,
        metric_confusion_file=metric_confusion_rel, predictions_file=predictions_rel,
    )
    eval_common.append_run_row(runs_csv, row, COLUMNS)  # 마지막에 기록해서 반쪽짜리 행이 남지 않게 한다

    print_summary(
        run_id=run_id, change=args.change, name=args.name, model=model, prompt_sha=prompt_sha,
        metrics=metrics, results=results, wall_sec=wall_sec,
        paths=[results_dir / confusion_rel, results_dir / metric_confusion_rel,
               results_dir / predictions_rel, runs_csv],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
