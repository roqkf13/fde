"""게임 신고 검토 서비스 백엔드 (FastAPI).

실행: .venv/bin/uvicorn gamesvc.main:app --port 8100
- 로그인 ID가 세션 상태가 된다. 신고자(1, 2, 3)는 신고 접수와 내 신고 조회만,
  운영자(admin)는 검토 대기열과 상세, 처리, 평가셋 보기(/evals, 읽기 전용)만 할 수 있다.
- API 키, 모델 호출, DB 조회는 모두 서버에서 처리한다.
"""
import secrets
import threading
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import evalsets, facts, pipeline, tasks, tools

STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "gsid"
SESSION_TTL = 60 * 60 * 8
ACTIONS = ("제재", "경고", "기각")

app = FastAPI(title="크로노 아레나 신고 검토")
SESSIONS = {}
_lock = threading.Lock()
store = pipeline.Store()


def session(request: Request):
    return SESSIONS.get(request.cookies.get(COOKIE, ""))


def need(request: Request, role=None):
    s = session(request)
    if s is None:
        raise HTTPException(401, "로그인이 필요합니다.")
    if role and s["role"] != role:
        raise HTTPException(403, "이 기능을 쓸 수 없는 계정입니다.")
    return s


def page(name):
    return FileResponse(STATIC / name, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# 페이지
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def login_page(request: Request):
    s = session(request)
    if s:
        return RedirectResponse("/review" if s["role"] == "operator" else "/report")
    return page("login.html")


@app.get("/report", include_in_schema=False)
def report_page(request: Request):
    s = session(request)
    if not s or s["role"] != "reporter":
        return RedirectResponse("/")
    return page("report.html")


@app.get("/review", include_in_schema=False)
def review_page(request: Request):
    s = session(request)
    if not s or s["role"] != "operator":
        return RedirectResponse("/")
    return page("review.html")


@app.get("/evals", include_in_schema=False)
def evals_page(request: Request):
    s = session(request)
    if not s or s["role"] != "operator":
        return RedirectResponse("/")
    return page("evals.html")


# ---------------------------------------------------------------------------
# 로그인
# ---------------------------------------------------------------------------
class LoginBody(BaseModel):
    user_id: str = Field(min_length=1, max_length=32)


@app.post("/api/login")
def login(body: LoginBody, response: Response):
    acc = facts.load_db()["accounts"].get(body.user_id.strip())
    if acc is None:
        raise HTTPException(404, "등록되지 않은 ID입니다.")
    sid = secrets.token_urlsafe(24)
    s = {"account": body.user_id.strip(), "nickname": acc["nickname"], "role": acc["role"]}
    with _lock:
        SESSIONS[sid] = s
    response.set_cookie(COOKIE, sid, httponly=True, samesite="lax", max_age=SESSION_TTL)
    return {**s, "next": "/review" if s["role"] == "operator" else "/report"}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with _lock:
        SESSIONS.pop(request.cookies.get(COOKIE, ""), None)
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    s = need(request)
    out = dict(s)
    if s["role"] == "reporter":
        db = facts.load_db()
        out["samples"] = db.get("samples", {}).get(s["account"], [])
    out["versions"] = tasks.DEFAULT
    return out


# ---------------------------------------------------------------------------
# 신고자
# ---------------------------------------------------------------------------
@app.get("/api/my/matches")
def my_matches(request: Request):
    s = need(request, "reporter")
    rows = tools.recent_matches(facts.load_db(), s["nickname"], limit=8)
    return {"matches": rows}


class ReportBody(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


@app.post("/api/reports")
def create_report(body: ReportBody, request: Request):
    s = need(request, "reporter")
    text = body.text.strip()
    if not text:
        raise HTTPException(400, "신고 내용을 입력해 주세요.")
    r = store.create(s["account"], s["nickname"], text)
    pipeline.start(store, r["id"])
    return {"id": r["id"], "status": r["status"]}


@app.get("/api/my/reports")
def my_reports(request: Request):
    s = need(request, "reporter")
    return {"reports": [pipeline.public_view(r) for r in store.mine(s["account"])]}


def _owned(request, rid):
    s = need(request)
    r = store.get(rid)
    if r is None or (s["role"] != "operator" and r["account"] != s["account"]):
        raise HTTPException(404, "신고를 찾을 수 없습니다.")   # 남의 신고는 없는 것처럼 답한다
    return s, r


@app.get("/api/reports/{rid}")
def get_report(rid: str, request: Request):
    s, r = _owned(request, rid)
    if s["role"] == "operator":
        db = facts.load_db()
        res = r.get("result") or {}
        targets = [t["nickname"] for t in (res.get("resolution") or {}).get("targets", [])]
        gid = (res.get("resolution") or {}).get("game_id")
        return {**r, "histories": facts.histories_for(db, targets),
                "match": db["matches"].get(gid) if gid else None,
                "profiles": [p for p in (facts.find_player(db, t) for t in targets) if p],
                "reference": db["meta"]["reference"]}
    return pipeline.public_view(r)


class SupplementBody(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


@app.post("/api/reports/{rid}/supplement")
def supplement(rid: str, body: SupplementBody, request: Request):
    s, r = _owned(request, rid)
    if s["role"] != "reporter":
        raise HTTPException(403, "신고자만 보완할 수 있습니다.")
    if not pipeline.can_supplement(r):
        raise HTTPException(409, f"지금은 보완할 수 없는 상태입니다: {r['status']}")
    pipeline.add_supplement(store, r, body.text.strip())
    pipeline.start(store, rid)
    return {"id": rid, "status": r["status"]}


# ---------------------------------------------------------------------------
# 운영자
# ---------------------------------------------------------------------------
@app.get("/api/queue")
def queue(request: Request):
    need(request, "operator")
    rows = []
    for r in store.queue():
        res = r.get("result") or {}
        d = res.get("derived") or {}
        rows.append({
            "id": r["id"], "status": r["status"], "created_at": r["created_at"], "reporter": r["reporter"],
            "category": res.get("category"), "game_id": (res.get("resolution") or {}).get("game_id"),
            "targets": [t["nickname"] for t in (res.get("resolution") or {}).get("targets", [])],
            "priority_level": d.get("priority_level"), "priority_score": d.get("priority_score"),
            "evidence_total": d.get("evidence_total"), "evidence_level": d.get("evidence_level"),
            "needs_supplement": d.get("needs_supplement"), "false_report_suspected": d.get("false_report_suspected"),
            "note": (res.get("score") or {}).get("review_note"), "decision": r.get("decision"),
            "text": r["text"][:120],
        })
    return {"reports": rows}


class DecisionBody(BaseModel):
    action: str
    memo: str = Field(default="", max_length=500)


@app.post("/api/reports/{rid}/decision")
def decision(rid: str, body: DecisionBody, request: Request):
    s, r = _owned(request, rid)
    if s["role"] != "operator":
        raise HTTPException(403, "운영자만 처리할 수 있습니다.")
    if body.action not in ACTIONS:
        raise HTTPException(400, f"처리 종류는 {', '.join(ACTIONS)} 중 하나입니다.")
    if r["status"] in ("분석 중",):
        raise HTTPException(409, "분석 중인 신고는 처리할 수 없습니다.")
    pipeline.decide(store, r, body.action, body.memo.strip(), s["nickname"])
    return {"id": rid, "status": r["status"]}


@app.post("/api/reports/{rid}/rerun")
def rerun(rid: str, request: Request):
    s, r = _owned(request, rid)
    if s["role"] != "operator":
        raise HTTPException(403, "운영자만 재분석할 수 있습니다.")
    if r["status"] == "분석 중":
        raise HTTPException(409, "이미 분석 중입니다.")
    with store.lock:
        r["status"] = "분석 중"
    pipeline.start(store, rid)
    return {"id": rid, "status": "분석 중"}


# ---------------------------------------------------------------------------
# 평가셋 보기 (운영자, 읽기 전용)
# ---------------------------------------------------------------------------
@app.get("/api/evals")
def eval_sets(request: Request):
    need(request, "operator")
    return {"sets": evalsets.list_sets(), "versions": tasks.DEFAULT}


@app.get("/api/evals/sets/{name}")
def eval_set(name: str, request: Request):
    need(request, "operator")
    out = evalsets.get_set(name)
    if out is None:
        raise HTTPException(404, "평가셋을 찾을 수 없습니다.")
    return out


@app.get("/api/evals/matches/{gid}")
def eval_match(gid: str, request: Request, reporter_account: str = ""):
    need(request, "operator")
    db = facts.load_db()
    m = db["matches"].get(gid)
    if m is None:
        raise HTTPException(404, "DB에 없는 게임입니다.")
    acc = db["accounts"].get(reporter_account) or {}
    return {"match": m, "reporter": acc.get("nickname"), "reference": db["meta"]["reference"]}


app.mount("/static", StaticFiles(directory=STATIC), name="static")
