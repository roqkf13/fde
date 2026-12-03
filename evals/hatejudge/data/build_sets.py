"""K-HATERS 2.0 val/test 에서 평가셋을 고정 시드로 뽑는다 (API 호출 없음, hatejudge/DESIGN.md §3).

    .venv/bin/python -I evals/hatejudge/data/build_sets.py

| 파일 | 출처 | 기본 크기 |
|---|---|---|
| judge.jsonl | val | 라벨별 25 (100) |
| judge_holdout.jsonl | test | 라벨별 15 (60) |
| ext.jsonl / ext_holdout.jsonl | 위 두 파일에서 normal 을 뺀 문항 그대로 | 75 / 45 |
| fewshot_pool.jsonl | val 에서 judge 문항을 뺀 나머지 | 라벨별 10 (40) |

L1/L2 는 드문 대상(gender, age, disabled, religion)마다 후보가 있으면 먼저 하나씩 뽑고 나머지를 무작위로 채운다.
원본 파일(data/external/k_haters/)은 읽기만 한다.
"""

import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_VAL = ROOT / "data" / "external" / "k_haters" / "val_v2.jsonl"
DEFAULT_TEST = ROOT / "data" / "external" / "k_haters" / "test_v2.jsonl"
DEFAULT_OUT = Path(__file__).resolve().parent

DATASET = "K-HATERS 2.0"
LABELS = ["normal", "offensive", "L1_hate", "L2_hate"]
RARE_TARGETS = ["gender", "age", "disabled", "religion"]
HATE = {"L1_hate", "L2_hate"}
SEED = 20261126


def _read(path):
    with open(path, encoding="utf-8") as f:
        rows = [json.loads(line) for line in f if line.strip()]
    return sorted((r for r in rows if (r.get("text") or "").strip()), key=lambda r: r["id"])


def _pick(rng, candidates, n, label):
    """candidates(원본 id 순)에서 n개. 혐오 라벨이면 드문 대상을 먼저 하나씩 고른다."""
    chosen = []
    if label in HATE:
        for cat in RARE_TARGETS:
            if len(chosen) >= n:
                break
            pool = [c for c in candidates if cat in (c.get("target_label") or []) and c not in chosen]
            if pool:
                chosen.append(rng.choice(pool))
    rest = [c for c in candidates if c not in chosen]
    chosen += rng.sample(rest, min(n - len(chosen), len(rest)))
    return sorted(chosen, key=lambda r: r["id"])


def _sample(rows, per_label, rng):
    out = []
    for label in LABELS:
        out += _pick(rng, [r for r in rows if r["label"] == label], per_label, label)
    return out


def _item(prefix, k, split, r):
    return {
        "id": f"{prefix}-{k:03d}",
        "source": {"dataset": DATASET, "split": split, "orig_id": r["id"]},
        "text": r["text"],
        "label": r["label"],
        "targets": list(r.get("target_label") or []),
        "offensive_offsets": r.get("offensiveness_rationale") or [],
        "target_offsets": r.get("target_rationale") or [],
    }


def _items(prefix, split, rows):
    return [_item(prefix, k, split, r) for k, r in enumerate(rows, start=1)]


def _write(path, items):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for it in items:
            f.write(json.dumps(it, ensure_ascii=False) + "\n")


def build_sets(val_path, test_path, out_dir, *, per_label_dev=25, per_label_holdout=15, fewshot_per_label=10,
               seed=SEED):
    """다섯 평가 파일을 out_dir 에 쓰고 {파일 이름: 문항 수} 를 돌려준다."""
    val, test = _read(val_path), _read(test_path)
    dev = _sample(val, per_label_dev, random.Random(seed))
    taken = {r["id"] for r in dev}
    pool = _sample([r for r in val if r["id"] not in taken], fewshot_per_label, random.Random(seed + 1))
    hold = _sample(test, per_label_holdout, random.Random(seed + 2))

    judge = _items("HJ", "val", dev)
    holdout = _items("HJH", "test", hold)
    files = {
        "judge.jsonl": judge,
        "judge_holdout.jsonl": holdout,
        "ext.jsonl": [it for it in judge if it["label"] != "normal"],
        "ext_holdout.jsonl": [it for it in holdout if it["label"] != "normal"],
        "fewshot_pool.jsonl": _items("HJF", "val", pool),
    }
    out_dir = Path(out_dir)
    for name, items in files.items():
        _write(out_dir / name, items)
    return {name: len(items) for name, items in files.items()}


def _coverage(path):
    items = [json.loads(line) for line in open(path, encoding="utf-8")]
    hate = [it for it in items if it["label"] in HATE]
    return {cat: sum(cat in it["targets"] for it in hate) for cat in RARE_TARGETS}


def main():
    counts = build_sets(DEFAULT_VAL, DEFAULT_TEST, DEFAULT_OUT)
    for name, n in counts.items():
        print(f"{name} {n}")
    for name in ("judge.jsonl", "judge_holdout.jsonl"):
        print(f"{name} L1/L2 드문 대상: {_coverage(DEFAULT_OUT / name)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
