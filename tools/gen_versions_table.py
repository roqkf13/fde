"""발표 덱 「단계별 버전」 장의 비교표 셀을 evals/game/results/*_runs.csv에서 바로 만든다 (손으로 옮겨 적지 않는다)."""
import csv
import statistics as st
from collections import defaultdict

ROOT = "evals/game/results"
# 단계, 이름, 데이터 파일, 지표, 버전별 짧은 변경 이름, 사용 중, 안 씀/하락
SPEC = [
    ("cls", "분류", "cls_hard.jsonl", "accuracy",
     {"v1": "기준선", "v2": "경계 규칙", "v3": "예시 7개", "v4": "판단 절차", "v5": "thinking 끔", "v6": "규칙 9 보완", "v7": "규칙 5 보완"},
     "v7", {"v5"}),
    ("ext", "추출", "ext.jsonl", "item_exact_acc",
     {"v1": "기준선", "v2": "추출 규칙", "v3": "예시 4개", "v4": "용어 사전", "v5": "번호 규칙", "v6": "thinking 끔"},
     "v6", {"v3"}),
    ("inv", "조회", "inv.jsonl", "item_exact_acc",
     {"v1": "기준선", "v2": "도구 먼저", "v3": "오타 규칙"},
     "v3", set()),
    ("score", "채점", "score.jsonl", "item_exact_acc",
     {"v1": "기준선", "v2": "세부 루브릭", "v3": "채점 절차", "v4": "예시 3개", "v5": "루브릭 보완", "v6": "effort low", "v7": "effort high"},
     "v7", {"v6"}),
]


def pct(x):
    v = round(x * 100, 1)
    return "100%" if v == 100 else f"{v:.1f}%"


out = []
for task, name, data, metric, labels, on, off in SPEC:
    rows = list(csv.DictReader(open(f"{ROOT}/{task}_runs.csv", encoding="utf-8-sig")))
    agg = defaultdict(list)
    for r in rows:
        if r["data_file"].endswith("/" + data):
            agg[r["version"]].append(r)
    n = agg["v1"][0]["n"]
    out.append(f'<div class="vt-stage"><p class="vt-name">{name}</p><p class="vt-n">{n}문항</p></div>')
    for i in range(1, 8):
        v = f"v{i}"
        if v not in agg:
            out.append('<div class="vt-empty"></div>')
            continue
        rs = agg[v]
        assert v in labels, (task, v)
        score = st.mean(float(r[metric]) for r in rs)
        lat = st.mean(float(r["avg_latency_sec"]) for r in rs)
        cost = st.mean(float(r["cost_per_1k_items_usd"]) for r in rs)
        cls = "vt-cell on" if v == on else ("vt-cell off" if v in off else "vt-cell")
        out.append(f'<div class="{cls}"><p class="vt-change">{labels[v]}</p><p class="vt-score">{pct(score)}</p>'
                   f'<p class="vt-meta">{lat:.1f}초 · ${cost:.2f}</p></div>')
        print(f"# {task} {v} n_runs={len(rs)} {metric}={score:.4f} lat={lat:.3f} cost={cost:.4f} change={rs[0]['change'][:40]}")
print("\n".join(out))
