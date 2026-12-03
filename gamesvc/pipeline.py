"""신고 한 건의 처리 파이프라인과 신고 저장소(상태 관리).

상태
  분석 중 -> 검토 대기 | 보완 필요 | 오류
  보완 필요 -> (신고자가 보완 입력) -> 분석 중
  검토 대기 | 보완 필요 -> (운영자 처리) -> 처리 완료

단계마다 결과를 저장하고 이벤트를 남긴다. 화면은 이벤트를 폴링해 진행 상황을 보여준다.
각 단계에는 그 단계에 필요한 값만 넘긴다(Context 선별).
  분류  <- 신고문
  추출  <- 신고문 + 분류 유형
  조회  <- 신고문 + 유형 + 추출 결과 + 신고자 닉네임 (도구는 신고자가 참가한 게임만 조회)
  채점  <- 유형별로 고른 DB 사실 + 신고문 + 유형 + 추출 + 조회 결과 (신고·제재 이력은 넣지 않음)
"""
import json
import threading
import time
import uuid
from pathlib import Path

from . import facts, rubric, tasks

ROOT = Path(__file__).resolve().parent.parent
STORE_PATH = ROOT / "data" / "game" / "reports.json"
LOG_PATH = ROOT / "data" / "game" / "llm_calls.jsonl"
MAX_PARALLEL = 4

STAGES = [("classify", "분류"), ("extract", "추출"), ("investigate", "조회"), ("score", "채점")]
_run_slots = threading.Semaphore(MAX_PARALLEL)


def now_iso():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


class Store:
    """신고 저장소. 메모리에 들고 바뀔 때마다 JSON 파일로 저장한다."""

    def __init__(self, path=STORE_PATH):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.reports = {}
        if self.path.exists():
            for r in json.loads(self.path.read_text(encoding="utf-8")):
                if r["status"] == "분석 중":   # 서버가 중간에 내려간 건
                    r["status"] = "오류"
                    r["error"] = "서버 재시작으로 분석이 중단되었습니다. 재분석해 주세요."
                self.reports[r["id"]] = r

    def save(self):
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(list(self.reports.values()), ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)

    def create(self, account, reporter, text):
        rid = f"R-{time.strftime('%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        r = {"id": rid, "account": account, "reporter": reporter, "text": text, "supplements": [],
             "created_at": now_iso(), "updated_at": now_iso(), "status": "분석 중", "error": None,
             "runs": 0, "events": [], "stages": {}, "result": None, "decision": None, "usage_total": None}
        with self.lock:
            self.reports[rid] = r
            self.save()
        return r

    def get(self, rid):
        return self.reports.get(rid)

    def mine(self, account):
        rows = [r for r in self.reports.values() if r["account"] == account]
        return sorted(rows, key=lambda r: r["created_at"], reverse=True)

    def queue(self):
        """검토 대기열: 우선순위 점수 내림차순, 증거 완성도 내림차순, 접수 시각 오름차순."""
        def key(r):
            d = (r.get("result") or {}).get("derived") or {}
            done = r["status"] == "처리 완료"
            return (done, -(d.get("priority_score", -1)), -(d.get("evidence_total", -1)), r["created_at"])
        return sorted(self.reports.values(), key=key)


def full_text(r):
    """원문 + 보완 입력. 보완 입력은 표시를 붙여 뒤에 잇는다(상태 관리: 원문은 바꾸지 않음)."""
    parts = [r["text"]]
    for i, s in enumerate(r["supplements"], 1):
        parts.append(f"[추가 입력 {i}] {s['text']}")
    return "\n\n".join(parts)


def _log_call(r, stage, res):
    LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    rec = {"ts": now_iso(), "report_id": r["id"], "run": r["runs"], "stage": stage, "version": res.meta.get("version"),
           "usage": res.usage, "latency": round(res.latency, 3), "stop_reason": res.stop_reason, "error": res.error,
           "output": res.output, "thinking": res.thinking[:2000]}
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


class StageError(Exception):
    pass


def run_report(store, rid):
    """백그라운드 스레드에서 실행. 신고 한 건을 처음부터 끝까지 분석한다."""
    with _run_slots:
        _run(store, rid)


def _run(store, rid):
    r = store.get(rid)
    db = facts.load_db()
    t0 = time.time()
    text = full_text(r)
    usage_total = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}

    def emit(**ev):
        ev["t"] = round(time.time() - t0, 2)
        with store.lock:
            r["events"].append(ev)
            r["updated_at"] = now_iso()

    def stage(key, label, fn):
        emit(type="stage", stage=key, status="start", label=label)
        res = fn()
        _log_call(r, key, res)
        for k in usage_total:
            usage_total[k] += res.usage.get(k, 0)
        info = {"label": label, "version": res.meta.get("version"), "latency": round(res.latency, 2),
                "usage": res.usage, "stop_reason": res.stop_reason, "thinking": res.thinking, "error": res.error}
        with store.lock:
            r["stages"][key] = info
        if res.output is None:
            emit(type="stage", stage=key, status="error", label=label, summary=res.error)
            raise StageError(f"{label} 단계 실패: {res.error}")
        return res, info

    with store.lock:
        r.update(status="분석 중", error=None, events=[], stages={}, result=None)
        r["runs"] += 1
        store.save()
    try:
        # 1. 분류
        cls, _ = stage("classify", "분류", lambda: tasks.classify(text))
        category = cls.output["category"]
        emit(type="stage", stage="classify", status="done", label="분류", summary=category,
             elapsed=round(cls.latency, 2), usage=cls.usage)

        # 2. 추출 (분류 결과를 입력으로)
        ext, _ = stage("extract", "추출", lambda: tasks.extract(text, category))
        extraction = ext.output
        emit(type="stage", stage="extract", status="done", label="추출",
             summary=f"게임 {extraction.get('game_id') or '없음'}, 대상 {tasks._targets_line(extraction)}",
             elapsed=round(ext.latency, 2), usage=ext.usage)

        # 3. 조회 (function calling)
        def on_tool(call):
            emit(type="tool", stage="investigate", name=call["name"], input=call["input"], is_error=call["is_error"])
        inv, _ = stage("investigate", "조회",
                       lambda: tasks.investigate(text, category, extraction, r["account"], db=db, on_tool=on_tool))
        resolution = tasks._clean_resolution(inv.output, db)
        emit(type="stage", stage="investigate", status="done", label="조회",
             summary=f"게임 {resolution['game_id'] or '특정 불가'}, 대상 {', '.join(t['nickname'] for t in resolution['targets']) or '특정 불가'}"
                     f" (도구 {len(inv.meta['tool_calls'])}회)",
             elapsed=round(inv.latency, 2), usage=inv.usage)

        # 4. 채점 (사실 묶음은 코드가 만든다)
        case = {"report": text, "category": category, "extraction": extraction, "resolution": resolution}
        sc, _ = stage("score", "채점", lambda: tasks.score_case(case, db=db, reporter=r["reporter"]))
        derived = sc.meta["derived"]
        emit(type="stage", stage="score", status="done", label="채점",
             summary=f"{derived['priority_level']} · 증거 {derived['evidence_total']}/8 ({derived['evidence_level']})",
             elapsed=round(sc.latency, 2), usage=sc.usage)

        result = {
            "category": category, "cls_basis": cls.output["basis"],
            "extraction": extraction, "missing": ext.meta.get("missing", []),
            "resolution": resolution, "inv_note": inv.output.get("note", ""), "tool_calls": inv.meta["tool_calls"],
            "facts": sc.meta["facts"], "facts_md": sc.meta["facts_md"],
            "score": sc.output, "derived": derived,
        }
        with store.lock:
            r["result"] = result
            r["status"] = "보완 필요" if derived["needs_supplement"] else "검토 대기"
            r["usage_total"] = usage_total
            r["elapsed"] = round(time.time() - t0, 2)
        emit(type="done", status=r["status"])
    except Exception as e:  # 단계 실패, 예상하지 못한 오류 모두 오류 상태로
        with store.lock:
            r["status"] = "오류"
            r["error"] = str(e)[:300]
            r["usage_total"] = usage_total
        emit(type="error", message=r["error"])
    finally:
        with store.lock:
            r["updated_at"] = now_iso()
            store.save()


def start(store, rid):
    threading.Thread(target=run_report, args=(store, rid), daemon=True).start()


def can_supplement(r):
    return r["status"] in ("보완 필요", "검토 대기", "오류")


def add_supplement(store, r, text):
    with store.lock:
        r["supplements"].append({"ts": now_iso(), "text": text})
        r["status"] = "분석 중"
        store.save()


def decide(store, r, action, memo, by):
    with store.lock:
        r["decision"] = {"action": action, "memo": memo, "by": by, "ts": now_iso()}
        r["status"] = "처리 완료"
        r["updated_at"] = now_iso()
        store.save()


def public_view(r, operator=False):
    """신고자에게는 처리 상태와 보완 요청만, 운영자에게는 전체를 보여준다."""
    if operator:
        return r
    res = r.get("result") or {}
    d = res.get("derived") or {}
    return {
        "id": r["id"], "text": r["text"], "supplements": r["supplements"], "status": r["status"],
        "created_at": r["created_at"], "updated_at": r["updated_at"], "error": r["error"] if r["status"] == "오류" else None,
        "events": [{k: e[k] for k in ("type", "stage", "status", "label", "t") if k in e} for e in r["events"]],
        "category": res.get("category"),
        "game_id": (res.get("resolution") or {}).get("game_id"),
        "needs_supplement": d.get("needs_supplement", False),
        "supplement_requests": (res.get("score") or {}).get("supplement_requests", []) if d.get("needs_supplement") else [],
        "decision": {"action": r["decision"]["action"], "ts": r["decision"]["ts"]} if r.get("decision") else None,
    }
