"""세 평가(분류/추출/채점)가 함께 쓰는 공통 로직.

CSV 추가/헤더 검사, run_id, 파일 저장, 표 출력, API 호출 측정, 속도/비용 요약, 공통 CLI 옵션을 모았다.
태스크마다 다른 부분(지표 계산, 컬럼 목록)은 각 eval_*.py 에 둔다.
"""

import argparse
import csv
import hashlib
import inspect
import json
import os
import re
import sys
import time
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Lock

EVALS_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = EVALS_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))

from pricing import cost_usd, latency_stats, pricing_label  # noqa: E402

DIFFICULTIES = ["easy", "medium", "hard"]
DEFAULT_RESULTS_DIR = EVALS_DIR / "results"
REFUSAL_MESSAGE = "모델이 요청을 거절함 (stop_reason=refusal)"

# 모든 runs CSV 에 들어가는 속도/비용 컬럼 (순서 고정)
SPEED_COST_COLUMNS = [
    "wall_sec", "avg_latency_sec", "latency_p50_sec", "latency_p95_sec",
    "input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens",
    "cost_usd", "cost_per_item_usd", "cost_per_1k_items_usd", "pricing",
]


class CsvSchemaError(Exception):
    """기존 runs CSV 의 헤더가 기대한 컬럼과 다를 때 발생한다."""


# ---------------------------------------------------------------------------
# 작은 도우미
# ---------------------------------------------------------------------------

def div(a, b):
    """분모가 0이면 0으로 처리한다."""
    return a / b if b else 0.0


def num(x):
    """CSV용 숫자: 소수 넷째 자리 반올림, None은 빈 칸."""
    return "" if x is None else round(x, 4)


def fixed(x, digits):
    """CSV용 고정 소수 문자열(지수 표기 방지). None은 빈 칸."""
    return "" if x is None else f"{x:.{digits}f}"


def sha12(data):
    """바이트열의 sha256 앞 12자."""
    return hashlib.sha256(data).hexdigest()[:12]


def relative_to_root(path):
    """프로젝트 루트 기준 상대경로(밖에 있으면 절대경로)를 문자열로."""
    path = Path(path).resolve()
    try:
        return path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.as_posix()


def sanitize_error(exc):
    """예외를 한 줄 문자열로 만든다. API 키가 섞여 있으면 가리고 길이를 제한한다."""
    msg = f"{type(exc).__name__}: {exc}".replace("\n", " ")
    key = os.environ.get("CLAUDE_API_KEY")
    if key:
        msg = msg.replace(key, "***")
    msg = re.sub(r"sk-ant-[A-Za-z0-9_\-]+", "***", msg)
    return msg[:300]


def response_text(response):
    return "".join(b.text for b in response.content if b.type == "text")


def get_section(text, title):
    """`## 제목` 섹션의 본문(다음 `## ` 전까지). 없으면 빈 문자열."""
    m = re.search(rf"## {re.escape(title)}\s*\n(.*?)(?=\n## |\Z)", text, re.DOTALL)
    return m.group(1).strip() if m else ""


def kv(text, key):
    """`- key: 값` 줄에서 값을 꺼낸다. 없으면 빈 문자열."""
    m = re.search(rf"^- {re.escape(key)}:[ \t]*(.*)$", text, re.MULTILINE)
    return m.group(1).strip() if m else ""


def detect_model_of(func):
    """태스크 함수(extract, score 등)가 쓰는 모델 이름을 소스에서 읽는다(모듈 수정 없이)."""
    m = re.search(r'model\s*=\s*"([^"]+)"', inspect.getsource(func))
    return m.group(1) if m else "unknown"


def load_task_module(prefix, version):
    """`<prefix>_<version>` 모듈을 import 한다. 없으면 SystemExit."""
    import importlib

    name = f"{prefix}_{version}"
    try:
        return importlib.import_module(name)
    except ModuleNotFoundError as e:
        if e.name == name:
            sys.exit(f"오류: 모듈 {name}.py 를 찾을 수 없습니다 (--version {version})")
        raise


# ---------------------------------------------------------------------------
# 데이터 읽기와 검증
# ---------------------------------------------------------------------------

def load_jsonl(path):
    """JSONL 파일을 읽어 (행 리스트, 오류 메시지 리스트)를 돌려준다."""
    rows, errors = [], []
    with open(path, encoding="utf-8") as f:
        for lineno, line in enumerate(f, start=1):
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError as e:
                errors.append(f"{lineno}번째 줄: JSON 파싱 실패 ({e})")
    return rows, errors


def validate_base(rows, check_extra):
    """id, question, difficulty 공통 검증 후 check_extra(row)->메시지 리스트 를 문항마다 적용한다."""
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
        if row.get("difficulty") not in DIFFICULTIES:
            errors.append(f"{where}: difficulty가 easy|medium|hard가 아닙니다 ({row.get('difficulty')!r})")
        errors += [f"{where}: {m}" for m in check_extra(row)]
    return errors


def select_rows(rows, ids=None, limit=None):
    """--ids 를 먼저 적용하고(데이터 순서 유지) 그 결과에서 앞 limit개만 남긴다."""
    if ids:
        wanted = set(ids)
        missing = wanted - {r["id"] for r in rows}
        if missing:
            raise ValueError(f"데이터에 없는 id: {', '.join(sorted(missing))}")
        rows = [r for r in rows if r["id"] in wanted]
    if limit is not None:
        rows = rows[:limit]
    return rows


def load_eval_rows(args, validate_fn):
    """--data 를 읽고 검증/선택해 (행 리스트, 데이터 경로)를 돌려준다. 문제가 있으면 SystemExit."""
    data_path = Path(args.data)
    if not data_path.is_file():
        sys.exit(f"오류: 데이터 파일이 없습니다: {data_path}")
    rows, errors = load_jsonl(data_path)
    errors += validate_fn(rows)
    if errors:
        sys.exit("오류: 평가 데이터 검증 실패\n" + "\n".join(f"  - {e}" for e in errors))
    ids = [s.strip() for s in args.ids.split(",") if s.strip()] if args.ids else None
    try:
        rows = select_rows(rows, ids, args.limit)
    except ValueError as e:
        sys.exit(f"오류: {e}")
    if not rows:
        sys.exit("오류: 평가할 문항이 없습니다")
    return rows, data_path


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def common_parser(description, default_data):
    """세 평가가 공유하는 옵션을 가진 argparse 파서."""
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--change", help="이번 실험에서 바꾼 내용 (필수, CSV에 그대로 저장)")
    p.add_argument("--data", default=str(default_data), help="평가 데이터 JSONL 경로")
    p.add_argument("--limit", type=int, help="앞에서부터 N개만 평가")
    p.add_argument("--ids", help="평가할 id 목록(쉼표 구분). --limit보다 먼저 적용")
    p.add_argument("--workers", type=int, default=8, help="병렬 호출 수 (기본 8)")
    p.add_argument("--results-dir", default=str(DEFAULT_RESULTS_DIR), help="결과 저장 폴더")
    p.add_argument("--name", default="", help="실험 이름(선택)")
    p.add_argument("--history", action="store_true", help="평가 없이 최근 10개 실행 기록만 출력")
    return p


def check_run_args(parser, args):
    """--change, --workers, --limit 검사 (평가를 돌릴 때만)."""
    if not args.change or not args.change.strip():
        parser.error("--change 는 필수입니다 (이번 실험에서 바꾼 내용을 적어 주세요)")
    if args.workers < 1:
        parser.error("--workers 는 1 이상이어야 합니다")
    if args.limit is not None and args.limit < 1:
        parser.error("--limit 는 1 이상이어야 합니다")


def make_client():
    """.env 의 CLAUDE_API_KEY 로 Anthropic 클라이언트를 만든다. 키 값은 출력하지 않는다."""
    import anthropic
    from dotenv import load_dotenv

    load_dotenv(PROJECT_ROOT / ".env")
    api_key = os.environ.get("CLAUDE_API_KEY")
    if not api_key:
        sys.exit("오류: CLAUDE_API_KEY 가 없습니다 (.env 확인)")
    return anthropic.Anthropic(api_key=api_key)


# ---------------------------------------------------------------------------
# API 호출 측정과 병렬 실행
# ---------------------------------------------------------------------------

def usage_of(response, name):
    return getattr(getattr(response, "usage", None), name, None) or 0


def call_measured(call):
    """call() 을 호출해 응답과 지연/토큰을 측정한다. 예외는 밖으로 던지지 않는다.

    반환 dict: response(없으면 None), error(없으면 None), latency_sec, 토큰 4종.
    거절(stop_reason == "refusal")은 error 로 기록하되 response 는 남긴다.
    """
    m = {"response": None, "error": None, "latency_sec": 0.0, "input_tokens": 0,
         "output_tokens": 0, "cache_read_tokens": 0, "cache_write_tokens": 0}
    start = time.perf_counter()
    try:
        response = call()
        m["latency_sec"] = time.perf_counter() - start
        m["response"] = response
        m["input_tokens"] = usage_of(response, "input_tokens")
        m["output_tokens"] = usage_of(response, "output_tokens")
        m["cache_read_tokens"] = usage_of(response, "cache_read_input_tokens")
        m["cache_write_tokens"] = usage_of(response, "cache_creation_input_tokens")
        if response.stop_reason == "refusal":
            m["error"] = REFUSAL_MESSAGE
    except Exception as e:  # 한 문항의 실패가 전체를 멈추면 안 된다
        m["latency_sec"] = time.perf_counter() - start
        m["error"] = sanitize_error(e)
    return m


def run_parallel(rows, work_fn, workers):
    """work_fn(row) 를 병렬로 실행해 (결과 리스트(rows 순서), wall_sec) 를 돌려준다."""
    done = 0
    lock = Lock()

    def work(row):
        nonlocal done
        res = work_fn(row)
        with lock:
            done += 1
            if done % 10 == 0 or done == len(rows):
                print(f"  진행: {done}/{len(rows)}", file=sys.stderr)
        return res

    start = time.perf_counter()
    with ThreadPoolExecutor(max_workers=workers) as pool:
        outputs = list(pool.map(work, rows))
    return outputs, time.perf_counter() - start


def attach_costs(results, model):
    """문항별 결과에 cost_usd 를 붙인다(미등록 모델이면 UnknownModelError)."""
    for r in results:
        r["cost_usd"] = round(cost_usd(
            r["input_tokens"], r["output_tokens"], r["cache_read_tokens"], r["cache_write_tokens"], model), 10)


def speed_cost_from_totals(latencies, tokens, n, wall_sec, model):
    """지연 리스트와 토큰 합계(dict 4종)로 속도/비용 컬럼을 만든다. n 은 문항 수(문항당 비용의 분모)."""
    stats = latency_stats(latencies)
    total = cost_usd(tokens["input_tokens"], tokens["output_tokens"], tokens["cache_read_tokens"],
                     tokens["cache_write_tokens"], model)
    return {
        "wall_sec": fixed(wall_sec, 2),
        "avg_latency_sec": num(stats["avg"]) if stats else "",
        "latency_p50_sec": fixed(stats["p50"], 4) if stats else "",
        "latency_p95_sec": fixed(stats["p95"], 4) if stats else "",
        **tokens,
        "cost_usd": fixed(total, 6),
        "cost_per_item_usd": fixed(total / n, 6) if n else "",
        "cost_per_1k_items_usd": fixed(total / n * 1000, 4) if n else "",
        "pricing": pricing_label(model),
    }


def speed_cost_columns(results, wall_sec, model):
    """runs CSV 의 속도/비용 컬럼(SPEED_COST_COLUMNS 순서) dict 를 만든다.

    results 는 latency_sec, 토큰 4종을 가진 문항별 dict 리스트, wall_sec 은 없으면 None(빈 칸).
    """
    tokens = {k: sum(r[k] for r in results)
              for k in ("input_tokens", "output_tokens", "cache_read_tokens", "cache_write_tokens")}
    return speed_cost_from_totals([r["latency_sec"] for r in results], tokens, len(results), wall_sec, model)


# ---------------------------------------------------------------------------
# runs CSV
# ---------------------------------------------------------------------------

def _read_header(csv_path):
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        return next(csv.reader(f), [])


def _is_empty(csv_path):
    return not csv_path.exists() or csv_path.stat().st_size == 0


def check_runs_csv(csv_path, columns):
    """기존 CSV가 있으면 헤더가 columns 와 같은지 확인한다. 다르면 CsvSchemaError."""
    csv_path = Path(csv_path)
    if _is_empty(csv_path):
        return
    if _read_header(csv_path) != columns:
        raise CsvSchemaError(
            f"{csv_path}의 헤더가 기대한 컬럼과 다릅니다. 파일은 건드리지 않았습니다. "
            "기존 파일을 옮기거나 --results-dir 을 바꿔 주세요."
        )


def append_run_row(csv_path, row, columns):
    """실행 결과 한 줄을 CSV에 추가한다. 파일이 없으면 BOM(utf-8-sig)과 헤더를 쓰며 새로 만든다."""
    csv_path = Path(csv_path)
    check_runs_csv(csv_path, columns)
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    exists = not _is_empty(csv_path)
    needs_newline = False
    if exists:
        with open(csv_path, "rb") as f:
            f.seek(-1, os.SEEK_END)
            needs_newline = f.read(1) not in (b"\n", b"\r")  # 마지막 줄 끝이 잘려 있으면 보정
    with open(csv_path, "a", encoding="utf-8" if exists else "utf-8-sig", newline="") as f:
        if needs_newline:
            f.write("\n")
        writer = csv.DictWriter(f, fieldnames=columns, lineterminator="\n")
        if not exists:
            writer.writeheader()
        writer.writerow(row)


def read_runs(csv_path, columns, legacy_columns=None):
    """runs CSV 의 모든 행을 dict 리스트로 읽는다. 파일이 없으면 빈 리스트.

    legacy_columns 를 주면 그 헤더(구 형식)도 읽기만 허용한다(history 용, 파일은 바꾸지 않음).
    """
    csv_path = Path(csv_path)
    if _is_empty(csv_path):
        return []
    if legacy_columns is not None and _read_header(csv_path) == legacy_columns:
        pass
    else:
        check_runs_csv(csv_path, columns)
    with open(csv_path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def make_run_id(now, prompt_sha, taken=()):
    """run_id = YYYYMMDD-HHMMSS-<prompt_sha 앞 6자>. 이미 있으면 -2, -3 ... 을 붙인다."""
    base = f"{now:%Y%m%d-%H%M%S}-{prompt_sha[:6]}"
    run_id, k = base, 1
    while run_id in taken:
        k += 1
        run_id = f"{base}-{k}"
    return run_id


def taken_run_ids(results_dir, runs_csv, columns, legacy_columns=None,
                  subdirs=("confusion", "predictions")):
    """이미 쓰인 run_id 모음 (CSV의 run_id 열 + 이미 생성된 출력 파일 이름)."""
    results_dir = Path(results_dir)
    taken = {r["run_id"] for r in read_runs(results_dir / runs_csv, columns, legacy_columns)}
    for sub in subdirs:
        if (results_dir / sub).is_dir():
            taken |= {p.stem for p in (results_dir / sub).iterdir()}
    return taken


# ---------------------------------------------------------------------------
# 파일 저장
# ---------------------------------------------------------------------------

def write_matrix_csv(path, rows):
    """표(행 리스트)를 CSV로 저장한다(엑셀에서 한글이 보이도록 utf-8-sig)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        csv.writer(f, lineterminator="\n").writerows(rows)


def write_jsonl(path, records):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------------------
# 콘솔 출력
# ---------------------------------------------------------------------------

def _width(s):
    """한글(전각)을 2칸으로 세는 표시 너비."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in s)


def _pad(s, width, right=False):
    gap = " " * max(0, width - _width(s))
    return gap + s if right else s + gap


def format_table(rows):
    """첫 행을 헤더로 하는 표를 열 너비에 맞춰 문자열로 만든다. 첫 열은 왼쪽, 나머지는 오른쪽 정렬."""
    rows = [[str(c) for c in r] for r in rows]
    widths = [max(_width(r[i]) for r in rows) for i in range(len(rows[0]))]
    lines = []
    for ri, r in enumerate(rows):
        lines.append("  ".join(_pad(c, widths[i], right=i > 0) for i, c in enumerate(r)))
        if ri == 0:
            lines.append("  ".join("-" * w for w in widths))
    return "\n".join(lines)


def fmt(x, digits=4):
    """콘솔용 숫자. None 은 '-'."""
    return "-" if x is None else f"{x:.{digits}f}"


def print_run_header(*, run_id, name, change, model, prompt_sha, n, n_errors, extra=""):
    print()
    print("=" * 60)
    print(f"실험: {run_id}" + (f" ({name})" if name else ""))
    print(f"변경 내용: {change}")
    print(f"모델: {model}   프롬프트 sha: {prompt_sha}")
    print(f"문항 수: {n}   오류: {n_errors}" + (f"   {extra}" if extra else ""))
    print("=" * 60)


def print_speed_cost(results, wall_sec, model):
    """지연(평균/p50/p95), 처리 시간, 토큰, 비용을 출력한다."""
    c = speed_cost_columns(results, wall_sec, model)
    print("\n[속도와 비용]")
    print(f"처리 시간(wall) {c['wall_sec'] or '-'}초")
    print(f"지연(초)  평균 {c['avg_latency_sec'] if c['avg_latency_sec'] != '' else '-'}"
          f" / p50 {c['latency_p50_sec'] or '-'} / p95 {c['latency_p95_sec'] or '-'}")
    print(f"토큰  입력 {c['input_tokens']:,}  출력 {c['output_tokens']:,}"
          f"  캐시읽기 {c['cache_read_tokens']:,}  캐시쓰기 {c['cache_write_tokens']:,}")
    print(f"비용  ${c['cost_usd']} (문항당 ${c['cost_per_item_usd']}, 1000문항당 ${c['cost_per_1k_items_usd']})"
          f"  단가 {c['pricing']} (캐시 단가는 가정값)")


def print_saved(paths):
    print("\n[저장된 파일]")
    for p in paths:
        print(f"  {p}")


def print_history(path, columns, legacy_columns, show, limit=10):
    """runs CSV 의 마지막 limit행 중 show 컬럼만 표로 출력한다(change 는 길면 잘라 표시)."""
    path = Path(path)
    runs = read_runs(path, columns, legacy_columns)
    if not runs:
        print(f"실행 기록이 없습니다: {path}")
        return
    table = [list(show)]
    for r in runs[-limit:]:
        cells = []
        for col in show:
            v = r.get(col, "")
            if col == "change":
                v = " ".join(v.split())
                if _width(v) > 40:  # 너무 긴 설명은 잘라서 표시
                    while _width(v) > 38:
                        v = v[:-1]
                    v += "…"
            cells.append(v)
        table.append(cells)
    print(f"최근 {len(table) - 1}개 실행 ({path})")
    print(format_table(table))
