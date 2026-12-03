"""API 키 없이 Claude Code 의 Haiku 하위 에이전트가 모델 역할을 하게 하는 연결 스크립트.

2026-11-26 API 키가 401 로 막혀 사용자 요청으로 만들었다. 흐름:
1. export: 평가 문항을 user 메시지로 바꿔 batch_XX.json 에 나눠 쓴다.
   - 정답 필드는 넣지 않는다.
   - 문항 순서를 고정 시드로 섞는다. 평가셋 파일은 등급 순이라 그대로 자르면 배치마다 정답이 한 등급으로 몰린다.
   - id 는 의미 없는 번호(q001...)로 바꾼다. 번호와 실제 id 의 짝, task·version·data 는 export.json 에 남긴다.
   - prompt.md 에는 system 프롬프트와 출력 스키마를 쓴다.
2. (세션이) 배치마다 Haiku 하위 에이전트를 띄워 prompt.md 대로 답하게 하고 batch_XX.out.json 에 {번호: 출력} 을 쓰게 한다.
3. score: export.json 을 읽어, 그 답을 TaskResult 로 되돌려 주는 replay 함수를 eval_judge / eval_ext 의 main 에 주입해
   같은 지표·CSV 로 기록한다. 버전·데이터는 export.json 을 따르고, 인자로 다른 값을 주면 기록 전에 멈춘다.

API 실행과 다른 점(기록을 읽을 때 반드시 같이 말한다):
- 토큰·지연·비용을 잴 수 없다(0 으로 기록). model 열은 claude-haiku-5-5 로 적는다(Claude Code 의 haiku 하위 에이전트).
- 하위 에이전트에는 Claude Code 자체 지시가 함께 들어가고, 25문항을 한 번에 처리하며, Structured Outputs 강제가 없다.
- 그래서 결과는 evals/hatejudge/results_subagent/ 에 따로 쌓고, name 은 sub- 로 시작, change 앞에 [서브에이전트·섞은 배치] 를 붙인다.
  (2026-11-26 15:05~16:19 의 [서브에이전트] 기록은 섞기 전, 배치마다 정답 등급이 몰린 상태였다 — README 참고.)

    .venv/bin/python evals/hatejudge/subagent_run.py export --task judge --version v1 --out <새 폴더>
    .venv/bin/python evals/hatejudge/subagent_run.py score --out <그 폴더> --name baseline --change "기준선"
"""

import argparse
import json
import random
import sys
from pathlib import Path

_HJ_DIR = Path(__file__).resolve().parent
if str(_HJ_DIR) not in sys.path:
    sys.path.insert(0, str(_HJ_DIR))

import hj_common as hc  # noqa: E402

RESULTS_DIR = _HJ_DIR / "results_subagent"
DEFAULT_DATA = {"judge": hc.DATA_DIR / "judge.jsonl", "ext": hc.DATA_DIR / "ext.jsonl"}
RUNNER = "claude-code-subagent"
SEED = 20261126
CHANGE_PREFIX = "[서브에이전트·섞은 배치]"


def _tasks():
    from hatejudge import tasks
    return tasks


def _rows(data_path):
    with open(data_path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def _message(tasks, task, row):
    return tasks.judge_message(row["text"]) if task == "judge" else tasks.extract_message(row["text"], row["label"])


def export(task, version, data_path, out_dir, batch_size=25, seed=SEED):
    """prompt.md, export.json, batch_XX.json([{id: q번호, message}]) 을 쓰고 배치 파일 경로 목록을 돌려준다."""
    tasks = _tasks()
    version, cfg = tasks.config(task, version)
    out_dir = Path(out_dir)
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"이미 쓰인 폴더입니다 (새 폴더를 주세요): {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)
    schema = json.dumps(tasks.SCHEMAS[task], ensure_ascii=False, indent=2)
    (out_dir / "prompt.md").write_text(
        f"{cfg['system']}\n\n# 출력 형식 (JSON Schema)\n```json\n{schema}\n```\n", encoding="utf-8")
    rows = _rows(data_path)
    random.Random(seed).shuffle(rows)
    ids = {f"q{k:03d}": r["id"] for k, r in enumerate(rows, start=1)}
    items = [{"id": q, "message": _message(tasks, task, r)} for q, r in zip(ids, rows)]
    paths = []
    for k in range(0, len(items), batch_size):
        path = out_dir / f"batch_{k // batch_size + 1:02d}.json"
        path.write_text(json.dumps(items[k:k + batch_size], ensure_ascii=False, indent=1), encoding="utf-8")
        paths.append(path)
    (out_dir / "export.json").write_text(json.dumps(
        {"task": task, "version": version, "data": str(Path(data_path).resolve()), "batches": len(paths),
         "seed": seed, "prompt_sha": tasks.fingerprint(task, version), "ids": ids},
        ensure_ascii=False, indent=1), encoding="utf-8")
    return paths


def _meta(out_dir):
    return json.loads((Path(out_dir) / "export.json").read_text(encoding="utf-8"))


def _load_outputs(out_dir, ids):
    """batch_*.out.json 의 {q번호: 출력} 을 {실제 id: 출력} 으로. 깨진 파일의 문항은 '출력 없음' 오류가 된다."""
    outputs = {}
    for path in sorted(Path(out_dir).glob("batch_*.out.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict):
            outputs.update({ids[q]: v for q, v in data.items() if q in ids})
    return outputs


def replay_fn(out_dir):
    """(text, *args, version=None) -> TaskResult. export.json 의 데이터에서 text 로 문항을 찾아 하위 에이전트 답을 돌려준다."""
    tasks = _tasks()
    meta = _meta(out_dir)
    rows = _rows(meta["data"])
    by_text = {r["text"]: r["id"] for r in rows}
    if len(by_text) != len(rows):
        raise ValueError("같은 text 를 가진 문항이 있어 답을 문항에 붙일 수 없습니다")
    outputs = _load_outputs(out_dir, meta["ids"])
    zero = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}

    def fn(text, *args, version=None):
        rid = by_text.get(text)
        out = outputs.get(rid)
        info = {"runner": RUNNER, "version": version}
        if out is None:
            return tasks.TaskResult(None, dict(zero), 0.0, "missing", "", f"출력 없음 ({RUNNER}, id={rid})", "", info)
        if not isinstance(out, dict):
            return tasks.TaskResult(None, dict(zero), 0.0, "end_turn", json.dumps(out, ensure_ascii=False),
                                    f"출력이 객체가 아님 ({type(out).__name__})", "", info)
        return tasks.TaskResult(out, dict(zero), 0.0, "end_turn", json.dumps(out, ensure_ascii=False), None, "", info)

    return fn


def score(out_dir, name, change, *, task=None, version=None, data=None, results_dir=RESULTS_DIR):
    """하위 에이전트 답으로 eval_judge / eval_ext 를 돌려 기록한다. task·version·data 는 export.json 을 따른다."""
    meta = _meta(out_dir)
    for key, given in (("task", task), ("version", version),
                       ("data", str(Path(data).resolve()) if data else None)):
        if given is not None and given != meta[key]:
            sys.exit(f"오류: --{key} {given!r} 가 내보낸 값 {meta[key]!r} 와 다릅니다 (export.json)")
    tasks = _tasks()
    module = __import__("eval_judge" if meta["task"] == "judge" else "eval_ext")
    argv = ["--data", meta["data"], "--change", f"{CHANGE_PREFIX} {change}", "--name", f"sub-{name}",
            "--results-dir", str(results_dir), "--version", meta["version"], "--workers", "1"]
    return module.main(argv, task_fn=replay_fn(out_dir), fingerprint_fn=tasks.fingerprint,
                       model=tasks.MODEL, versions=tasks.VERSIONS)


def main(argv=None):
    p = argparse.ArgumentParser(description="Haiku 하위 에이전트 실행용 내보내기/채점")
    p.add_argument("command", choices=["export", "score"])
    p.add_argument("--task", choices=["judge", "ext"])
    p.add_argument("--version")
    p.add_argument("--data")
    p.add_argument("--out", required=True)
    p.add_argument("--batch-size", type=int, default=25)
    p.add_argument("--name", default="run")
    p.add_argument("--change", default="")
    args = p.parse_args(argv)
    if args.command == "export":
        if not args.task or not args.version:
            p.error("export 에는 --task 와 --version 이 필요합니다")
        data = Path(args.data) if args.data else DEFAULT_DATA[args.task]
        for path in export(args.task, args.version, data, args.out, args.batch_size):
            print(path)
        return 0
    if not args.change.strip():
        p.error("score 에는 --change 가 필요합니다")
    return score(args.out, args.name, args.change, task=args.task, version=args.version, data=args.data)


if __name__ == "__main__":
    sys.exit(main())
