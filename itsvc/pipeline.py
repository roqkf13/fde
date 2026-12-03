"""한 번의 사용자 입력을 처리하는 파이프라인 (Anthropic SDK 직접 호출).

  0. 라우터   : 이번 입력의 역할(new_case, update_case, followup, smalltalk) 판단
  1. 분류     : llm_cls_v2 프롬프트        (new_case, update_case일 때)
  2. 정보 추출: llm_extract_v2 프롬프트    (분류 결과를 입력으로 사용)
  3. 채점     : llm_scoring_v2 프롬프트    (분류와 추출 결과를 입력으로 사용)
  4. 응답     : function calling으로 자산 DB를 조회하고 답변 생성

프롬프트 캐시 설계
  - 모든 단계의 system 프롬프트는 정적이다. 마지막 system 블록에 cache_control을 붙여
    tools + system을 한 덩어리 prefix로 캐시한다.
  - 사용자 이름, 단기 메모리, 이번 입력 같은 바뀌는 값은 전부 user 메시지(동적 suffix)에만 넣는다.
  - 4단계 도구 루프에서는 마지막 블록에도 breakpoint를 옮겨 붙여 앞선 호출의 prefix를 다시 읽는다.
"""
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from llm_extract_v2 import parse_classification
from llm_scoring_v2 import parse_extraction

from . import prompts, tools
from .memory import normalize_asset_id

load_dotenv()

MODEL = "claude-haiku-5-5"  # 이 API 키로는 항상 하이쿠를 쓴다
ROOT = Path(__file__).resolve().parent.parent
LOG_DIR = ROOT / "data" / "logs"
HISTORY_DIR = ROOT / "data" / "history"
MAX_TOOL_ROUNDS = 5
INTENTS = ("new_case", "update_case", "followup", "smalltalk")
METRIC_NAMES = ["정보 충분성", "증상·요청 구체성", "발생 상황·재현 정보", "진단 단서", "요청 명확성", "긴급도·영향도 단서"]

_client = None
_client_lock = threading.Lock()
_file_lock = threading.Lock()


def get_client():
    global _client
    with _client_lock:
        if _client is None:
            _client = anthropic.Anthropic(api_key=os.environ["CLAUDE_API_KEY"], max_retries=2, timeout=180.0)
        return _client


# ---------------------------------------------------------------------------
# 요청(Job): 화면이 request_id로 진행 상황과 결과를 가져간다
# ---------------------------------------------------------------------------
class Job:
    def __init__(self, user_id, message):
        self.request_id = uuid.uuid4().hex[:12]
        self.user_id = user_id
        self.message = message
        self.status = "running"      # running, done, error
        self.events = []
        self.stages = []             # 완료된 단계 요약 (결과에 같이 담는다)
        self.tool_calls = []
        self.result = None
        self.error = None
        self.t0 = time.time()
        self.usage_total = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0}

    def emit(self, **ev):
        ev["t"] = round(time.time() - self.t0, 2)
        self.events.append(ev)

    def stage_start(self, stage, label):
        self.emit(type="stage", stage=stage, status="start", label=label)

    def stage_done(self, stage, label, summary, usage, elapsed, thinking="", extra=None):
        rec = {"stage": stage, "label": label, "summary": summary, "elapsed": round(elapsed, 2), "usage": usage}
        self.stages.append({**rec, "thinking": thinking, **(extra or {})})
        for k in self.usage_total:
            self.usage_total[k] += usage[k]
        self.emit(type="stage", status="done", **rec)

    def stage_skip(self, stage, label, reason):
        rec = {"stage": stage, "label": label, "summary": reason, "skipped": True}
        self.stages.append(rec)
        self.emit(type="stage", status="skip", **rec)


class Refusal(Exception):
    pass


# ---------------------------------------------------------------------------
# LLM 호출 (정적 prefix에 cache_control)
# ---------------------------------------------------------------------------
def usage_of(resp):
    u = resp.usage
    return {
        "input": u.input_tokens or 0,
        "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
        "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0,
        "output": u.output_tokens or 0,
    }


def call_llm(system_prompt, messages, *, tool_defs=None, thinking=True):
    kwargs = {
        "model": MODEL,
        "max_tokens": 16000,
        # 마지막 system 블록의 breakpoint가 tools + system을 함께 캐시한다
        "system": [{"type": "text", "text": system_prompt, "cache_control": {"type": "ephemeral"}}],
        "messages": messages,
    }
    # 추론은 thinking에서 하고 요약만 받는다. 라우터처럼 짧은 판단은 thinking을 끈다.
    kwargs["thinking"] = {"type": "adaptive", "display": "summarized"} if thinking else {"type": "disabled"}
    if tool_defs:
        kwargs["tools"] = tool_defs
    t0 = time.time()
    resp = get_client().messages.create(**kwargs)
    elapsed = time.time() - t0
    if resp.stop_reason == "refusal":
        raise Refusal(str(resp.stop_details))
    return resp, usage_of(resp), elapsed


def text_of(resp):
    return "".join(b.text for b in resp.content if b.type == "text")


def thinking_of(resp):
    return "\n\n".join(b.thinking for b in resp.content if b.type == "thinking" and b.thinking)


def get_section(text, title):
    m = re.search(rf"## {title}\s*\n(.*?)(?=\n## |\Z)", text, re.DOTALL)
    return m.group(1).strip() if m else ""


def kv(text, key):
    m = re.search(rf"^- {re.escape(key)}:[ \t]*(.*)$", text, re.MULTILINE)
    return m.group(1).strip() if m else ""


# ---------------------------------------------------------------------------
# 0단계: 라우터
# ---------------------------------------------------------------------------
def router_message(mem, message):
    parts = [f"## 활성 문의\n{'있음' if mem.active else '없음'}"]
    if mem.active:
        parts.append("## 확정 상태\n" + mem.state_text())
    if mem.recent:
        parts.append("## 최근 대화\n" + mem.recent_text())
    parts.append("## 이번 입력\n" + message)
    return "\n\n".join(parts)


def parse_intent(text, active):
    m = re.search(r"^의도:[ \t]*(\w+)", text, re.MULTILINE)
    intent = m.group(1) if m and m.group(1) in INTENTS else ("update_case" if active else "new_case")
    if not active and intent in ("update_case", "followup"):
        intent = "new_case"   # 활성 문의가 없으면 이어 갈 대상이 없다
    r = re.search(r"^이유:[ \t]*(.*)$", text, re.MULTILINE)
    return intent, (r.group(1).strip() if r else "")


# ---------------------------------------------------------------------------
# 1~3단계: 분석 체인
# ---------------------------------------------------------------------------
def compose_inquiry(texts):
    """현재 문의에 대한 사용자 입력을 하나의 문의 원문으로 합친다."""
    return texts[0] + "".join(f"\n\n[추가 입력] {t}" for t in texts[1:])


def parse_score(text):
    metrics = []
    for name in METRIC_NAMES:
        m = re.search(rf"^- {re.escape(name)}:[ \t]*(?:(\d)/2|해당 없음)", text, re.MULTILINE)
        metrics.append({"name": name, "score": int(m.group(1)) if (m and m.group(1)) else None})
    summary = get_section(text, "종합")
    return {
        "metrics": metrics,
        "total": kv(summary, "합계"),
        "ratio": kv(summary, "비율"),
        "verdict": kv(summary, "처리 판정").split(" — ")[0],
        "supplement": get_section(text, "보충 요청"),
    }


def run_analysis(job, inquiry):
    # 1단계: 분류
    job.stage_start("classify", "분류")
    resp, usage, dt = call_llm(prompts.CLASSIFY_PROMPT, [{"role": "user", "content": inquiry}])
    category, basis = parse_classification(resp)
    job.stage_done("classify", "분류", f"분류: {category or '(빈값)'}", usage, dt, thinking_of(resp),
                   {"detail": basis})

    # 2단계: 분류 결과를 활용한 정보 추출
    job.stage_start("extract", "정보 추출")
    msg = f"## 문의\n{inquiry}\n\n## 1단계 분류 결과\n분류: {category or '(빈값)'}\n판단 근거: {basis}"
    resp, usage, dt = call_llm(prompts.EXTRACT_PROMPT, [{"role": "user", "content": msg}])
    extracted, to_check = parse_extraction(resp)
    asset_raw = kv(extracted, "asset_id")
    os_raw = kv(extracted, "os")
    symptom = kv(extracted, "증상")
    asset_id = normalize_asset_id(asset_raw)
    job.stage_done("extract", "정보 추출",
                   f"asset_id: {asset_id or '없음'} · os: {os_raw or '없음'}", usage, dt, thinking_of(resp),
                   {"detail": symptom})

    # 3단계: 분류와 추출 결과를 활용한 지표별 채점
    job.stage_start("score", "채점")
    msg = (f"## 문의\n{inquiry}\n\n"
           f"## 1단계 분류 결과\n분류: {category or '(빈값)'}\n판단 근거: {basis}\n\n"
           f"## 2단계 정보 추출 결과\n{extracted}\n\n"
           f"### 확인 필요 사항\n{to_check}")
    resp, usage, dt = call_llm(prompts.SCORE_PROMPT, [{"role": "user", "content": msg}])
    score = parse_score(text_of(resp))
    job.stage_done("score", "채점", f"{score['total']} ({score['ratio']}) · {score['verdict']}", usage, dt,
                   thinking_of(resp), {"metrics": score["metrics"]})

    return {
        "category": category, "basis": basis,
        "asset_id": asset_id, "os": "" if os_raw in ("", "없음") else os_raw,
        "symptom": "" if symptom in ("", "없음") else symptom,
        "to_check": to_check, "score": score,
    }


# ---------------------------------------------------------------------------
# 4단계: 도구 호출 응답
# ---------------------------------------------------------------------------
def build_reply_context(profile, mem, intent, message, analysis):
    """바뀌는 값은 전부 여기(동적 suffix)에 넣는다. 바뀌는 정도가 작은 것부터 큰 것 순서로 놓는다."""
    parts = [f"## 사용자\n{profile['name']} ({profile['department']})"]
    if mem.state_text():
        parts.append("## 확정 상태\n" + mem.state_text())
    if mem.facts_text():
        parts.append("## 조회된 사실\n" + mem.facts_text())
    if mem.recent_text():
        parts.append("## 최근 대화\n" + mem.recent_text())
    if analysis:
        s = analysis["score"]
        parts.append(
            "## 이번 턴 분석\n"
            f"판단 근거: {analysis['basis']}\n"
            f"확인 필요 사항:\n{analysis['to_check']}\n"
            f"채점 종합: 합계 {s['total']}, 비율 {s['ratio']}, 처리 판정 {s['verdict']}\n"
            f"보충 요청:\n{s['supplement']}"
        )
    parts.append(f"## 의도\n{intent}")
    parts.append(f"## 이번 입력\n{message}")
    return "\n\n".join(parts)


def tool_summary(name, output):
    try:
        o = json.loads(output)
    except ValueError:
        return output[:80]
    if name == "get_asset_status":
        return f"상태: {o['asset']['status']}" if o.get("found") else "내 자산 목록에 없음"
    return f"알려진 장애 {o.get('incident_count', 0)}건" if o.get("asset_found") else "조회 불가 (내 자산 목록에 없음)"


def run_reply(job, user_id, context_text):
    """Messages API를 tool_use가 끝날 때까지 반복 호출한다. 도구는 user_id의 DB만 읽는다."""
    # breakpoint는 마지막 블록에 둔다. 도구 루프의 다음 호출이 이 prefix를 읽는다.
    messages = [{"role": "user", "content": [{"type": "text", "text": context_text, "cache_control": {"type": "ephemeral"}}]}]
    job.stage_start("reply", "자산 조회와 응답")
    total_dt, thinking_parts = 0.0, []
    usage_sum = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0}
    executed = []   # (name, asset_id, output)
    calls = 0

    for _ in range(MAX_TOOL_ROUNDS):
        resp, usage, dt = call_llm(prompts.REPLY_PROMPT, messages, tool_defs=tools.TOOLS)
        calls += 1
        total_dt += dt
        for k in usage_sum:
            usage_sum[k] += usage[k]
        if thinking_of(resp):
            thinking_parts.append(thinking_of(resp))
        if resp.stop_reason != "tool_use":
            return resp, usage_sum, total_dt, "\n\n".join(thinking_parts), executed, calls

        messages.append({"role": "assistant", "content": resp.content})
        results = []
        for block in resp.content:
            if block.type != "tool_use":
                continue
            output, is_error = tools.execute_tool(user_id, block.name, block.input)
            summary = tool_summary(block.name, output) if not is_error else output
            job.emit(type="tool", name=block.name, input=dict(block.input), summary=summary)
            job.tool_calls.append({"name": block.name, "input": dict(block.input), "summary": summary, "error": is_error})
            if not is_error:
                executed.append((block.name, str(block.input.get("asset_id", "")), output))
            r = {"type": "tool_result", "tool_use_id": block.id, "content": output}
            if is_error:
                r["is_error"] = True
            results.append(r)
        results[-1]["cache_control"] = {"type": "ephemeral"}   # 다음 호출이 여기까지를 prefix로 읽는다
        messages.append({"role": "user", "content": results})

    raise RuntimeError(f"도구 호출이 {MAX_TOOL_ROUNDS}회를 넘어 중단했습니다.")


# ---------------------------------------------------------------------------
# 한 턴 처리
# ---------------------------------------------------------------------------
def append_jsonl(path, record):
    with _file_lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def friendly_error(e):
    if isinstance(e, Refusal):
        return "요청이 거절되었습니다. 표현을 바꿔서 다시 보내 주세요."
    if isinstance(e, anthropic.RateLimitError):
        return "요청이 몰려 잠시 처리할 수 없습니다. 잠시 뒤에 다시 시도해 주세요."
    if isinstance(e, anthropic.APIConnectionError):
        return "LLM API에 연결하지 못했습니다. 네트워크를 확인한 뒤 다시 시도해 주세요."
    if isinstance(e, anthropic.APIStatusError):
        return f"LLM API 오류가 발생했습니다 (HTTP {e.status_code}). 잠시 뒤에 다시 시도해 주세요."
    return "처리 중 오류가 발생했습니다. 다시 시도해 주세요."


def run_turn(session, job):
    """백그라운드 스레드에서 실행된다. 성공하면 session.memory를 새 값으로 교체한다."""
    message = job.message
    log = {"request_id": job.request_id, "user_id": session.user_id, "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
           "message": message}
    try:
        mem = session.memory
        work = mem.copy()   # 중간에 실패해도 단기 메모리가 어긋나지 않도록 사본에서 작업한다

        # 0. 라우터
        job.stage_start("route", "의도 파악")
        resp, usage, dt = call_llm(prompts.ROUTER_PROMPT, [{"role": "user", "content": router_message(mem, message)}],
                                   thinking=False)
        intent, reason = parse_intent(text_of(resp), mem.active)
        job.stage_done("route", "의도 파악", f"의도: {intent}", usage, dt, thinking_of(resp), {"detail": reason})
        log["intent"], log["intent_reason"] = intent, reason

        # 1~3. 분석 체인
        analysis = None
        if intent in ("new_case", "update_case"):
            if intent == "new_case":
                work.reset_case()
            work.case_text.append(message)
            analysis = run_analysis(job, compose_inquiry(work.case_text))
            work.category, work.asset_id = analysis["category"], analysis["asset_id"]
            work.os, work.symptom, work.to_check = analysis["os"], analysis["symptom"], analysis["to_check"]
            work.score = {k: analysis["score"][k] for k in ("total", "ratio", "verdict")}
        else:
            for stage, label in (("classify", "분류"), ("extract", "정보 추출"), ("score", "채점")):
                job.stage_skip(stage, label, "이미 분석한 내용을 그대로 사용")

        # 4. 응답
        context = build_reply_context(session.profile, work, intent, message, analysis)
        resp, usage, dt, thinking, executed, rounds = run_reply(job, session.user_id, context)
        reply_text = text_of(resp)
        sections = {
            "asset": get_section(reply_text, "자산 조회 결과"),
            "answer": get_section(reply_text, "문의자 답변"),
            "followups": get_section(reply_text, "추가 확인 사항"),
        }
        answer_for_memory = sections["answer"] or reply_text
        tool_names = ", ".join(sorted({n for n, _, _ in executed})) or "호출 없음"
        job.stage_done("reply", "자산 조회와 응답", f"도구 {len(executed)}회 · {tool_names}", usage, dt, thinking,
                       {"rounds": rounds})

        # 조회한 사실과 대화를 단기 메모리에 반영
        by_asset = {}
        for name, aid, output in executed:
            by_asset.setdefault(aid, {})[name] = output
        for aid, calls in by_asset.items():
            work.remember_facts(aid, calls)
        work.remember_turn(message, answer_for_memory)

        result = {
            "request_id": job.request_id, "intent": intent, "intent_reason": reason,
            "reply_text": reply_text, "sections": sections,
            "analysis": None if not analysis else {
                "category": analysis["category"], "asset_id": analysis["asset_id"], "os": analysis["os"],
                "symptom": analysis["symptom"], "metrics": analysis["score"]["metrics"],
                "total": analysis["score"]["total"], "ratio": analysis["score"]["ratio"],
                "verdict": analysis["score"]["verdict"],
            },
            "needs_asset_id": bool(analysis and analysis["category"] == "장애" and not analysis["asset_id"]),
            "tool_calls": job.tool_calls,
            "stages": [{k: v for k, v in s.items() if k != "thinking"} for s in job.stages],
            "usage_total": job.usage_total,
            "elapsed": round(time.time() - job.t0, 2),
        }
        session.memory = work   # 커밋
        for k in session.usage_total:
            session.usage_total[k] += job.usage_total[k]
        job.result = result
        job.status = "done"
        job.emit(type="done")
        log.update({"status": "done", "stages": job.stages, "tool_calls": job.tool_calls,
                    "usage_total": job.usage_total, "elapsed": result["elapsed"], "answer": reply_text})
    except Exception as e:  # noqa: BLE001 - 어떤 실패든 화면에 알려야 한다
        job.status = "error"
        job.error = friendly_error(e)
        job.emit(type="error", message=job.error)
        log.update({"status": "error", "error": f"{type(e).__name__}: {e}"[:500], "stages": job.stages})
    finally:
        ts = time.strftime("%Y-%m-%dT%H:%M:%S")
        if job.status == "done":
            session.messages.append({"role": "bot", "request_id": job.request_id, "result": job.result, "ts": ts})
            bot_text = job.result["reply_text"]
        else:
            session.messages.append({"role": "error", "request_id": job.request_id, "text": job.error, "ts": ts})
            bot_text = job.error
        # 원본 이력은 LLM에 보내지 않고 서버에만 보관한다 (사용자별 파일)
        history = HISTORY_DIR / f"{session.user_id}.jsonl"
        append_jsonl(history, {"ts": log["ts"], "session": session.sid[:8], "request_id": job.request_id, "role": "user", "text": message})
        append_jsonl(history, {"ts": ts, "session": session.sid[:8], "request_id": job.request_id, "role": "bot", "text": bot_text})
        append_jsonl(LOG_DIR / f"{session.user_id}.jsonl", log)
        session.busy = False
