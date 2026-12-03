"""평가셋 보기 (운영자 화면 /evals, 과제 평가자용, 읽기 전용).

evals/game/data/*.jsonl 의 문항과, 그 데이터로 서비스 기본 버전을 돌린 실행 기록
(evals/game/results/<task>_runs.csv, predictions/<run_id>.jsonl)을 묶어 돌려준다.
"서비스 기본 버전으로 돌린 실행"은 다음이 모두 같은 실행만 센다.
  version == tasks.DEFAULT[task], prompt_sha == tasks.fingerprint(task, version),
  data_file 이름 == 파일 이름, data_sha == 지금 파일 내용의 sha256 앞 12자
그래서 프롬프트나 데이터가 바뀌면 옛 기록은 자동으로 빠진다. 파일은 읽기만 한다.
"""
import csv
import hashlib
import json
from pathlib import Path

from . import tasks

EVAL_ROOT = Path(__file__).resolve().parent.parent / "evals" / "game"
DATA_DIR = EVAL_ROOT / "data"
RESULTS_DIR = EVAL_ROOT / "results"

TASK_ORDER = ("cls", "ext", "inv", "score")
TASK_NAMES = {"cls": "분류", "ext": "추출", "inv": "조회", "score": "채점"}
# 실행 한 번의 대표 지표 (runs CSV 컬럼)
METRIC = {"cls": ("accuracy", "정확도"), "ext": ("item_exact_acc", "완전 일치"),
          "inv": ("item_exact_acc", "완전 일치"), "score": ("item_exact_acc", "세 항목 동시 일치")}
KINDS = {
    "": ("개발셋", "프롬프트를 고치면서 반복해 돌린 기본 문항입니다."),
    "hard": ("보강셋", "경계 규칙(§3)이 걸리는 어려운 문항만 따로 모은 셋입니다."),
    "regress": ("회귀 확인셋", "서비스를 돌리다 발견한 오분류(대상·게임 정보가 빠진 신고)를 다시 틀리지 않는지 확인하는 셋입니다."),
    "holdout": ("홀드아웃", "개발셋과 겹치지 않게 따로 만든 문항입니다(바이그램 유사도 0.6 미만 검사). 개발셋으로 고친 프롬프트가 새 문항에도 통하는지 확인합니다."),
}
# gamesvc/README.md "서비스에 쓰는 버전과 평가 결과" 표의 대표 평가셋
REPRESENTATIVE = {"cls_hard.jsonl", "ext_holdout.jsonl", "inv.jsonl", "score_holdout.jsonl"}
# 문항별 예측에서 화면에 보내지 않는 필드 (문항 자체에 있거나 화면에 쓰지 않음)
DROP_PRED = {"id", "input", "gold", "difficulty", "tags", "confidence", "latency_sec", "input_tokens",
             "output_tokens", "cache_read_tokens", "cache_write_tokens", "cost_usd"}


def _sha12(data):
    return hashlib.sha256(data).hexdigest()[:12]


def _parse(name):
    """'cls_hard.jsonl' -> ('cls', 'hard'). 알 수 없는 이름이면 None."""
    if not name.endswith(".jsonl"):
        return None
    task, _, suffix = name[: -len(".jsonl")].partition("_")
    if task not in TASK_NAMES or suffix not in KINDS:
        return None
    return task, suffix


def _files(data_dir):
    out = [p for p in sorted(Path(data_dir).glob("*.jsonl")) if _parse(p.name)]
    return sorted(out, key=lambda p: (TASK_ORDER.index(_parse(p.name)[0]), p.name))


def _float(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def _group(task, item):
    """필터용 대표 정답 값 (분류: 유형, 조회: 게임 특정 방법, 채점: 기록 대조). 추출은 없음."""
    gold = item.get("gold") or {}
    if task == "cls":
        return item.get("label")
    if task == "inv":
        return gold.get("game_id_source")
    if task == "score":
        return gold.get("corroboration")
    return None


def _item_correct(task, row):
    c = row.get("correct")
    return bool(c) if task == "cls" else bool((c or {}).get("item"))


def _matching_runs(task, name, data_sha, results_dir):
    path = Path(results_dir) / f"{task}_runs.csv"
    if not path.exists():
        return None, []
    version = tasks.DEFAULT[task]
    prompt_sha = tasks.fingerprint(task, version)
    with path.open(encoding="utf-8-sig", newline="") as f:
        rows = [r for r in csv.DictReader(f)
                if Path(r.get("data_file", "")).name == name and r.get("data_sha") == data_sha
                and r.get("version") == version and r.get("prompt_sha") == prompt_sha]
    return {"version": version, "prompt_sha": prompt_sha}, sorted(rows, key=lambda r: r["run_id"])


def _load(path):
    raw = path.read_bytes()
    items = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    return raw, items


def _summary(path, results_dir):
    task, suffix = _parse(path.name)
    raw, items = _load(path)
    data_sha = _sha12(raw)
    kind, note = KINDS[suffix]
    diff = {d: sum(1 for it in items if it.get("difficulty") == d) for d in ("easy", "medium", "hard")}
    groups = {}
    for it in items:
        g = _group(task, it)
        if g is not None:
            groups[g] = groups.get(g, 0) + 1
    cfg, runs = _matching_runs(task, path.name, data_sha, results_dir)
    metric_key, metric_name = METRIC[task]
    result = None
    if runs:
        vals = [_float(r.get(metric_key)) for r in runs]
        got = [v for v in vals if v is not None]
        result = {**cfg, "metric_name": metric_name, "n_runs": len(runs),
                  "mean": sum(got) / len(got) if got else None,
                  "runs": [{"run_id": r["run_id"], "name": r.get("name"), "datetime": r.get("datetime"),
                            "metric": v, "n_errors": int(r.get("n_errors") or 0)} for r, v in zip(runs, vals)]}
    meta = {"file": path.name, "task": task, "task_name": TASK_NAMES[task], "kind": kind, "kind_note": note,
            "representative": path.name in REPRESENTATIVE, "n": len(items), "data_sha": data_sha,
            "difficulty": diff, "groups": groups, "result": result}
    return meta, items, runs


def list_sets(data_dir=DATA_DIR, results_dir=RESULTS_DIR):
    return [_summary(p, results_dir)[0] for p in _files(data_dir)]


def _slim(row):
    out = {k: v for k, v in row.items() if k not in DROP_PRED}
    if "tool_calls" in out:   # 도구 출력(게임 기록 원본)은 크고 '참조 게임 기록'으로 따로 본다
        out["tool_calls"] = [{k: c.get(k) for k in ("name", "input", "is_error")} for c in out["tool_calls"] or []]
    return out


def get_set(name, data_dir=DATA_DIR, results_dir=RESULTS_DIR):
    """평가셋 하나의 문항과 문항별 실행 결과. 목록에 없는 이름이면 None."""
    path = next((p for p in _files(data_dir) if p.name == name), None)
    if path is None:
        return None
    meta, items, runs = _summary(path, results_dir)
    task = meta["task"]
    preds = []   # 실행 순서대로 {id: row}
    for r in runs:
        rel = r.get("predictions_file") or ""
        p = Path(results_dir) / rel
        rows = {}
        if rel and p.is_file():
            for line in p.read_text(encoding="utf-8").splitlines():
                if line.strip():
                    row = json.loads(line)
                    rows[row["id"]] = row
        preds.append((r["run_id"], rows))
    out = []
    for it in items:
        hist = [(rid, rows[it["id"]]) for rid, rows in preds if it["id"] in rows]
        res = None
        if hist:
            runs_ok = [{"run_id": rid, "correct": _item_correct(task, row)} for rid, row in hist]
            wrong = [r["run_id"] for r in runs_ok if not r["correct"]]
            # 처음 보여줄 실행: 틀린 실행이 있으면 그중 가장 최근, 없으면 가장 최근 실행
            res = {"n_runs": len(hist), "n_correct": len(hist) - len(wrong), "runs": runs_ok,
                   "default_run": wrong[-1] if wrong else hist[-1][0],
                   "rows": {rid: _slim(row) for rid, row in hist}}
        out.append({**it, "group": _group(task, it), "result": res})
    return {**meta, "items": out}
