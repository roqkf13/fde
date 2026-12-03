"""IT 문의 분류 태스크 평가 스크립트.

llm_cls_v2.classify 로 평가 데이터(evals/cls_eval.jsonl)를 분류하고,
정확도, 라벨별 P/R/F1, 혼동 행렬을 계산해 results 폴더에 저장한다.
실행할 때마다 cls_runs.csv 에 한 줄이 추가되어 프롬프트 변경 이력을 비교할 수 있다.

사용 예:
    .venv/bin/python evals/eval_cls.py --change "프롬프트에 빈값 규칙 강화"
    .venv/bin/python evals/eval_cls.py --history
"""

import csv
import inspect
import json
import os
import re
import shutil
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

# 어느 작업 디렉터리에서 실행해도 되도록 경로는 __file__ 기준으로 잡는다.
EVALS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = EVALS_DIR.parent
for _p in (PROJECT_ROOT, EVALS_DIR):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))

import llm_cls_v2  # noqa: E402
from llm_extract_v2 import parse_classification  # noqa: E402

import eval_common  # noqa: E402
# 공통 로직은 eval_common 으로 옮겼지만, 기존 이름으로 계속 import 할 수 있게 다시 노출한다.
from eval_common import (  # noqa: E402,F401
    CsvSchemaError, DIFFICULTIES, SPEED_COST_COLUMNS, _pad, _width, format_table, load_jsonl,
    make_run_id, relative_to_root, sanitize_error, select_rows, sha12,
)
from eval_common import div as _div, num as _num, usage_of as _usage  # noqa: E402,F401
from pricing import UnknownModelError, pricing_label  # noqa: E402

LABELS = ["장애", "권한", "사용법", "기타", "빈값"]  # 라벨 순서는 항상 고정
ERROR = "오류"  # 거절/API 예외일 때의 예측값 (정답 라벨은 아님)
PRED_COLUMNS = LABELS + [ERROR]
TASK = "classification"

DEFAULT_DATA = EVALS_DIR / "cls_eval.jsonl"
DEFAULT_RESULTS_DIR = EVALS_DIR / "results"
RUNS_CSV = "cls_runs.csv"

# 속도/비용 컬럼 추가 전의 구 컬럼 목록. 이 헤더를 가진 파일은 실행 시작 때 자동 마이그레이션한다.
OLD_COLUMNS = [
    "run_id", "date", "datetime", "task", "name", "change", "model", "prompt_sha",
    "data_file", "data_sha", "n", "n_errors", "accuracy", "macro_f1", "weighted_f1",
    "f1_장애", "f1_권한", "f1_사용법", "f1_기타", "f1_빈값",
    "acc_easy", "acc_medium", "acc_hard",
    "avg_latency_sec", "input_tokens", "output_tokens",
    "cache_read_tokens", "cache_write_tokens",
    "confusion_file", "predictions_file",
]
COLUMNS = [
    "run_id", "date", "datetime", "task", "name", "change", "model", "prompt_sha",
    "data_file", "data_sha", "n", "n_errors", "accuracy", "macro_f1", "weighted_f1",
    "f1_장애", "f1_권한", "f1_사용법", "f1_기타", "f1_빈값",
    "acc_easy", "acc_medium", "acc_hard",
] + SPEED_COST_COLUMNS + ["confusion_file", "predictions_file"]
BACKUP_CSV = "cls_runs.before-cost-columns.csv"


# ---------------------------------------------------------------------------
# 데이터 읽기와 검증
# ---------------------------------------------------------------------------

def validate_rows(rows):
    """평가 데이터를 검증해 오류 메시지 리스트를 돌려준다(없으면 빈 리스트)."""
    errors = []
    seen = set()
    for i, row in enumerate(rows, start=1):
        if not isinstance(row, dict):
            errors.append(f"{i}번째 문항: JSON 객체가 아닙니다")
            continue
        rid = row.get("id")
        where = f"{rid}" if isinstance(rid, str) and rid else f"{i}번째 문항"
        if not isinstance(rid, str) or not rid:
            errors.append(f"{where}: id가 없거나 문자열이 아닙니다")
        elif rid in seen:
            errors.append(f"{where}: id가 중복됩니다")
        else:
            seen.add(rid)
        q = row.get("question")
        if not isinstance(q, str) or not q.strip():
            errors.append(f"{where}: question이 비어 있습니다")
        if row.get("answer") not in LABELS:
            errors.append(f"{where}: answer가 허용 라벨이 아닙니다 ({row.get('answer')!r})")
        plausible = row.get("plausible", [])
        if not isinstance(plausible, list):
            errors.append(f"{where}: plausible이 리스트가 아닙니다")
        else:
            for p in plausible:
                if p not in LABELS:
                    errors.append(f"{where}: plausible에 허용 라벨이 아닌 값이 있습니다 ({p!r})")
        if row.get("difficulty") not in DIFFICULTIES:
            errors.append(f"{where}: difficulty가 easy|medium|hard가 아닙니다 ({row.get('difficulty')!r})")
    return errors



# ---------------------------------------------------------------------------
# 분류 호출
# ---------------------------------------------------------------------------

def predict_one(classify_fn, row, parse_fn=None):
    """문항 하나를 분류하고 예측과 측정값을 dict로 돌려준다. 예외는 밖으로 던지지 않는다.

    classify_fn(inquiry) 는 API 응답 객체(stop_reason, content, usage)를 돌려주는 함수다.
    """
    result = {
        "pred": ERROR, "basis": "", "error": None,
        "latency_sec": 0.0, "input_tokens": 0, "output_tokens": 0,
        "cache_read_tokens": 0, "cache_write_tokens": 0,
    }
    start = time.perf_counter()
    try:
        response = classify_fn(row["question"])
        result["latency_sec"] = time.perf_counter() - start
        result["input_tokens"] = _usage(response, "input_tokens")
        result["output_tokens"] = _usage(response, "output_tokens")
        result["cache_read_tokens"] = _usage(response, "cache_read_input_tokens")
        result["cache_write_tokens"] = _usage(response, "cache_creation_input_tokens")
        if response.stop_reason == "refusal":
            result["error"] = "모델이 요청을 거절함 (stop_reason=refusal)"
        else:
            category, basis = (parse_fn or parse_classification)(response)
            result["pred"] = category or "빈값"  # 빈 문자열 -> "빈값"
            result["basis"] = basis
    except Exception as e:  # 한 문항의 실패가 전체를 멈추면 안 된다
        result["latency_sec"] = time.perf_counter() - start
        result["error"] = sanitize_error(e)
    return result


def run_predictions(rows, classify_fn, workers=8, parse_fn=None):
    """모든 문항을 병렬로 분류해 문항별 결과 리스트(id 순서)를 돌려준다."""
    done = 0

    def work(row):
        nonlocal done
        res = predict_one(classify_fn, row, parse_fn)
        done += 1
        if done % 10 == 0 or done == len(rows):
            print(f"  진행: {done}/{len(rows)}", file=sys.stderr)
        return res

    with ThreadPoolExecutor(max_workers=workers) as pool:
        preds = list(pool.map(work, rows))

    results = []
    for row, p in zip(rows, preds):
        results.append({
            "id": row["id"],
            "question": row["question"],
            "answer": row["answer"],
            "pred": p["pred"],
            "correct": p["pred"] == row["answer"],
            "plausible": row.get("plausible", []),
            "confidence": row.get("confidence"),
            "difficulty": row.get("difficulty"),
            "basis": p["basis"],
            "latency_sec": round(p["latency_sec"], 4),
            "input_tokens": p["input_tokens"],
            "output_tokens": p["output_tokens"],
            "cache_read_tokens": p["cache_read_tokens"],
            "cache_write_tokens": p["cache_write_tokens"],
            "error": p["error"],
        })
    results.sort(key=lambda r: r["id"])
    return results


# ---------------------------------------------------------------------------
# 지표 계산 (순수 함수)
# ---------------------------------------------------------------------------

def compute_metrics(golds, preds, difficulties=None):
    """정답/예측 리스트로 지표를 계산한다.

    golds: 정답 라벨 리스트, preds: 예측 리스트(라벨 또는 "오류").
    difficulties: 문항별 난이도 리스트(선택). 없으면 난이도별 accuracy는 모두 None.
    오류 예측은 어떤 라벨도 맞히지 못한 오답으로 세며 전체 분모에 포함된다.
    """
    if len(golds) != len(preds):
        raise ValueError("golds와 preds의 길이가 다릅니다")
    n = len(golds)
    correct = sum(g == p for g, p in zip(golds, preds))

    per_label = {}
    for label in LABELS:
        tp = sum(g == label and p == label for g, p in zip(golds, preds))
        predicted = sum(p == label for p in preds)
        support = sum(g == label for g in golds)
        precision = _div(tp, predicted)
        recall = _div(tp, support)
        f1 = _div(2 * precision * recall, precision + recall)
        per_label[label] = {"precision": precision, "recall": recall, "f1": f1, "support": support}

    # macro: 정답이 없는 라벨도 포함한 5개 평균, weighted: support 가중 평균
    macro_f1 = sum(m["f1"] for m in per_label.values()) / len(LABELS)
    weighted_f1 = _div(sum(m["f1"] * m["support"] for m in per_label.values()), n)

    acc_by_difficulty = {}
    for d in DIFFICULTIES:
        idx = [i for i, x in enumerate(difficulties or []) if x == d]
        acc_by_difficulty[d] = _div(sum(golds[i] == preds[i] for i in idx), len(idx)) if idx else None

    return {
        "n": n,
        "n_errors": sum(p == ERROR for p in preds),
        "accuracy": _div(correct, n),
        "macro_f1": macro_f1,
        "weighted_f1": weighted_f1,
        "per_label": per_label,
        "acc_by_difficulty": acc_by_difficulty,
    }


def confusion_matrix(golds, preds):
    """혼동 행렬(개수)을 만든다. 행=정답(LABELS), 열=예측(LABELS + "오류").

    반환: {정답: {예측: 개수}} 형태의 dict (행과 열 모두 정해진 순서를 따라 순회할 것).
    """
    matrix = {g: {p: 0 for p in PRED_COLUMNS} for g in LABELS}
    for g, p in zip(golds, preds):
        if g not in matrix or p not in PRED_COLUMNS:
            raise ValueError(f"알 수 없는 라벨: 정답={g!r}, 예측={p!r}")
        matrix[g][p] += 1
    return matrix


def matrix_rows(matrix):
    """혼동 행렬을 [헤더, 행...] 리스트로 바꾼다. 마지막에 행 합계 열을 붙인다."""
    header = ["정답\\예측"] + PRED_COLUMNS + ["합계"]
    body = []
    for g in LABELS:
        counts = [matrix[g][p] for p in PRED_COLUMNS]
        body.append([g] + counts + [sum(counts)])
    return [header] + body


# ---------------------------------------------------------------------------
# 파일 저장
# ---------------------------------------------------------------------------

def check_runs_csv(csv_path):
    """기존 CSV가 있으면 헤더가 COLUMNS와 같은지 확인한다. 다르면 CsvSchemaError."""
    eval_common.check_runs_csv(csv_path, COLUMNS)


def append_run_row(csv_path, row):
    """실행 결과 한 줄을 CSV에 추가한다. 파일이 없으면 BOM(utf-8-sig)과 헤더를 쓰며 새로 만든다."""
    eval_common.append_run_row(csv_path, row, COLUMNS)


def read_runs(csv_path):
    """cls_runs.csv 의 모든 행을 dict 리스트로 읽는다(구 형식 헤더도 읽기만 허용). 파일이 없으면 빈 리스트."""
    return eval_common.read_runs(csv_path, COLUMNS, OLD_COLUMNS)


def taken_run_ids(results_dir):
    """이미 쓰인 run_id 모음 (CSV의 run_id 열 + 이미 생성된 출력 파일 이름)."""
    return eval_common.taken_run_ids(results_dir, RUNS_CSV, COLUMNS, OLD_COLUMNS)


def write_confusion_csv(path, matrix):
    """혼동 행렬을 CSV로 저장한다(엑셀에서 한글이 보이도록 utf-8-sig)."""
    eval_common.write_matrix_csv(path, matrix_rows(matrix))


PREDICTION_FIELDS = [
    "id", "question", "answer", "pred", "correct", "plausible", "confidence",
    "difficulty", "basis", "latency_sec", "input_tokens", "output_tokens", "error",
]


def write_predictions(path, results):
    """문항별 예측을 id 순서의 JSONL로 저장한다."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in sorted(results, key=lambda r: r["id"]):
            f.write(json.dumps({k: r[k] for k in PREDICTION_FIELDS}, ensure_ascii=False) + "\n")


def build_run_row(*, run_id, now, name, change, model, prompt_sha, data_file, data_sha,
                  metrics, results, confusion_file, predictions_file, wall_sec=None):
    """cls_runs.csv 한 줄(dict)을 만든다. wall_sec 은 평가 전체 소요 시간(초)."""
    row = {
        "run_id": run_id,
        "date": f"{now:%Y-%m-%d}",
        "datetime": now.isoformat(timespec="seconds"),
        "task": TASK,
        "name": name,
        "change": change,
        "model": model,
        "prompt_sha": prompt_sha,
        "data_file": data_file,
        "data_sha": data_sha,
        "n": metrics["n"],
        "n_errors": metrics["n_errors"],
        "accuracy": _num(metrics["accuracy"]),
        "macro_f1": _num(metrics["macro_f1"]),
        "weighted_f1": _num(metrics["weighted_f1"]),
        **eval_common.speed_cost_columns(results, wall_sec, model),
        "confusion_file": confusion_file,
        "predictions_file": predictions_file,
    }
    for label in LABELS:
        row[f"f1_{label}"] = _num(metrics["per_label"][label]["f1"])
    for d in DIFFICULTIES:
        row[f"acc_{d}"] = _num(metrics["acc_by_difficulty"][d])
    return {c: row[c] for c in COLUMNS}


# ---------------------------------------------------------------------------
# 구 형식 cls_runs.csv 마이그레이션
# ---------------------------------------------------------------------------

def _int(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


def _migrate_row(row, results_dir):
    """구 형식 한 줄을 새 컬럼 순서로 바꾼다. 기존 값은 그대로 두고 새 컬럼만 채운다.

    - p50/p95: predictions 파일의 문항별 latency_sec 에서 계산한다(파일이 없으면 빈 칸).
    - 토큰과 비용: CSV 에 기록된 토큰 합계(predictions 의 합과 같고 캐시 토큰까지 포함)로 계산한다.
    - wall_sec: 예전에는 기록한 적이 없으므로 빈 칸. avg_latency_sec 은 기존 값을 그대로 둔다.
    - 단가표에 없는 모델이면 비용 컬럼과 pricing 을 빈 칸으로 둔다.
    """
    latencies = []
    rel = row.get("predictions_file") or ""
    if rel and (Path(results_dir) / rel).is_file():
        preds, _ = load_jsonl(Path(results_dir) / rel)
        latencies = [p["latency_sec"] for p in preds if isinstance(p.get("latency_sec"), (int, float))]
    tokens = {k: _int(row.get(k)) for k in
              ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")}
    try:
        extra = eval_common.speed_cost_from_totals(latencies, tokens, _int(row.get("n")), None, row.get("model"))
    except UnknownModelError:
        extra = {c: "" for c in SPEED_COST_COLUMNS}
        extra.update(tokens)
    extra["avg_latency_sec"] = row.get("avg_latency_sec", "")  # 기존 기록 유지
    new = {c: row.get(c, "") for c in COLUMNS}
    new.update(extra)
    return new


def migrate_runs_csv(results_dir):
    """cls_runs.csv 가 구 형식이면 새 컬럼을 붙여 다시 쓴다.

    반환: {"status": "none" | "latest" | "migrated", ...}
      none: 파일 없음, latest: 이미 새 형식(변경 없음), migrated: 마이그레이션 수행(rows, backup, backup_created).
    헤더가 구 형식도 새 형식도 아니면 CsvSchemaError (파일은 건드리지 않음).
    원본은 cls_runs.before-cost-columns.csv 로 백업한다(이미 있으면 덮어쓰지 않고 건너뜀).
    """
    results_dir = Path(results_dir)
    path = results_dir / RUNS_CSV
    if not path.exists() or path.stat().st_size == 0:
        return {"status": "none"}
    with open(path, encoding="utf-8-sig", newline="") as f:
        header = next(csv.reader(f), [])
    if header == COLUMNS:
        return {"status": "latest"}
    if header != OLD_COLUMNS:
        check_runs_csv(path)  # 구 형식도 새 형식도 아니므로 CsvSchemaError 를 낸다
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    new_rows = [_migrate_row(r, results_dir) for r in rows]

    backup = results_dir / BACKUP_CSV
    backup_created = not backup.exists()
    if backup_created:
        shutil.copy2(path, backup)
    tmp = path.with_name(path.name + ".tmp")  # 임시 파일에 다 쓴 뒤 교체해서 중간 실패 시 원본을 지킨다
    with open(tmp, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(new_rows)
    os.replace(tmp, path)
    return {"status": "migrated", "rows": len(new_rows), "backup": backup, "backup_created": backup_created,
            "with_latency": sum(1 for r in new_rows if r["latency_p50_sec"] != "")}


def print_migration(result, results_dir, file=None):
    """마이그레이션 결과를 한국어로 출력한다."""
    path = Path(results_dir) / RUNS_CSV
    if result["status"] == "none":
        print(f"마이그레이션할 파일이 없습니다: {path}", file=file)
    elif result["status"] == "latest":
        print(f"이미 최신 형식입니다: {path}", file=file)
    else:
        print(f"마이그레이션 완료: {path} ({result['rows']}행, 지연 통계 계산 {result['with_latency']}행)", file=file)
        if result["backup_created"]:
            print(f"  원본 백업: {result['backup']}", file=file)
        else:
            print(f"  백업 파일이 이미 있어 덮어쓰지 않았습니다: {result['backup']}", file=file)
        print("  wall_sec 는 예전에 기록하지 않아 빈 칸입니다.", file=file)


# ---------------------------------------------------------------------------
# 콘솔 출력
# ---------------------------------------------------------------------------

def print_summary(*, run_id, change, name, model, prompt_sha, metrics, matrix, results, paths, wall_sec=None):
    eval_common.print_run_header(run_id=run_id, name=name, change=change, model=model, prompt_sha=prompt_sha,
                                n=metrics["n"], n_errors=metrics["n_errors"])
    print(f"accuracy    {metrics['accuracy']:.4f}")
    print(f"macro_f1    {metrics['macro_f1']:.4f}")
    print(f"weighted_f1 {metrics['weighted_f1']:.4f}")
    accs = ", ".join(
        f"{d} {'-' if v is None else f'{v:.4f}'}" for d, v in metrics["acc_by_difficulty"].items()
    )
    print(f"난이도별 accuracy: {accs}")

    print("\n[라벨별 지표]")
    table = [["라벨", "precision", "recall", "f1", "support"]]
    for label in LABELS:
        m = metrics["per_label"][label]
        table.append([label, f"{m['precision']:.4f}", f"{m['recall']:.4f}", f"{m['f1']:.4f}", m["support"]])
    print(format_table(table))

    print("\n[혼동 행렬] (행=정답, 열=예측)")
    print(format_table(matrix_rows(matrix)))

    wrong = [r for r in results if not r["correct"]]
    print(f"\n[틀린 문항] {len(wrong)}개" + (" (앞 20개만 표시)" if len(wrong) > 20 else ""))
    for r in wrong[:20]:
        extra = f"  [{r['error']}]" if r["error"] else ""
        print(f"  {r['id']}: {r['answer']} -> {r['pred']}{extra}")

    eval_common.print_speed_cost(results, wall_sec, model)
    eval_common.print_saved(paths)


def print_history(results_dir, limit=10):
    """cls_runs.csv 의 마지막 limit행을 표로 출력한다(구 형식 파일도 읽기만 한다)."""
    eval_common.print_history(
        Path(results_dir) / RUNS_CSV, COLUMNS, OLD_COLUMNS,
        ["date", "change", "n", "accuracy", "macro_f1", "prompt_sha"], limit)


# ---------------------------------------------------------------------------
# 실행
# ---------------------------------------------------------------------------

# --- 베이스라인(llm_cls.py): 자연어로 답하는 v1 분류기 -------------------------------
# llm_cls.py 는 import 하면 바로 API 를 호출하는 스크립트라, 소스에서 프롬프트와 모델만 읽는다.
_CATS = "장애|권한|사용법|기타"
_V1_RULES = [
    ("분류는", re.compile(rf"분류는\s*[\"'“‘*]*({_CATS})")),
    ("분류됩니다", re.compile(rf"[\"'“‘*]*({_CATS})[\"'”’*]*(?:\s*문제|\s*문의|\s*요청)?\s*(?:로|으로)\s*(?:분류|판단|보|해당)")),
]


def parse_natural_language(response):
    """v1 의 자연어 답변에서 분류를 뽑는다. 돌려주는 basis 는 모델 답변 원문이다.

    규칙 1: "분류는 X" / 규칙 2: "X로 분류" 류 / 규칙 3: 첫 문장에서 가장 먼저 나오는 카테고리 단어.
    셋 다 없으면 분류를 밝히지 않은 것이므로 빈 문자열(= 빈값)로 돌려준다. v1 에는 빈값 개념이 없다.
    """
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    return classify_natural_language(text), text


def classify_natural_language(text):
    return _match_v1(text)[0]


def _match_v1(text):
    """(카테고리 또는 "", 사용한 규칙 이름) 을 돌려준다."""
    head = text[:200]
    for name, rx in _V1_RULES:
        m = rx.search(head)
        if m:
            return m.group(1), name
    first = re.split(r"(?<=[.!?。])\s", text, maxsplit=1)[0]
    found = [(m.start(), m.group(0)) for m in re.finditer(_CATS, first)]
    if found:
        return min(found)[1], "첫 문장 단어"
    return "", "없음"


def load_v1():
    """llm_cls.py 에서 (SYSTEM_PROMPT, 모델)을 소스 분석으로 읽는다. 코드는 실행하지 않는다."""
    import ast

    src = (PROJECT_ROOT / "llm_cls.py").read_text(encoding="utf-8")
    prompt = next(n.value.value for n in ast.parse(src).body
                  if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "SYSTEM_PROMPT")
    model = re.search(r'model\s*=\s*"([^"]+)"', src).group(1)
    return prompt, model


def load_cls_module(version):
    """v2, v3 처럼 classify(client, inquiry)와 SYSTEM_PROMPT 를 가진 llm_cls_<version>.py 를 import 한다."""
    import importlib

    return llm_cls_v2 if version == "v2" else importlib.import_module(f"llm_cls_{version}")


def detect_model(module=None):
    """분류기의 classify 가 쓰는 모델 이름을 소스에서 읽는다(파일을 수정하지 않기 위해)."""
    m = re.search(r'model\s*=\s*"([^"]+)"', inspect.getsource((module or llm_cls_v2).classify))
    return m.group(1) if m else "unknown"


def build_parser():
    p = eval_common.common_parser("IT 문의 분류 태스크 평가", DEFAULT_DATA)
    p.add_argument("--classifier", choices=["v1", "v2", "v3"], default="v2",
                   help="v2: llm_cls_v2.py (기본), v3: llm_cls_v3.py, v1: llm_cls.py 베이스라인(자연어 답변을 규칙으로 파싱)")
    p.add_argument("--migrate", action="store_true",
                   help="평가 없이 기존 cls_runs.csv 를 새 컬럼(속도/비용) 형식으로 마이그레이션만 수행")
    return p


def main(argv=None, classify_fn=None, model=None, now=None):
    """평가를 실행한다. classify_fn(inquiry)->응답 을 주입하면 실제 API를 부르지 않는다.

    now 는 테스트에서 시각을 고정하기 위한 값이다. 종료 코드를 돌려준다(오류는 SystemExit).
    """
    parser = build_parser()
    args = parser.parse_args(argv)
    results_dir = Path(args.results_dir)

    if args.migrate:
        try:
            print_migration(migrate_runs_csv(results_dir), results_dir)
        except CsvSchemaError as e:
            sys.exit(f"오류: {e}")
        return 0

    if args.history:
        try:
            print_history(results_dir)
        except CsvSchemaError as e:
            sys.exit(f"오류: {e}")
        return 0

    eval_common.check_run_args(parser, args)
    rows, data_path = eval_common.load_eval_rows(args, validate_rows)

    # 분류기 프롬프트와 모델 (클라이언트는 아직 만들지 않는다)
    if args.classifier == "v1":
        v1_prompt, v1_model = load_v1()
        model = model or v1_model
        prompt_text = v1_prompt
    else:
        cls_module = load_cls_module(args.classifier)
        prompt_text = cls_module.SYSTEM_PROMPT
        model = model or detect_model(cls_module)
    model = model or detect_model()
    try:
        pricing_label(model)  # 단가 없는 모델이면 호출 비용이 들기 전에 중단한다
    except UnknownModelError as e:
        sys.exit(f"오류: {e}")

    # 호출 비용이 들기 전에 기존 CSV 를 확인한다. 구 형식이면 여기서 자동 마이그레이션한다.
    runs_csv = results_dir / RUNS_CSV
    try:
        migration = migrate_runs_csv(results_dir)
        if migration["status"] == "migrated":
            print_migration(migration, results_dir, file=sys.stderr)
        check_runs_csv(runs_csv)
    except CsvSchemaError as e:
        sys.exit(f"오류: {e}")

    # 분류 함수 준비 (주입이 없으면 실제 Anthropic 클라이언트 사용)
    if classify_fn is None:
        client = eval_common.make_client()
        if args.classifier == "v1":
            classify_fn = lambda inquiry: client.messages.create(  # noqa: E731 - llm_cls.py 와 같은 호출
                model=v1_model, max_tokens=16000, system=v1_prompt,
                messages=[{"role": "user", "content": inquiry}])
        else:
            classify_fn = lambda inquiry: cls_module.classify(client, inquiry)  # noqa: E731
    parse_fn = parse_natural_language if args.classifier == "v1" else None

    now = now or datetime.now()
    prompt_sha = sha12(prompt_text.encode("utf-8"))
    data_sha = sha12(data_path.read_bytes())
    run_id = make_run_id(now, prompt_sha, taken_run_ids(results_dir))

    print(f"평가 시작: {len(rows)}문항, workers={args.workers}, 모델={model}", file=sys.stderr)
    start = time.perf_counter()
    results = run_predictions(rows, classify_fn, args.workers, parse_fn)
    wall_sec = time.perf_counter() - start

    golds = [r["answer"] for r in results]
    preds = [r["pred"] for r in results]
    metrics = compute_metrics(golds, preds, [r["difficulty"] for r in results])
    matrix = confusion_matrix(golds, preds)

    confusion_rel = f"confusion/{run_id}.csv"
    predictions_rel = f"predictions/{run_id}.jsonl"
    write_confusion_csv(results_dir / confusion_rel, matrix)
    write_predictions(results_dir / predictions_rel, results)
    row = build_run_row(
        run_id=run_id, now=now, name=args.name, change=args.change, model=model,
        prompt_sha=prompt_sha, data_file=relative_to_root(data_path), data_sha=data_sha,
        metrics=metrics, results=results, wall_sec=wall_sec,
        confusion_file=confusion_rel, predictions_file=predictions_rel,
    )
    append_run_row(runs_csv, row)  # 마지막에 기록해서 중간 실패 시 CSV에 반쪽짜리 행이 남지 않게 한다

    print_summary(
        run_id=run_id, change=args.change, name=args.name, model=model, prompt_sha=prompt_sha,
        metrics=metrics, matrix=matrix, results=results, wall_sec=wall_sec,
        paths=[results_dir / confusion_rel, results_dir / predictions_rel, runs_csv],
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
