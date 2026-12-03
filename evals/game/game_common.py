"""게임 신고 평가(분류/추출/조회/채점)가 함께 쓰는 연결 코드.

CSV 추가/헤더 검사, run_id, 표 출력, 병렬 실행, 속도/비용은 evals/eval_common.py 를 그대로 쓰고,
게임 태스크에만 필요한 것을 여기에 둔다.

- TaskResult(gamesvc/tasks.py) 측정: call_task
- 데이터 기본 검증(id, report, difficulty, tags): validate_game_rows
- 공통 CLI(--version, --repeat 추가, 결과 폴더 evals/game/results): build_parser
- 실행 흐름: run_main (데이터 검증 -> 태스크/버전 확인 -> 단가 확인 -> CSV 헤더 확인 -> 실행 -> 저장)
- 반복 실행 요약(평균 ± 표준편차), 스피어만 순위 상관(동점은 평균 순위)

gamesvc.tasks 는 태스크 함수를 주입하지 않았을 때만 run_main 안에서 import 한다(테스트는 가짜 함수 주입).
"""

import json
import math
import os
import re
import statistics
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

GAME_DIR = Path(__file__).resolve().parent
EVALS_DIR = GAME_DIR.parent
PROJECT_ROOT = EVALS_DIR.parent
# 경로를 뒤에 붙인다: evals/ 에도 eval_cls.py 같은 같은 이름 스크립트가 있어서,
# 앞에 넣으면 evals/game 의 스크립트가 가려진다. (eval_common 은 이미 경로가 있으면 다시 넣지 않는다.)
for _p in (PROJECT_ROOT, EVALS_DIR):
    if str(_p) not in sys.path:
        sys.path.append(str(_p))

import eval_common  # noqa: E402
from eval_common import (  # noqa: E402,F401
    DIFFICULTIES, SPEED_COST_COLUMNS, CsvSchemaError, div, fmt, format_table, num, sha12,
)
from pricing import UnknownModelError, pricing_label  # noqa: E402

from gamesvc import facts, rubric  # noqa: E402,F401  (순수 함수만 있는 모듈, API 호출 없음)

DEFAULT_RESULTS_DIR = GAME_DIR / "results"
DATA_DIR = GAME_DIR / "data"
ERROR = "오류"  # 거절/예외/파싱 실패/허용 범위 밖 출력일 때의 예측값
CONFIDENCES = ["high", "medium", "low"]
RAW_EXCERPT_CHARS = 2000  # 오류 문항의 predictions 에 남기는 응답 앞부분 길이
FALLBACK_MODEL = "claude-haiku-5-5"  # 태스크 함수만 주입하고 모델을 주지 않았을 때 (DESIGN.md §9 MODEL)
TASKS = ["cls", "ext", "inv", "score"]

# 모든 runs CSV 의 앞부분 (순서 고정)
BASE_COLUMNS = [
    "run_id", "date", "datetime", "task", "name", "change", "version", "model", "prompt_sha",
    "data_file", "data_sha", "n", "n_errors",
]

# 태스크별 대표 지표: 반복 실행 요약, --history, export_summary.py 가 함께 쓴다.
HEADLINE = {
    "cls": ["accuracy", "macro_f1"],
    "ext": ["item_exact_acc", "game_id_acc", "target_set_exact_acc", "content_kw_recall",
            "target_hallucination_rate"],
    "inv": ["item_exact_acc", "game_id_acc", "target_set_exact_acc", "avg_tool_calls"],
    "score": ["item_exact_acc", "corroboration_acc", "specificity_acc", "severity_acc",
              "priority_level_acc", "priority_spearman", "evidence_level_acc"],
}
# 반복 실행 요약에 함께 보여 줄 속도/비용 컬럼
SPEED_SUMMARY = ["avg_latency_sec", "latency_p50_sec", "latency_p95_sec", "wall_sec",
                 "cost_usd", "cost_per_item_usd"]


def runs_columns(metric_columns, extra_file_columns=()):
    """runs CSV 컬럼: 공통 + 태스크 지표 + 속도/비용 + 파일 경로(혼동 행렬, [추가 표], 지표 상세, 예측)."""
    return (BASE_COLUMNS + list(metric_columns) + SPEED_COST_COLUMNS
            + ["confusion_file"] + list(extra_file_columns) + ["metrics_file", "predictions_file"])


def label_key(label):
    """CSV 컬럼 이름용: 공백을 없앤다 (예: '고의 트롤' -> '고의트롤', '일부 확인' -> '일부확인')."""
    return label.replace(" ", "")


# ---------------------------------------------------------------------------
# 작은 도우미
# ---------------------------------------------------------------------------

def mask_secret(text, limit=300):
    """오류 문자열을 한 줄로 만들고 API 키를 가린 뒤 길이를 제한한다."""
    msg = str(text).replace("\n", " ")
    key = os.environ.get("CLAUDE_API_KEY")
    if key:
        msg = msg.replace(key, "***")
    msg = re.sub(r"sk-ant-[A-Za-z0-9_\-]+", "***", msg)
    return msg[:limit]


def jsonable(x):
    """JSON 으로 저장할 수 있는 값으로 바꾼다(모르는 객체는 문자열)."""
    return json.loads(json.dumps(x, ensure_ascii=False, default=str))


def is_int_in(x, lo, hi):
    """bool 이 아닌 정수이고 lo <= x <= hi 인가."""
    return isinstance(x, int) and not isinstance(x, bool) and lo <= x <= hi


def nonblank(s):
    return isinstance(s, str) and bool(s.strip())


def mean_or_none(values):
    values = list(values)
    return sum(values) / len(values) if values else None


def rate(flags):
    """True 비율. 빈 리스트면 None (CSV 빈 칸)."""
    flags = list(flags)
    return sum(bool(f) for f in flags) / len(flags) if flags else None


def prf(tp, fp, fn):
    """precision, recall, f1. 분모가 0이면 0."""
    p, r = div(tp, tp + fp), div(tp, tp + fn)
    return p, r, div(2 * p * r, p + r)


def class_prf(golds, preds, labels):
    """라벨별 precision/recall/f1/support. 분모가 0이면 0. preds 에는 오류가 섞일 수 있다."""
    out = {}
    for label in labels:
        tp = sum(g == label and p == label for g, p in zip(golds, preds))
        predicted = sum(p == label for p in preds)
        support = sum(g == label for g in golds)
        precision, recall = div(tp, predicted), div(tp, support)
        out[label] = {"precision": precision, "recall": recall,
                      "f1": div(2 * precision * recall, precision + recall), "support": support}
    return out


def acc_by_difficulty(results, flag):
    """난이도별 flag(result) 비율. 해당 난이도 문항이 없으면 None."""
    return {d: rate(flag(r) for r in results if r["difficulty"] == d) for d in DIFFICULTIES}


def average_ranks(values):
    """1부터 시작하는 순위. 동점은 평균 순위 (예: [10, 20, 20, 30] -> [1, 2.5, 2.5, 4])."""
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks


def spearman(xs, ys):
    """스피어만 순위 상관 = 평균 순위(동점 처리)끼리의 피어슨 상관. 3개 미만이거나 한쪽 순위가 모두 같으면 None."""
    if len(xs) != len(ys):
        raise ValueError("xs와 ys의 길이가 다릅니다")
    if len(xs) < 3:
        return None
    rx, ry = average_ranks(xs), average_ranks(ys)
    mx, my = sum(rx) / len(rx), sum(ry) / len(ry)
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx)
    vy = sum((b - my) ** 2 for b in ry)
    if vx == 0 or vy == 0:
        return None
    return cov / math.sqrt(vx * vy)


def mean_sd(values):
    """(평균, 표본 표준편차). 값이 없으면 (None, None), 1개면 표준편차 None."""
    values = [v for v in values if v is not None]
    if not values:
        return None, None
    return statistics.fmean(values), (statistics.stdev(values) if len(values) > 1 else None)


def to_number(s):
    """CSV 문자열 -> int/float. 빈 칸이나 숫자가 아니면 None."""
    if s is None:
        return None
    if isinstance(s, (int, float)) and not isinstance(s, bool):
        return s
    s = str(s).strip()
    if not s:
        return None
    try:
        return int(s)
    except ValueError:
        pass
    try:
        return float(s)
    except ValueError:
        return None


# ---------------------------------------------------------------------------
# 태스크 호출 측정 (TaskResult)
# ---------------------------------------------------------------------------

def _usage(usage, short, long):
    if not isinstance(usage, dict):
        return 0
    return int(usage.get(short) or usage.get(long) or 0)


def call_task(call):
    """call() 로 태스크 함수를 부르고 TaskResult 를 측정값 dict 로 바꾼다. 예외는 밖으로 던지지 않는다.

    반환: output(정상일 때만 dict), error, latency_sec(TaskResult.latency, 예외면 실제 걸린 시간),
    토큰 4종(TaskResult.usage 의 input/output/cache_read/cache_write), stop_reason, raw_text, meta.
    TaskResult.error 가 있거나 output 이 None(또는 dict 가 아님)이면 오류다.
    """
    m = {"output": None, "error": None, "latency_sec": 0.0, "input_tokens": 0, "output_tokens": 0,
         "cache_read_tokens": 0, "cache_write_tokens": 0, "stop_reason": "", "raw_text": "", "meta": {}}
    start = time.perf_counter()
    try:
        res = call()
    except Exception as e:  # 한 문항의 실패가 전체를 멈추면 안 된다
        m["latency_sec"] = time.perf_counter() - start
        m["error"] = eval_common.sanitize_error(e)
        return m
    usage = getattr(res, "usage", None) or {}
    m["input_tokens"] = _usage(usage, "input", "input_tokens")
    m["output_tokens"] = _usage(usage, "output", "output_tokens")
    m["cache_read_tokens"] = _usage(usage, "cache_read", "cache_read_tokens")
    m["cache_write_tokens"] = _usage(usage, "cache_write", "cache_write_tokens")
    latency = getattr(res, "latency", None)
    m["latency_sec"] = float(latency) if isinstance(latency, (int, float)) else time.perf_counter() - start
    m["stop_reason"] = str(getattr(res, "stop_reason", "") or "")
    m["raw_text"] = str(getattr(res, "raw_text", "") or "")
    meta = getattr(res, "meta", None)
    m["meta"] = meta if isinstance(meta, dict) else {}
    error, output = getattr(res, "error", None), getattr(res, "output", None)
    if error:
        m["error"] = mask_secret(error)
    elif output is None:
        m["error"] = f"출력 없음 (stop_reason={m['stop_reason'] or '-'})"
    elif not isinstance(output, dict):
        m["error"] = f"출력이 객체가 아님 ({type(output).__name__})"
    else:
        m["output"] = output
    return m


def item_common(meas, error):
    """문항 결과 공통 필드: 지연, 토큰, 최종 error, 오류일 때 응답 앞부분(raw_excerpt)."""
    return {
        "latency_sec": meas["latency_sec"],
        "input_tokens": meas["input_tokens"], "output_tokens": meas["output_tokens"],
        "cache_read_tokens": meas["cache_read_tokens"], "cache_write_tokens": meas["cache_write_tokens"],
        "stop_reason": meas["stop_reason"],
        "error": error,
        "raw_excerpt": meas["raw_text"][:RAW_EXCERPT_CHARS] if error else None,
    }


def record_common(r):
    """predictions 한 줄의 공통 꼬리: 지연/토큰/비용/오류."""
    return {
        "latency_sec": round(r["latency_sec"], 4), "input_tokens": r["input_tokens"],
        "output_tokens": r["output_tokens"], "cache_read_tokens": r["cache_read_tokens"],
        "cache_write_tokens": r["cache_write_tokens"], "cost_usd": r["cost_usd"],
        "stop_reason": r["stop_reason"], "error": r["error"], "raw_excerpt": r["raw_excerpt"],
    }


# ---------------------------------------------------------------------------
# 데이터 검증
# ---------------------------------------------------------------------------

def validate_game_rows(rows, check_extra):
    """id(중복 없음), report, difficulty, tags 공통 검증 후 check_extra(row)->메시지 리스트 를 문항마다 적용한다."""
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
        if not nonblank(row.get("report")):
            errors.append(f"{where}: report가 비어 있습니다")
        if row.get("difficulty") not in DIFFICULTIES:
            errors.append(f"{where}: difficulty가 easy|medium|hard가 아닙니다 ({row.get('difficulty')!r})")
        if "tags" in row and not isinstance(row["tags"], list):
            errors.append(f"{where}: tags가 리스트가 아닙니다")
        errors += [f"{where}: {m}" for m in check_extra(row)]
    return errors


def check_resolution(res, where="resolution"):
    """조회 결과(resolution) 구조 검사. 메시지 리스트."""
    if not isinstance(res, dict):
        return [f"{where}가 객체가 아닙니다"]
    errs = []
    gid = res.get("game_id")
    if gid is not None and not nonblank(gid):
        errs.append(f"{where}.game_id가 문자열 또는 null이 아닙니다 ({gid!r})")
    if res.get("game_id_source") not in rubric.GAME_SOURCES:
        errs.append(f"{where}.game_id_source가 {'|'.join(rubric.GAME_SOURCES)}가 아닙니다 "
                    f"({res.get('game_id_source')!r})")
    targets = res.get("targets")
    if not isinstance(targets, list):
        errs.append(f"{where}.targets가 리스트가 아닙니다")
    else:
        for t in targets:
            if not (isinstance(t, dict) and nonblank(t.get("nickname"))
                    and t.get("source") in rubric.TARGET_SOURCES):
                errs.append(f"{where}.targets 항목이 {{nickname, source(신고문|조회)}}가 아닙니다 ({t!r})")
    if "unresolved" in res and not isinstance(res["unresolved"], list):
        errs.append(f"{where}.unresolved가 리스트가 아닙니다")
    return errs


def check_match_refs(db, game_id, nicknames, where):
    """game_id 가 DB 매치에 있고 nicknames 가 그 매치 참가자인지 (공백/대소문자 무시). 메시지 리스트."""
    if game_id is None:
        return []
    match = (db.get("matches") or {}).get(game_id)
    if match is None:
        return [f"{where}.game_id {game_id!r}가 DB 매치에 없습니다"]
    participants = {facts.norm_nick(p.get("nickname")) for p in match.get("participants") or []}
    return [f"{where}의 대상 {n!r}이(가) {game_id} 참가자가 아닙니다"
            for n in nicknames if facts.norm_nick(n) not in participants]


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def build_parser(description, default_data):
    """eval_common 의 공통 옵션 + --version, --repeat. 결과 폴더 기본값은 evals/game/results."""
    p = eval_common.common_parser(description, default_data)
    p.set_defaults(results_dir=str(DEFAULT_RESULTS_DIR))
    p.add_argument("--version", help="평가할 프롬프트 버전 (기본: gamesvc.tasks.DEFAULT[태스크])")
    p.add_argument("--repeat", type=int, default=1,
                   help="전체 평가를 N번 차례로 반복 (기본 1). 반복마다 CSV 한 줄(name 에 -r1..-rN), 끝에 평균 ± 표준편차")
    return p


# ---------------------------------------------------------------------------
# 태스크별 정의와 실행 흐름
# ---------------------------------------------------------------------------

@dataclass
class TaskSpec:
    """평가 스크립트 하나가 run_main 에 넘기는 태스크별 정의."""
    task: str                       # cls | ext | inv | score (CSV task 컬럼, tasks.VERSIONS 키)
    title: str                      # CLI 설명
    fn_name: str                    # gamesvc.tasks 의 함수 이름
    default_data: Path
    metric_columns: list
    validate: Callable              # (rows, db) -> 오류 메시지 리스트
    call: Callable                  # (task_fn, row, version) -> TaskResult
    build: Callable                 # (row, meas, db) -> 문항 결과 dict
    compute: Callable               # (results) -> 지표 dict (n, n_errors 포함)
    metric_values: Callable         # (metrics) -> {CSV 지표 컬럼: 값}
    confusion: Callable             # (results) -> 혼동 행렬 행 리스트(헤더 포함)
    record: Callable                # (result) -> predictions 한 줄
    print_summary: Callable         # (metrics, results) -> None
    needs_db: bool = False
    extra_tables: dict = field(default_factory=dict)  # {CSV 컬럼: (하위 폴더, (results) -> 행 리스트)}

    @property
    def runs_csv(self):
        return f"{self.task}_runs.csv"

    @property
    def columns(self):
        return runs_columns(self.metric_columns, list(self.extra_tables))

    @property
    def subdirs(self):
        return ("confusion", "predictions", "metrics") + tuple(sub for sub, _ in self.extra_tables.values())

    @property
    def history_columns(self):
        return ["date", "name", "change", "version", "n", "n_errors"] + HEADLINE[self.task][:3] + ["prompt_sha"]


def load_tasks_module():
    """gamesvc.tasks 를 import 한다(실제 API 를 부르는 모듈). 없으면 SystemExit."""
    try:
        from gamesvc import tasks
    except ImportError as e:
        sys.exit(f"오류: gamesvc/tasks.py 를 불러올 수 없습니다 ({eval_common.sanitize_error(e)})")
    return tasks


def load_db_or_exit(db):
    if db is not None:
        return db
    try:
        return facts.load_db()
    except (OSError, ValueError) as e:
        sys.exit(f"오류: 게임 DB 를 읽을 수 없습니다 ({facts.DB_PATH}): {eval_common.sanitize_error(e)}")


def resolve_task(spec, args, task_fn, fingerprint_fn, model, versions):
    """(task_fn, fingerprint_fn, model, version) 을 정한다. 태스크 함수를 주입하지 않았을 때만 tasks 를 import 한다."""
    default_version = None
    if task_fn is None:
        tasks = load_tasks_module()
        task_fn = getattr(tasks, spec.fn_name)
        fingerprint_fn = fingerprint_fn or tasks.fingerprint
        model = model or tasks.MODEL
        versions = versions if versions is not None else tasks.VERSIONS
        default_version = tasks.DEFAULT[spec.task]
    else:
        model = model or FALLBACK_MODEL
        fingerprint_fn = fingerprint_fn or (lambda task, version: "unknown")
        if versions is not None and versions.get(spec.task):
            default_version = versions[spec.task][0]  # 주입한 버전 목록의 첫 번째
    version = args.version or default_version
    if not version:
        sys.exit("오류: --version 을 정할 수 없습니다 (--version 으로 지정해 주세요)")
    if versions is not None:
        known = versions.get(spec.task) or []
        if version not in known:
            sys.exit(f"오류: 알 수 없는 버전입니다: {version!r} (가능: {', '.join(known) or '없음'})")
    return task_fn, fingerprint_fn, model, version


def run_once(spec, *, rows, task_fn, version, db, model, workers):
    """문항 전체를 한 번 평가한다. 반환: (id 순 문항 결과, wall_sec, 지표)."""
    def work(row):
        meas = call_task(lambda: spec.call(task_fn, row, version))
        return spec.build(row, meas, db)

    # 첫 문항을 먼저 혼자 돌려 system prefix 캐시를 만든 뒤 나머지를 병렬로 돌린다.
    # 동시에 시작하면 모든 호출이 캐시 쓰기를 해서, 캐시가 데워진 실제 서비스보다 비용이 부풀려진다.
    first, rest = list(rows[:1]), list(rows[1:])
    head, wall_a = eval_common.run_parallel(first, work, 1)
    tail, wall_b = eval_common.run_parallel(rest, work, workers) if rest else ([], 0.0)
    results, wall_sec = head + tail, wall_a + wall_b
    results.sort(key=lambda r: r["id"])
    eval_common.attach_costs(results, model)
    return results, wall_sec, spec.compute(results)


def build_run_row(spec, *, run_id, now, name, change, version, model, prompt_sha, data_file, data_sha,
                  metrics, results, wall_sec, files):
    """runs CSV 한 줄(dict). files: {파일 컬럼: 상대 경로}."""
    row = {
        "run_id": run_id, "date": f"{now:%Y-%m-%d}", "datetime": now.isoformat(timespec="seconds"),
        "task": spec.task, "name": name, "change": change, "version": version, "model": model,
        "prompt_sha": prompt_sha, "data_file": data_file, "data_sha": data_sha,
        "n": metrics["n"], "n_errors": metrics["n_errors"],
        **{k: num(v) for k, v in spec.metric_values(metrics).items()},
        **eval_common.speed_cost_columns(results, wall_sec, model),
        **files,
    }
    return {c: row[c] for c in spec.columns}


def print_repeat_summary(task, run_rows):
    """반복 실행 결과의 대표 지표와 속도/비용을 평균 ± 표본 표준편차로 출력한다."""
    n = len(run_rows)
    print()
    print("=" * 60)
    print(f"[반복 {n}회 요약] 평균 ± 표준편차(표본)")
    print("=" * 60)
    header = ["지표", "평균 ± 표준편차"] + [f"r{i}" for i in range(1, n + 1)]
    table = [header]
    for col in HEADLINE[task] + SPEED_SUMMARY:
        values = [to_number(r.get(col)) for r in run_rows]
        mean, sd = mean_sd(values)  # 빈 칸(None)은 건너뛴다
        digits = 6 if col.startswith("cost") else 4
        table.append([col, f"{fmt(mean, digits)} ± {fmt(sd, digits)}"] + [fmt(v, digits) for v in values])
    print(format_table(table))
    print("run_id: " + ", ".join(r["run_id"] for r in run_rows))


def print_header(spec, *, run_id, name, change, version, model, prompt_sha, metrics):
    eval_common.print_run_header(run_id=run_id, name=name, change=change, model=model, prompt_sha=prompt_sha,
                                 n=metrics["n"], n_errors=metrics["n_errors"],
                                 extra=f"태스크: {spec.task}   버전: {version}")


def print_errors_and_wrong(results, wrong, describe):
    """틀린 문항 목록(앞 20개). describe(result) -> 한 줄 설명."""
    print(f"\n[틀린 문항] {len(wrong)}개" + (" (앞 20개만 표시)" if len(wrong) > 20 else ""))
    for r in wrong[:20]:
        extra = f"  [{r['error']}]" if r["error"] else ""
        print(f"  {r['id']}: {describe(r)}{extra}")


def run_main(spec, argv=None, *, task_fn=None, fingerprint_fn=None, model=None, db=None, now=None, versions=None):
    """평가 스크립트의 main. 종료 코드를 돌려주고, 실행 전 검증 실패는 SystemExit.

    순서: --history 처리 -> 인자 검사 -> (DB 로드) 데이터 검증 -> 태스크/버전 확인 -> 단가표 확인
    -> 기존 CSV 헤더 확인 -> 반복 횟수만큼 실행/저장. 실행 전 단계에서 실패하면 태스크 호출도 파일 변경도 없다.
    """
    parser = build_parser(spec.title, spec.default_data)
    args = parser.parse_args(argv)
    results_dir = Path(args.results_dir)
    runs_csv = results_dir / spec.runs_csv
    columns = spec.columns

    if args.history:
        try:
            eval_common.print_history(runs_csv, columns, None, spec.history_columns)
        except CsvSchemaError as e:
            sys.exit(f"오류: {e}")
        return 0

    eval_common.check_run_args(parser, args)
    if args.repeat < 1:
        parser.error("--repeat 는 1 이상이어야 합니다")

    if spec.needs_db:
        db = load_db_or_exit(db)
    rows, data_path = eval_common.load_eval_rows(args, lambda rs: spec.validate(rs, db))

    task_fn, fingerprint_fn, model, version = resolve_task(spec, args, task_fn, fingerprint_fn, model, versions)
    try:
        pricing_label(model)  # 단가 없는 모델이면 호출 비용이 들기 전에 중단한다
        eval_common.check_runs_csv(runs_csv, columns)
    except (UnknownModelError, CsvSchemaError) as e:
        sys.exit(f"오류: {e}")
    prompt_sha = str(fingerprint_fn(spec.task, version))
    data_sha = sha12(data_path.read_bytes())
    data_file = eval_common.relative_to_root(data_path)

    run_rows = []
    for rep in range(1, args.repeat + 1):
        name = args.name
        if args.repeat > 1:
            name = f"{args.name}-r{rep}" if args.name else f"r{rep}"
        started = now or datetime.now()
        run_id = eval_common.make_run_id(started, prompt_sha, eval_common.taken_run_ids(
            results_dir, spec.runs_csv, columns, subdirs=spec.subdirs))
        rep_note = f" (반복 {rep}/{args.repeat})" if args.repeat > 1 else ""
        print(f"평가 시작{rep_note}: {len(rows)}문항, workers={args.workers}, 모델={model}, 버전={version}",
              file=sys.stderr)
        results, wall_sec, metrics = run_once(spec, rows=rows, task_fn=task_fn, version=version, db=db,
                                              model=model, workers=args.workers)

        files = {"confusion_file": f"confusion/{run_id}.csv"}
        eval_common.write_matrix_csv(results_dir / files["confusion_file"], spec.confusion(results))
        for col, (sub, make_rows) in spec.extra_tables.items():
            files[col] = f"{sub}/{run_id}.csv"
            eval_common.write_matrix_csv(results_dir / files[col], make_rows(results))
        files["metrics_file"] = f"metrics/{run_id}.json"
        path = results_dir / files["metrics_file"]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(jsonable(metrics), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        files["predictions_file"] = f"predictions/{run_id}.jsonl"
        eval_common.write_jsonl(results_dir / files["predictions_file"], [spec.record(r) for r in results])

        row = build_run_row(spec, run_id=run_id, now=started, name=name, change=args.change, version=version,
                            model=model, prompt_sha=prompt_sha, data_file=data_file, data_sha=data_sha,
                            metrics=metrics, results=results, wall_sec=wall_sec, files=files)
        eval_common.append_run_row(runs_csv, row, columns)  # 마지막에 기록해서 반쪽짜리 행이 남지 않게 한다
        run_rows.append(row)

        print_header(spec, run_id=run_id, name=name, change=args.change, version=version, model=model,
                     prompt_sha=prompt_sha, metrics=metrics)
        spec.print_summary(metrics, results)
        eval_common.print_speed_cost(results, wall_sec, model)
        eval_common.print_saved([results_dir / p for p in files.values()] + [runs_csv])

    if args.repeat > 1:
        print_repeat_summary(spec.task, run_rows)
    return 0
