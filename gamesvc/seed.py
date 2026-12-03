"""데모용: DB의 신고 예시(samples)를 신고자별로 접수해 파이프라인을 끝까지 돌려 저장한다.

실행: .venv/bin/python -m gamesvc.seed [--per-account N] [--reset]
서버를 띄우기 전에 한 번 실행하면 검토 대기열에 신고가 채워진다(실제 API 호출).
"""
import argparse
from concurrent.futures import ThreadPoolExecutor

from . import facts, pipeline


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-account", type=int, default=3)
    ap.add_argument("--reset", action="store_true", help="기존 reports.json을 비우고 시작")
    args = ap.parse_args()
    if args.reset and pipeline.STORE_PATH.exists():
        pipeline.STORE_PATH.unlink()
    store = pipeline.Store()
    db = facts.load_db()
    ids = []
    for account, texts in db.get("samples", {}).items():
        nick = db["accounts"][account]["nickname"]
        for text in texts[: args.per_account]:
            ids.append(store.create(account, nick, text)["id"])
    with ThreadPoolExecutor(max_workers=4) as ex:
        list(ex.map(lambda rid: pipeline.run_report(store, rid), ids))
    for rid in ids:
        r = store.get(rid)
        d = (r.get("result") or {}).get("derived") or {}
        print(rid, r["status"], (r.get("result") or {}).get("category"), d.get("priority_level"), d.get("evidence_total"), r.get("error") or "")


if __name__ == "__main__":
    main()
