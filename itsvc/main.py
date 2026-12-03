"""IT 요청 데스크 백엔드 (FastAPI).

실행: .venv/bin/uvicorn itsvc.main:app --port 8000
로그인한 사용자 ID가 세션 상태가 되고, 그 ID의 DB와 단기 메모리만 사용한다.
API 키 사용, 모델 호출, 도구 실행은 모두 서버에서 처리한다.
"""
import secrets
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import pipeline, tools
from .memory import Session

STATIC = Path(__file__).resolve().parent / "static"
COOKIE = "sid"
SESSION_TTL = 60 * 60 * 8
MAX_JOBS = 300

app = FastAPI(title="IT 요청 데스크")
SESSIONS = {}   # sid -> Session
JOBS = {}       # request_id -> Job
_lock = threading.Lock()


def find_session(request: Request):
    return SESSIONS.get(request.cookies.get(COOKIE, ""))


def need_session(request: Request) -> Session:
    s = find_session(request)
    if s is None:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    return s


def page(name):
    return FileResponse(STATIC / name, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------------------
# 페이지: 첫 페이지는 로그인 화면
# ---------------------------------------------------------------------------
@app.get("/", include_in_schema=False)
def login_page(request: Request):
    if find_session(request):
        return RedirectResponse("/chat")
    return page("login.html")


@app.get("/chat", include_in_schema=False)
def chat_page(request: Request):
    if not find_session(request):
        return RedirectResponse("/")
    return page("chat.html")


# ---------------------------------------------------------------------------
# 로그인 / 로그아웃
# ---------------------------------------------------------------------------
class LoginBody(BaseModel):
    user_id: str = Field(min_length=1, max_length=32)


@app.post("/api/login")
def login(body: LoginBody, response: Response):
    uid = body.user_id.strip()
    if not tools.user_exists(uid):
        raise HTTPException(status_code=404, detail="등록되지 않은 사용자 ID입니다.")
    profile = tools.load_user_db(uid)["user"]
    sid = secrets.token_urlsafe(24)
    with _lock:
        SESSIONS[sid] = Session(sid=sid, user_id=uid, profile=profile)
    response.set_cookie(COOKIE, sid, httponly=True, samesite="lax", max_age=SESSION_TTL)
    return {"user": profile}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with _lock:
        SESSIONS.pop(request.cookies.get(COOKIE, ""), None)
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(request: Request):
    s = need_session(request)
    db = tools.load_user_db(s.user_id)
    return {
        "user": db["user"],
        "assets": [{k: a[k] for k in ("asset_id", "type", "model", "status")} for a in db["assets"]],
        "suggestions": db.get("suggested_questions", []),
    }


# ---------------------------------------------------------------------------
# 대화: 요청을 접수하고 request_id로 진행 상황과 결과를 가져간다
# ---------------------------------------------------------------------------
class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


@app.post("/api/chat")
def chat(body: ChatBody, request: Request):
    s = need_session(request)
    message = body.message.strip()
    if not message:
        raise HTTPException(status_code=400, detail="메시지를 입력해 주세요.")
    with _lock:
        if s.busy:
            raise HTTPException(status_code=409, detail="이전 요청을 처리하는 중입니다.")
        s.busy = True
        job = pipeline.Job(s.user_id, message)
        JOBS[job.request_id] = job
        for old in list(JOBS)[:-MAX_JOBS]:
            JOBS.pop(old, None)
    s.messages.append({"role": "user", "text": message, "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    threading.Thread(target=pipeline.run_turn, args=(s, job), daemon=True).start()
    return {"request_id": job.request_id}


@app.get("/api/requests/{request_id}")
def get_request(request_id: str, request: Request, after: int = 0):
    s = need_session(request)
    job = JOBS.get(request_id)
    if job is None or job.user_id != s.user_id:   # 다른 사용자의 요청은 존재하지 않는 것처럼 답한다
        raise HTTPException(status_code=404, detail="요청을 찾을 수 없습니다.")
    after = max(0, after)
    events = job.events[after:]
    return {"request_id": job.request_id, "status": job.status, "events": events,
            "next": after + len(events), "result": job.result, "error": job.error}


@app.get("/api/state")
def state(request: Request):
    s = need_session(request)
    return {"memory": s.memory.snapshot(), "usage_total": s.usage_total, "busy": s.busy}


@app.get("/api/history")
def history(request: Request):
    s = need_session(request)
    return {"messages": s.messages, "busy": s.busy}


@app.post("/api/reset")
def reset(request: Request):
    s = need_session(request)
    with _lock:
        if s.busy:
            raise HTTPException(status_code=409, detail="이전 요청을 처리하는 중입니다.")
        s.memory.reset_case()
    s.messages.append({"role": "system", "text": "새 문의를 시작합니다. 현재 문의 상태와 최근 대화를 비웠습니다. 10분 안에 조회한 자산 정보는 다시 씁니다.",
                       "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
    return {"memory": s.memory.snapshot()}


app.mount("/static", StaticFiles(directory=STATIC), name="static")
