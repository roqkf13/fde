"""IT 문의 정보 추출 태스크 평가 스크립트.

llm_extract_<version>.extract 로 평가 데이터(evals/ext_eval.jsonl)에서 asset_id, os, 증상을 추출하고,
필드별 정확도/P/R/F1, 증상 키워드 재현율, 환각률, 혼동 행렬, 속도와 비용을 계산해 results 폴더에 저장한다.
실행할 때마다 ext_runs.csv 에 한 줄이 추가된다.

사용 예:
    .venv/bin/python evals/eval_ext.py --change "프롬프트에 모른다고 한 항목 규칙 추가"
    .venv/bin/python evals/eval_ext.py --history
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

TASK = "extraction"
NONE = "없음"  # 값이 없다는 뜻 (정답과 예측 모두)
ERROR = "오류"  # 거절/예외/파싱 불가일 때의 예측
UPSTREAM_CATEGORIES = ["장애", "권한", "사용법", "기타", "빈값", ""]  # 1단계 분류 결과 (빈값은 "" 로도 허용)
FIELDS = ["asset_id", "os", "symptom_presence"]  # 지표 이름에 쓰는 필드 순서
STATE_OK, STATE_OTHER, STATE_NONE, STATE_ERR = "정답 값", "다른 값", "없음", "오류"  # asset_id/os 의 예측 상태
SYM_YES, SYM_NO = "있음", "없음"  # 증상의 예측 상태 (오류는 STATE_ERR 와 같은 "오류")

DEFAULT_DATA = EVALS_DIR / "ext_eval.jsonl"
RUNS_CSV = "ext_runs.csv"
RAW_EXCERPT_CHARS = 2000  # 파싱 불가 문항의 predictions 에 남기는 응답 길이

METRIC_COLUMNS = (
    [f"{m}_{f}" for f in ("asset_id", "os") for m in ("acc", "f1", "precision", "recall")]
    + [f"{m}_symptom_presence" for m in ("acc", "f1", "precision", "recall")]
    + ["symptom_kw_recall", "macro_f1", "item_exact_acc", "hallucination_rate",
       "acc_easy", "acc_medium", "acc_hard"]
)
COLUMNS = (
    ["run_id", "date", "datetime", "task", "name", "change", "model", "prompt_sha",
     "data_file", "data_sha", "n", "n_errors"]
    + METRIC_COLUMNS + SPEED_COST_COLUMNS + ["confusion_file", "predictions_file"]
)

_ASSET_RE = re.compile(r"[A-Za-z]{2,4}-\d{3,5}")


# ---------------------------------------------------------------------------
# 데이터 검증
# ---------------------------------------------------------------------------

def _check_row(row):
    errs = []
    up = row.get("upstream")
    if not isinstance(up, dict):
        errs.append("upstream이 객체가 아닙니다")
    else:
        if up.get("category") not in UPSTREAM_CATEGORIES:
            errs.append(f"upstream.category가 허용 값이 아닙니다 ({up.get('category')!r})")
        if not isinstance(up.get("basis"), str):
            errs.append("upstream.basis가 문자열이 아닙니다")
    asset = row.get("asset_id")
    if asset != NONE and not (isinstance(asset, str) and _ASSET_RE.fullmatch(asset)):
        errs.append(f"asset_id가 자산번호 형식(예: NB-0392) 또는 '없음'이 아닙니다 ({asset!r})")
    if not isinstance(row.get("os"), str) or not row.get("os").strip():
        errs.append("os가 비어 있거나 문자열이 아닙니다 (없으면 '없음')")
    present = row.get("symptom_present")
    if not isinstance(present, bool):
        errs.append("symptom_present가 true/false가 아닙니다")
    groups = row.get("symptom_keywords")
    if not isinstance(groups, list) or not all(
            isinstance(g, list) and g and all(isinstance(k, str) and k.strip() for k in g) for g in groups):
        errs.append("symptom_keywords가 '비어 있지 않은 문자열 리스트'의 리스트가 아닙니다")
    elif present is True and not groups:
        errs.append("symptom_present가 true인데 symptom_keywords가 비어 있습니다")
    return errs


def validate_rows(rows):
    """평가 데이터를 검증해 오류 메시지 리스트를 돌려준다(없으면 빈 리스트)."""
    return eval_common.validate_base(rows, _check_row)


# ---------------------------------------------------------------------------
# 응답 파싱과 정규화 (순수 함수)
# ---------------------------------------------------------------------------

class ExtractParseError(Exception):
    """추출 결과 섹션을 읽을 수 없을 때 발생한다."""


_NONE_RE = re.compile(r"^없음(?![0-9A-Za-z가-힣])")


def clean_value(raw):
    """값 문자열을 다듬는다. 비었거나 '없음'(뒤에 설명이 붙어도)으로 시작하면 '없음'."""
    v = (raw or "").strip().strip("`*\"'").strip()
    return NONE if not v or _NONE_RE.match(v) else v


def parse_extraction_text(text):
    """응답 텍스트의 `## 추출 결과` 세 줄을 읽는다. 읽을 수 없으면 ExtractParseError.

    돌려주는 값: asset_id_raw, os_raw, symptom_raw (없으면 "없음"), to_check(`## 확인 필요 사항` 본문).
    세 줄 중 일부만 있으면 나머지는 "없음", 섹션이 없거나 세 줄이 모두 없으면 파싱 불가.
    """
    section = eval_common.get_section(text, "추출 결과")
    if not section:
        raise ExtractParseError("`## 추출 결과` 섹션이 없습니다")
    raw = {key: eval_common.kv(section, label)
           for key, label in (("asset_id_raw", "asset_id"), ("os_raw", "os"), ("symptom_raw", "증상"))}
    if not any(re.search(rf"^- {label}:", section, re.MULTILINE) for label in ("asset_id", "os", "증상")):
        raise ExtractParseError("`## 추출 결과` 에서 asset_id/os/증상 줄을 찾을 수 없습니다")
    out = {k: clean_value(v) for k, v in raw.items()}
    out["to_check"] = eval_common.get_section(text, "확인 필요 사항")
    return out


def normalize_asset_id(value):
    """서비스(itsvc/memory.py)와 같은 규칙: 정규식의 첫 일치를 대문자로, 없으면 '없음'."""
    m = _ASSET_RE.search(value or "")
    return m.group(0).upper() if m else NONE


def normalize_os(value):
    """os 비교용 정규화: 괄호 안 내용 제거 -> 공백 제거 -> 소문자."""
    v = re.sub(r"\([^)]*\)|（[^）]*）", "", value or "")
    return re.sub(r"\s+", "", v).lower()


def os_match(gold, pred):
    """os 일치 여부. 둘 다 '없음'이면 일치, 하나만 '없음'이면 불일치.

    정규화한 값이 같거나, 예측이 정답으로 시작하고 남은 부분에 숫자가 없으면 일치한다.
      정답 "macOS 14", 예측 "macOS 14 Sonoma" -> 남은 "sonoma" 에 숫자 없음 -> 일치
      정답 "Windows",  예측 "Windows 11"       -> 남은 "11" 에 숫자 있음 -> 불일치
    """
    if gold == NONE or pred == NONE:
        return gold == pred
    g, p = normalize_os(gold), normalize_os(pred)
    return p == g or (p.startswith(g) and not re.search(r"\d", p[len(g):]))


def field_state(gold, pred, match):
    """asset_id/os 의 예측 상태: 정답 값 / 다른 값 / 없음 / 오류.

    gold, pred 는 값 또는 "없음", pred 는 "오류"일 수도 있다. match(gold, pred) 는 값끼리의 일치 함수.
    정답이 "없음"인데 예측이 값이면 "다른 값"(환각)이고, 정답이 "없음"이면 "정답 값"은 나오지 않는다.
    """
    if pred == ERROR:
        return STATE_ERR
    if pred == NONE:
        return STATE_NONE
    if gold != NONE and match(gold, pred):
        return STATE_OK
    return STATE_OTHER


def symptom_state(pred):
    """증상 예측 상태: 있음(없음이 아닌 값) / 없음 / 오류."""
    return STATE_ERR if pred == ERROR else (SYM_NO if pred == NONE else SYM_YES)


def field_correct(gold_has_value, state):
    """필드가 맞았는지: 정답이 값이면 '정답 값', 정답이 없음이면 예측도 '없음'. 오류는 항상 오답."""
    return state == STATE_OK if gold_has_value else state == STATE_NONE


def keyword_hits(groups, symptom_text):
    """키워드 그룹(대체 표현 목록)별 적중 여부 리스트. 공백 제거 + 소문자로 비교한다."""
    text = re.sub(r"\s+", "", symptom_text or "").lower()
    return [any(re.sub(r"\s+", "", k).lower() in text for k in g) for g in groups]


# ---------------------------------------------------------------------------
# 문항 하나 처리
# ---------------------------------------------------------------------------

def upstream_category(category):
    """extract() 에 넘기는 분류값. 빈값은 서비스와 같게 빈 문자열(extract 가 '(빈값)'으로 표시)."""
    return "" if category == "빈값" else category


def build_result(row, parsed, meas):
    """문항, 파싱 결과(오류면 None), 호출 측정값으로 문항별 결과 dict 를 만든다."""
    gold = {"asset_id": row["asset_id"].upper() if row["asset_id"] != NONE else NONE,
            "os": row["os"].strip(), "symptom_present": row["symptom_present"],
            "symptom_keywords": row["symptom_keywords"]}
    if parsed is None:
        pred = {"asset_id_raw": ERROR, "asset_id": ERROR, "os_raw": ERROR, "os": ERROR,
                "symptom_raw": ERROR, "symptom_present": None}
        to_check = ""
    else:
        pred = {"asset_id_raw": parsed["asset_id_raw"], "asset_id": normalize_asset_id(parsed["asset_id_raw"]),
                "os_raw": parsed["os_raw"], "os": parsed["os_raw"], "symptom_raw": parsed["symptom_raw"],
                "symptom_present": parsed["symptom_raw"] != NONE}
        to_check = parsed["to_check"]
    states = {
        "asset_id": field_state(gold["asset_id"], pred["asset_id"], lambda g, p: g == p),
        "os": field_state(gold["os"], pred["os"], os_match),
        "symptom_presence": symptom_state(ERROR if parsed is None else pred["symptom_raw"]),
    }
    correct = {
        "asset_id": field_correct(gold["asset_id"] != NONE, states["asset_id"]),
        "os": field_correct(gold["os"] != NONE, states["os"]),
        "symptom_presence": states["symptom_presence"] != STATE_ERR
        and (states["symptom_presence"] == SYM_YES) == gold["symptom_present"],
    }
    correct["item"] = all(correct.values())

    hits = None  # 증상 키워드: 정답에 증상이 있는 문항만 채점한다 (오류 문항은 0개 적중)
    if gold["symptom_present"] and gold["symptom_keywords"]:
        text = "" if parsed is None or pred["symptom_raw"] == NONE else pred["symptom_raw"]
        hits = keyword_hits(gold["symptom_keywords"], text)
    return {
        "id": row["id"], "question": row["question"], "upstream": row["upstream"],
        "difficulty": row.get("difficulty"), "gold": gold, "pred": pred, "states": states,
        "correct": correct,
        "kw_hit_groups": hits,
        "kw_recall": None if hits is None else sum(hits) / len(hits),
        "to_check": to_check,
        "raw_excerpt": meas.get("raw_excerpt"),
        **{k: meas[k] for k in ("latency_sec", "input_tokens", "output_tokens",
                                "cache_read_tokens", "cache_write_tokens")},
        "error": meas["error"],
    }


def predict_one(extract_fn, row):
    """문항 하나를 추출하고 결과 dict 를 돌려준다. 예외는 밖으로 던지지 않는다.

    extract_fn(question, category, basis) 는 API 응답 객체(stop_reason, content, usage)를 돌려주는 함수다.
    거절, 예외, 파싱 불가는 모두 오류로 기록한다.
    """
    up = row["upstream"]
    meas = eval_common.call_measured(
        lambda: extract_fn(row["question"], upstream_category(up["category"]), up["basis"]))
    parsed = None
    if meas["error"] is None:
        text = eval_common.response_text(meas["response"])
        try:
            parsed = parse_extraction_text(text)
        except Exception as e:
            meas["error"] = f"파싱 불가: {eval_common.sanitize_error(e)}"
            meas["raw_excerpt"] = text[:RAW_EXCERPT_CHARS]  # 원인을 볼 수 있게 응답 앞부분을 남긴다
    return build_result(row, parsed, meas)


def run_predictions(rows, extract_fn, workers=8):
    """모든 문항을 병렬로 추출해 (id 순 결과 리스트, wall_sec) 를 돌려준다."""
    results, wall_sec = eval_common.run_parallel(rows, lambda r: predict_one(extract_fn, r), workers)
    return sorted(results, key=lambda r: r["id"]), wall_sec


# ---------------------------------------------------------------------------
# 지표 계산 (순수 함수)
# ---------------------------------------------------------------------------

def prf(tp, fp, fn):
    """precision, recall, f1. 분모가 0이면 0 으로 처리한다."""
    precision = div(tp, tp + fp)
    recall = div(tp, tp + fn)
    return precision, recall, div(2 * precision * recall, precision + recall)


def field_metrics(gold_has, states, correct):
    """한 필드의 accuracy/precision/recall/f1.

    gold_has[i]: 정답이 값인가. states[i]: asset_id/os 는 정답 값/다른 값/없음/오류.
      TP = 정답이 값이고 예측이 일치(정답 값)
      FP = 예측이 값(정답 값 또는 다른 값)인데 TP 가 아님
      FN = 정답이 값인데 TP 가 아님 (다른 값, 없음, 오류 모두)
    """
    tp = sum(g and s == STATE_OK for g, s in zip(gold_has, states))
    fp = sum(s in (STATE_OK, STATE_OTHER) for s in states) - tp
    fn = sum(gold_has) - tp
    p, r, f1 = prf(tp, fp, fn)
    return {"accuracy": div(sum(correct), len(states)), "precision": p, "recall": r, "f1": f1,
            "tp": tp, "fp": fp, "fn": fn}


def compute_metrics(results):
    """문항별 결과 리스트(build_result)로 모든 지표를 계산한다."""
    n = len(results)
    fields = {}
    for f in ("asset_id", "os"):
        fields[f] = field_metrics([r["gold"][f] != NONE for r in results],
                                  [r["states"][f] for r in results], [r["correct"][f] for r in results])
    # 증상 있음/없음: 양성 = 있음. 오류 예측은 양성이 아니므로 정답이 있음이면 FN, 정확도에서는 오답.
    sym_states = [r["states"]["symptom_presence"] for r in results]
    gold_sym = [r["gold"]["symptom_present"] for r in results]
    tp = sum(g and s == SYM_YES for g, s in zip(gold_sym, sym_states))
    fp = sum((not g) and s == SYM_YES for g, s in zip(gold_sym, sym_states))
    fn = sum(g and s != SYM_YES for g, s in zip(gold_sym, sym_states))
    p, r_, f1 = prf(tp, fp, fn)
    fields["symptom_presence"] = {
        "accuracy": div(sum(r["correct"]["symptom_presence"] for r in results), n),
        "precision": p, "recall": r_, "f1": f1, "tp": tp, "fp": fp, "fn": fn}

    kw = [r["kw_recall"] for r in results if r["kw_recall"] is not None]
    # 환각: 정답이 "없음"인 (asset_id, os) 필드 기회 중 예측이 값인 비율
    opportunities = [(r["states"][f]) for r in results for f in ("asset_id", "os") if r["gold"][f] == NONE]
    hallucinated = sum(s in (STATE_OK, STATE_OTHER) for s in opportunities)

    acc_by_difficulty = {}
    for d in DIFFICULTIES:
        idx = [r for r in results if r["difficulty"] == d]
        acc_by_difficulty[d] = div(sum(r["correct"]["item"] for r in idx), len(idx)) if idx else None
    return {
        "n": n,
        "n_errors": sum(r["error"] is not None for r in results),
        "fields": fields,
        "symptom_kw_recall": sum(kw) / len(kw) if kw else None,
        "macro_f1": sum(fields[f]["f1"] for f in FIELDS) / len(FIELDS),
        "item_exact_acc": div(sum(r["correct"]["item"] for r in results), n),
        "hallucination_rate": hallucinated / len(opportunities) if opportunities else None,
        "acc_by_difficulty": acc_by_difficulty,
    }


CONFUSION_HEADER = ["field", "정답", STATE_OK, STATE_OTHER, SYM_YES, "없음", STATE_ERR, "합계"]


def confusion_rows(results):
    """필드별 혼동 행렬을 long 형식 행 리스트로 만든다(헤더 포함).

    asset_id/os: 행=정답 상태(값 있음/없음), 열=예측 상태(정답 값/다른 값/없음/오류), '있음' 열은 빈 칸.
    증상: 행=정답(있음/없음), 열=예측(있음/없음/오류), '정답 값'/'다른 값' 열은 빈 칸.
    """
    rows = [CONFUSION_HEADER]
    for f in ("asset_id", "os"):
        for gold_label, has in (("값 있음", True), ("없음", False)):
            sel = [r["states"][f] for r in results if (r["gold"][f] != NONE) == has]
            counts = [sum(s == c for s in sel) for c in (STATE_OK, STATE_OTHER, STATE_NONE, STATE_ERR)]
            rows.append([f, gold_label, counts[0], counts[1], "", counts[2], counts[3], len(sel)])
    for gold_label, has in (("있음", True), ("없음", False)):
        sel = [r["states"]["symptom_presence"] for r in results if r["gold"]["symptom_present"] == has]
        counts = [sum(s == c for s in sel) for c in (SYM_YES, SYM_NO, STATE_ERR)]
        rows.append(["증상", gold_label, "", "", counts[0], counts[1], counts[2], len(sel)])
    return rows


# ---------------------------------------------------------------------------
# 파일 저장
# ---------------------------------------------------------------------------

def prediction_record(r):
    """predictions JSONL 한 줄: 입력, 정답, 예측(원문과 정규화), 필드별 correct, 키워드 적중, 확인 필요 사항, 측정값."""
    return {
        "id": r["id"], "question": r["question"], "upstream": r["upstream"], "difficulty": r["difficulty"],
        "gold": r["gold"], "pred": r["pred"], "states": r["states"], "correct": r["correct"],
        "kw_hit_groups": r["kw_hit_groups"], "kw_recall": r["kw_recall"],
        "to_check": r["to_check"], "raw_excerpt": r["raw_excerpt"],
        "latency_sec": round(r["latency_sec"], 4), "input_tokens": r["input_tokens"],
        "output_tokens": r["output_tokens"], "cache_read_tokens": r["cache_read_tokens"],
        "cache_write_tokens": r["cache_write_tokens"], "cost_usd": r["cost_usd"], "error": r["error"],
    }


def build_run_row(*, run_id, now, name, change, model, prompt_sha, data_file, data_sha,
                  metrics, results, wall_sec, confusion_file, predictions_file):
    """ext_runs.csv 한 줄(dict)을 만든다."""
    row = {
        "run_id": run_id, "date": f"{now:%Y-%m-%d}", "datetime": now.isoformat(timespec="seconds"),
        "task": TASK, "name": name, "change": change, "model": model, "prompt_sha": prompt_sha,
        "data_file": data_file, "data_sha": data_sha, "n": metrics["n"], "n_errors": metrics["n_errors"],
        "symptom_kw_recall": num(metrics["symptom_kw_recall"]),
        "macro_f1": num(metrics["macro_f1"]),
        "item_exact_acc": num(metrics["item_exact_acc"]),
        "hallucination_rate": num(metrics["hallucination_rate"]),
        **eval_common.speed_cost_columns(results, wall_sec, model),
        "confusion_file": confusion_file, "predictions_file": predictions_file,
    }
    for f, m in metrics["fields"].items():
        row[f"acc_{f}"] = num(m["accuracy"])
        for k in ("precision", "recall", "f1"):
            row[f"{k}_{f}"] = num(m[k])
    for d in DIFFICULTIES:
        row[f"acc_{d}"] = num(metrics["acc_by_difficulty"][d])
    return {c: row[c] for c in COLUMNS}


# ---------------------------------------------------------------------------
# 콘솔 출력
# ---------------------------------------------------------------------------

def print_summary(*, run_id, change, name, model, prompt_sha, metrics, results, wall_sec, paths):
    eval_common.print_run_header(run_id=run_id, name=name, change=change, model=model,
                                 prompt_sha=prompt_sha, n=metrics["n"], n_errors=metrics["n_errors"])
    print(f"macro_f1           {metrics['macro_f1']:.4f}")
    print(f"item_exact_acc     {metrics['item_exact_acc']:.4f}")
    print(f"symptom_kw_recall  {fmt(metrics['symptom_kw_recall'])}")
    print(f"hallucination_rate {fmt(metrics['hallucination_rate'])}")
    print("난이도별 item_exact_acc: "
          + ", ".join(f"{d} {fmt(v)}" for d, v in metrics["acc_by_difficulty"].items()))

    print("\n[필드별 지표]")
    table = [["필드", "accuracy", "precision", "recall", "f1"]]
    for f in FIELDS:
        m = metrics["fields"][f]
        table.append([f, fmt(m["accuracy"]), fmt(m["precision"]), fmt(m["recall"]), fmt(m["f1"])])
    print(format_table(table))

    print("\n[혼동 행렬] (행=정답, 열=예측)")
    print(format_table(confusion_rows(results)))

    wrong = [r for r in results if not r["correct"]["item"]]
    print(f"\n[틀린 문항] {len(wrong)}개" + (" (앞 20개만 표시)" if len(wrong) > 20 else ""))
    for r in wrong[:20]:
        bad = [f for f in FIELDS if not r["correct"][f]]
        extra = f"  [{r['error']}]" if r["error"] else ""
        print(f"  {r['id']}: 틀린 필드 {', '.join(bad)}{extra}")

    eval_common.print_speed_cost(results, wall_sec, model)
    eval_common.print_saved(paths)


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------

def build_parser():
    p = eval_common.common_parser("IT 문의 정보 추출 태스크 평가", DEFAULT_DATA)
    p.add_argument("--version", default="v2", help="평가할 추출기 버전: llm_extract_<version>.py (기본 v2)")
    return p


def main(argv=None, extract_fn=None, model=None, now=None):
    """평가를 실행한다. extract_fn(question, category, basis)->응답 을 주입하면 실제 API를 부르지 않는다."""
    parser = build_parser()
    args = parser.parse_args(argv)
    results_dir = Path(args.results_dir)
    runs_csv = results_dir / RUNS_CSV

    if args.history:
        try:
            eval_common.print_history(runs_csv, COLUMNS, None,
                                      ["date", "change", "n", "macro_f1", "item_exact_acc", "prompt_sha"])
        except CsvSchemaError as e:
            sys.exit(f"오류: {e}")
        return 0

    eval_common.check_run_args(parser, args)
    rows, data_path = eval_common.load_eval_rows(args, validate_rows)

    module = eval_common.load_task_module("llm_extract", args.version)
    prompt_text = module.SYSTEM_PROMPT
    model = model or eval_common.detect_model_of(module.extract)
    try:
        pricing_label(model)  # 단가 없는 모델이면 호출 비용이 들기 전에 중단한다
        eval_common.check_runs_csv(runs_csv, COLUMNS)
    except (UnknownModelError, CsvSchemaError) as e:
        sys.exit(f"오류: {e}")

    if extract_fn is None:
        client = eval_common.make_client()
        extract_fn = lambda q, c, b: module.extract(client, q, c, b)  # noqa: E731

    now = now or datetime.now()
    prompt_sha = sha12(prompt_text.encode("utf-8"))
    data_sha = sha12(data_path.read_bytes())
    run_id = eval_common.make_run_id(
        now, prompt_sha, eval_common.taken_run_ids(results_dir, RUNS_CSV, COLUMNS))

    print(f"평가 시작: {len(rows)}문항, workers={args.workers}, 모델={model}", file=sys.stderr)
    results, wall_sec = run_predictions(rows, extract_fn, args.workers)
    eval_common.attach_costs(results, model)
    metrics = compute_metrics(results)

    confusion_rel = f"confusion/{run_id}.csv"
    predictions_rel = f"predictions/{run_id}.jsonl"
    eval_common.write_matrix_csv(results_dir / confusion_rel, confusion_rows(results))
    eval_common.write_jsonl(results_dir / predictions_rel, [prediction_record(r) for r in results])
    row = build_run_row(
        run_id=run_id, now=now, name=args.name, change=args.change, model=model,
        prompt_sha=prompt_sha, data_file=eval_common.relative_to_root(data_path), data_sha=data_sha,
        metrics=metrics, results=results, wall_sec=wall_sec,
        confusion_file=confusion_rel, predictions_file=predictions_rel,
    )
    eval_common.append_run_row(runs_csv, row, COLUMNS)  # 마지막에 기록해서 반쪽짜리 행이 남지 않게 한다

    print_summary(
        run_id=run_id, change=args.change, name=args.name, model=model, prompt_sha=prompt_sha,
        metrics=metrics, results=results, wall_sec=wall_sec,
        paths=[results_dir / confusion_rel, results_dir / predictions_rel, runs_csv],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
