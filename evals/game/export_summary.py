"""네 평가(cls/ext/inv/score)의 실행 기록을 summary.json 하나로 모은다 (보고서 페이지용, API 호출 없음).

results 폴더의 <task>_runs.csv 를 모두 읽어 실행마다 기본 정보(run_id, 날짜, 이름, 변경사항, 버전, 문항 수, 오류 수),
대표 지표, 속도/비용, 혼동 행렬 내용(confusion_file, 채점은 judged_confusion_file 도), 지표 상세(metrics_file)를 담는다.
CSV 가 없는 태스크는 빈 리스트다.

사용 예:
    .venv/bin/python evals/game/export_summary.py
    .venv/bin/python evals/game/export_summary.py --results-dir /tmp/game_results --out /tmp/summary.json
"""

import argparse
import csv
import json
import sys
from pathlib import Path

_GAME_DIR = Path(__file__).resolve().parent
if str(_GAME_DIR) not in sys.path:
    sys.path.insert(0, str(_GAME_DIR))

import game_common as gc  # noqa: E402

INFO_COLUMNS = ["run_id", "date", "datetime", "name", "change", "version", "model", "prompt_sha", "data_file"]
COUNT_COLUMNS = ["n", "n_errors"]
TABLE_COLUMNS = {  # 내용을 함께 담을 표 파일 컬럼 (summary 키 = 컬럼 이름에서 _file 을 뺀 것)
    "cls": ["confusion_file"],
    "ext": ["confusion_file"],
    "inv": ["confusion_file"],
    "score": ["confusion_file", "judged_confusion_file"],
}


def read_runs_csv(path):
    """runs CSV 를 dict 리스트로 읽는다(헤더 검사 없이 있는 컬럼만). 파일이 없거나 비었으면 빈 리스트."""
    path = Path(path)
    if not path.is_file() or path.stat().st_size == 0:
        return []
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def _cell(value):
    """표 칸: 숫자는 숫자로, 빈 칸은 null, 나머지는 문자열 그대로."""
    if value is None or str(value).strip() == "":
        return None
    number = gc.to_number(value)
    return value if number is None else number


def read_table(results_dir, rel):
    """혼동 행렬 CSV -> {"file", "header", "rows"}. 파일이 없으면 None."""
    if not rel:
        return None
    path = Path(results_dir) / rel
    if not path.is_file():
        return None
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.reader(f))
    if not rows:
        return {"file": rel, "header": [], "rows": []}
    return {"file": rel, "header": rows[0], "rows": [[_cell(c) for c in r] for r in rows[1:]]}


def read_detail(results_dir, rel):
    """지표 상세 JSON(metrics_file). 없거나 읽을 수 없으면 None."""
    if not rel:
        return None
    path = Path(results_dir) / rel
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def run_entry(task, row, results_dir):
    """실행 한 줄 -> summary 항목 (기본 정보, 대표 지표, 속도/비용을 한 단계 키로 펼친다).

    headline 키에는 이 태스크의 대표 지표 이름 목록을 둔다(보고서가 어떤 키를 지표로 그릴지 알 수 있게).
    """
    entry = {c: row.get(c, "") for c in INFO_COLUMNS}
    entry.update({c: gc.to_number(row.get(c)) for c in COUNT_COLUMNS})
    entry.update({c: gc.to_number(row.get(c)) for c in gc.HEADLINE[task]})
    entry.update({c: (row.get(c, "") if c == "pricing" else gc.to_number(row.get(c)))
                  for c in gc.SPEED_COST_COLUMNS})
    entry["headline"] = list(gc.HEADLINE[task])
    for col in TABLE_COLUMNS[task]:
        entry[col[: -len("_file")]] = read_table(results_dir, row.get(col))
    entry["detail"] = read_detail(results_dir, row.get("metrics_file"))
    return entry


def build_summary(results_dir):
    """{task: [실행 항목, ...]} (CSV 순서 = 실행 순서)."""
    results_dir = Path(results_dir)
    return {task: [run_entry(task, row, results_dir) for row in read_runs_csv(results_dir / f"{task}_runs.csv")]
            for task in gc.TASKS}


def build_parser():
    p = argparse.ArgumentParser(description="게임 신고 평가 실행 기록을 summary.json 으로 모으기")
    p.add_argument("--results-dir", default=str(gc.DEFAULT_RESULTS_DIR), help="결과 폴더 (기본 evals/game/results)")
    p.add_argument("--out", help="저장 경로 (기본 <results-dir>/summary.json)")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    results_dir = Path(args.results_dir)
    summary = build_summary(results_dir)
    out = Path(args.out) if args.out else results_dir / "summary.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    counts = ", ".join(f"{task} {len(runs)}개" for task, runs in summary.items())
    print(f"저장: {out} ({counts})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
