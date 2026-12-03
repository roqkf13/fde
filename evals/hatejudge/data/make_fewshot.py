"""few-shot 예시 블록을 fewshot_pool.jsonl 에서 정해 둔 규칙으로 뽑아 출력한다 (hatejudge/prompts.py 에 붙여 넣은 원본).

규칙(결과를 보기 전에 정함, 손으로 고르지 않는다):
- normal: id 순 앞 2건
- offensive / L1_hate / L2_hate: 정답 근거 구간(offensive_offsets)과 대상(targets)이 모두 표시된 문항 중 id 순 앞 2건
basis 는 정답 등급과 대상에서 정해진 문장으로 만든다. 출력 블록에는 중괄호를 쓰지 않는다(정적 프롬프트 검사).

    .venv/bin/python -I evals/hatejudge/data/make_fewshot.py
"""

import json
from pathlib import Path

POOL = Path(__file__).resolve().parent / "fewshot_pool.jsonl"
LABELS = ["normal", "offensive", "L1_hate", "L2_hate"]
NAMES = {"gender": "성별", "age": "연령", "region_race": "인종·출신", "religion": "종교", "political": "정치 성향",
         "job": "직업", "disabled": "장애", "individual": "특정 개인", "others": "그 밖의 대상"}
PROTECTED = {"gender", "age", "region_race", "religion", "political", "job", "disabled"}


def pick(rows):
    out = []
    for label in LABELS:
        cands = [r for r in rows if r["label"] == label]
        if label != "normal":
            cands = [r for r in cands if r["offensive_offsets"] and r["targets"]]
        out += sorted(cands, key=lambda r: r["id"])[:2]
    return out


def _uniq(xs):
    seen, out = set(), []
    for x in xs:
        if x not in seen:
            seen.add(x)
            out.append(x)
    return out


def basis(r):
    if r["label"] == "normal":
        return "공격하는 대상이 없거나 공격성 강도가 0이다."
    names = ", ".join(f"{NAMES[t]}({t})" for t in r["targets"])
    if r["label"] == "offensive":
        return f"공격 대상은 {names}이다. 보호 속성 집단을 향하지 않으므로 offensive."
    level = "명백한 공격(강도 2)" if r["label"] == "L2_hate" else "약한 공격(최고 강도 1)"
    return f"공격 대상은 {names}이다. 보호 속성 집단을 향한 {level}."


def spans(r, key):
    return _uniq(r["text"][s:e] for s, e in r[key])


def judge_block(rows):
    lines = ["# 예시 (같은 데이터셋의 다른 댓글과 그 정답)"]
    for r in rows:
        lines += ["", f"댓글: {r['text']}", f"→ basis: {basis(r)} / label: {r['label']}"]
    return "\n".join(lines)


def ext_block(rows):
    q = lambda xs: ", ".join(f"「{x}」" for x in xs) or "없음"  # noqa: E731
    lines = ["# 예시 (같은 데이터셋의 다른 댓글과 그 정답)"]
    for r in rows:
        if r["label"] == "normal":
            continue
        lines += ["", f"댓글: {r['text']}", f"판정 결과: {r['label']}",
                  f"→ targets: {', '.join(r['targets'])} / offensive_spans: {q(spans(r, 'offensive_offsets'))}"
                  f" / target_spans: {q(spans(r, 'target_offsets'))}"]
    return "\n".join(lines)


def main():
    rows = [json.loads(line) for line in open(POOL, encoding="utf-8")]
    chosen = pick(rows)
    print("# 고른 문항:", ", ".join(r["id"] for r in chosen))
    print(judge_block(chosen))
    print()
    print(ext_block(chosen))


if __name__ == "__main__":
    main()
