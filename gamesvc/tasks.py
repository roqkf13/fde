"""LLM 태스크 4개 (분류, 추출, 조회, 채점). 서비스 파이프라인과 평가 스크립트가 같은 함수를 쓴다.

공통 호출 방식
- system: 정적 프롬프트 한 블록 + cache_control (tools가 있으면 tools + system이 함께 캐시된다)
- user: 마크다운 템플릿. 긴 자료(조회 사실)를 앞에, 지시를 맨 뒤에 둔다.
- output_config.format: JSON Schema (Structured Outputs) -> 응답 text 블록이 스키마를 지키는 JSON
- thinking: adaptive + display summarized (CoT는 thinking 안에서), 버전에 따라 disabled
- stop_reason이 refusal / max_tokens 이면 결과를 쓰지 않고 오류로 돌려준다.
"""
import hashlib
import json
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import anthropic
from dotenv import load_dotenv

from . import facts, prompts, rubric, schemas, tools

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

MODEL = "claude-haiku-5-5"  # 이 API 키로는 항상 하이쿠를 쓴다
VERSIONS = {task: list(vs) for task, vs in prompts.VERSIONS.items()}
DEFAULT = dict(prompts.DEFAULT)
SCHEMAS = {"cls": schemas.CLASSIFY, "ext": schemas.EXTRACT, "inv": schemas.INVESTIGATE, "score": schemas.SCORE}
MAX_TOOL_ROUNDS = 6

_client = None
_client_lock = threading.Lock()


def get_client():
    global _client
    with _client_lock:
        if _client is None:
            _client = anthropic.Anthropic(api_key=os.environ["CLAUDE_API_KEY"], max_retries=3, timeout=120.0)
        return _client


@dataclass
class TaskResult:
    output: dict | None
    usage: dict
    latency: float
    stop_reason: str
    raw_text: str
    error: str | None
    thinking: str = ""
    meta: dict = field(default_factory=dict)


def config(task, version=None):
    version = version or DEFAULT[task]
    try:
        return version, prompts.VERSIONS[task][version]
    except KeyError:
        raise ValueError(f"알 수 없는 버전: {task} {version} (가능: {', '.join(VERSIONS[task])})") from None


def fingerprint(task, version=None):
    version, cfg = config(task, version)
    blob = json.dumps({"model": MODEL, "system": cfg["system"], "schema": SCHEMAS[task],
                       "tools": schemas.TOOLS if task == "inv" else None,
                       "params": {k: cfg[k] for k in ("thinking", "effort", "max_tokens", "first_tool_choice") if k in cfg}},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


def _zero_usage():
    return {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}


def _add_usage(total, resp):
    u = resp.usage
    total["input"] += u.input_tokens or 0
    total["output"] += u.output_tokens or 0
    total["cache_read"] += getattr(u, "cache_read_input_tokens", 0) or 0
    total["cache_write"] += getattr(u, "cache_creation_input_tokens", 0) or 0


def _request(task, cfg, messages, tool_defs=None, tool_choice="auto"):
    """한 번의 Messages API 호출. 반환: (response, 걸린 시간)"""
    out_cfg = {"format": {"type": "json_schema", "schema": SCHEMAS[task]}}
    if cfg.get("effort"):
        out_cfg["effort"] = cfg["effort"]
    kwargs = {
        "model": MODEL,
        "max_tokens": cfg["max_tokens"],
        "system": [{"type": "text", "text": cfg["system"], "cache_control": {"type": "ephemeral"}}],
        "messages": messages,
        "output_config": out_cfg,
        "thinking": ({"type": "adaptive", "display": "summarized"} if cfg["thinking"] == "adaptive"
                     else {"type": "disabled"}),
    }
    if tool_defs:
        kwargs["tools"] = tool_defs
        kwargs["tool_choice"] = {"type": tool_choice}
    t0 = time.time()
    resp = get_client().messages.create(**kwargs)
    return resp, time.time() - t0


def _text(resp):
    return "".join(b.text for b in resp.content if b.type == "text")


def _thinking(resp):
    return "\n\n".join(b.thinking for b in resp.content if b.type == "thinking" and b.thinking)


def _finish(resp, usage, latency, meta=None, thinking=""):
    """마지막 응답을 TaskResult로. 거절, 잘림, JSON 파싱 실패는 error로 남긴다."""
    raw = _text(resp)
    thinking = (thinking + "\n\n" + _thinking(resp)).strip()
    if resp.stop_reason == "refusal":
        detail = getattr(resp, "stop_details", None)
        return TaskResult(None, usage, latency, "refusal", raw, f"거절(refusal): {detail}", thinking, meta or {})
    if resp.stop_reason == "max_tokens":
        return TaskResult(None, usage, latency, "max_tokens", raw, "max_tokens에서 잘림", thinking, meta or {})
    try:
        out = json.loads(raw)
    except json.JSONDecodeError as e:
        return TaskResult(None, usage, latency, resp.stop_reason, raw, f"JSON 파싱 실패: {e}", thinking, meta or {})
    return TaskResult(out, usage, latency, resp.stop_reason, raw, None, thinking, meta or {})


def _error(e, usage=None, latency=0.0, meta=None):
    msg = f"{type(e).__name__}: {e}".replace("\n", " ")
    key = os.environ.get("CLAUDE_API_KEY")
    if key:
        msg = msg.replace(key, "***")
    return TaskResult(None, usage or _zero_usage(), latency, "error", "", msg[:300], "", meta or {})


def _single(task, version, user_text):
    version, cfg = config(task, version)
    usage = _zero_usage()
    try:
        resp, latency = _request(task, cfg, [{"role": "user", "content": user_text}])
    except anthropic.APIError as e:
        return _error(e)
    _add_usage(usage, resp)
    return _finish(resp, usage, latency, {"version": version})


# ---------------------------------------------------------------------------
# user 메시지 템플릿 (마크다운). 바뀌는 값은 전부 여기에만 들어간다.
# ---------------------------------------------------------------------------
def classify_message(report):
    return f"## 신고문\n{report}\n\n## 요청\n위 신고문의 신고 유형을 분류하세요."


def _targets_line(extraction):
    items = []
    for t in (extraction or {}).get("targets") or []:
        nick, desc = t.get("nickname"), t.get("description")
        if nick and desc:
            items.append(f"{nick} ({desc})")
        else:
            items.append(nick or f"닉네임 없음: {desc}")
    return ", ".join(items) if items else "없음"


def _extraction_md(extraction):
    extraction = extraction or {}
    content = extraction.get("content") or {}
    claims = content.get("claims") or []
    lines = [f"- 게임 ID: {extraction.get('game_id') or '없음'}",
             f"- 신고 대상: {_targets_line(extraction)}",
             f"- 신고 내용: {content.get('summary') or '없음'}",
             "- 주장:" + ("" if claims else " 없음")]
    lines += [f"  - {c}" for c in claims]
    return "\n".join(lines)


def extract_message(report, category):
    return f"## 신고문\n{report}\n\n## 1단계 분류 결과\n- 유형: {category}\n\n## 요청\n위 신고문에서 게임 ID, 신고 대상, 신고 내용을 추출하세요."


def investigate_message(report, category, extraction, reporter_nick):
    return (f"## 신고자\n{reporter_nick}\n\n## 신고문\n{report}\n\n## 분류 결과\n- 유형: {category}\n\n"
            f"## 추출 결과\n{_extraction_md(extraction)}\n\n## 요청\n도구로 이 신고의 게임과 대상을 특정하세요.")


def _resolution_md(resolution):
    resolution = resolution or {}
    gid, src = resolution.get("game_id"), resolution.get("game_id_source")
    game = {"신고문": f"{gid} (신고문의 게임 번호를 DB에서 확인)", "조회": f"{gid} (신고문에 번호가 없거나 틀려 조회로 특정)"}.get(src, "특정 불가")
    tg = [f"{t['nickname']} ({'신고문 닉네임 확인' if t.get('source') == '신고문' else '조회로 특정'})"
          for t in resolution.get("targets") or []]
    lines = [f"- 게임 특정: {game if gid else '특정 불가'}", f"- 대상 특정: {', '.join(tg) if tg else '특정 불가'}"]
    if resolution.get("unresolved"):
        lines.append(f"- 특정하지 못한 대상: {', '.join(resolution['unresolved'])}")
    return "\n".join(lines)


def score_message(case, bundle_md):
    # Context 배치: 긴 사실 자료를 먼저, 신고자 주장과 지시를 뒤에 둔다.
    return (f"# 조회 사실 (DB 기록)\n{bundle_md}\n\n"
            f"# 신고 정보\n## 신고문\n{case['report']}\n\n## 분류 결과\n- 유형: {case['category']}\n\n"
            f"## 추출 결과 (신고자의 주장)\n{_extraction_md(case['extraction'])}\n\n"
            f"## 조회 결과\n{_resolution_md(case['resolution'])}\n\n"
            "# 요청\n위 신고를 루브릭에 따라 채점하세요.")


# ---------------------------------------------------------------------------
# 태스크
# ---------------------------------------------------------------------------
def classify(report, *, version=None):
    r = _single("cls", version, classify_message(report))
    if r.output and r.output.get("category") not in rubric.CATEGORIES:
        r.error, r.output = f"알 수 없는 유형: {r.output.get('category')}", None
    return r


def extract(report, category, *, version=None):
    r = _single("ext", version, extract_message(report, category))
    if r.output:
        r.output["game_id"] = rubric.normalize_game_id(r.output.get("game_id"))
        r.meta["missing"] = rubric.missing_fields(r.output)
    return r


def _strip_cache_marks(messages):
    for m in messages:
        if isinstance(m["content"], list):
            for b in m["content"]:
                if isinstance(b, dict):
                    b.pop("cache_control", None)


def investigate(report, category, extraction, reporter_account, *, version=None, db=None, on_tool=None):
    """Function calling 루프. 도구 결과를 tool_result로 돌려주고 모델이 끝낼 때까지 반복한다."""
    version, cfg = config("inv", version)
    db = db or facts.load_db()
    reporter = db["accounts"][str(reporter_account)]["nickname"]
    messages = [{"role": "user", "content": [
        {"type": "text", "text": investigate_message(report, category, extraction, reporter)}]}]
    usage, latency, thinking = _zero_usage(), 0.0, ""
    meta = {"version": version, "tool_calls": [], "rounds": 0, "reporter": reporter}
    try:
        for rnd in range(MAX_TOOL_ROUNDS):
            # 첫 라운드에 도구 사용을 강제할 수 있다(버전 파라미터). 이후는 auto.
            choice = cfg.get("first_tool_choice", "auto") if rnd == 0 else "auto"
            resp, dt = _request("inv", cfg, messages, tool_defs=schemas.TOOLS, tool_choice=choice)
            latency += dt
            meta["rounds"] += 1
            _add_usage(usage, resp)
            if resp.stop_reason != "tool_use":
                return _finish(resp, usage, latency, meta, thinking)
            thinking = (thinking + "\n\n" + _thinking(resp)).strip()
            # thinking 블록까지 포함한 응답 전체를 그대로 다시 넣는다
            messages.append({"role": "assistant", "content": resp.content})
            results = []
            for b in resp.content:
                if b.type != "tool_use":
                    continue
                out, is_err = tools.execute(reporter, b.name, b.input, db=db)
                call = {"name": b.name, "input": b.input, "is_error": is_err, "output": json.loads(out)}
                meta["tool_calls"].append(call)
                if on_tool:
                    on_tool(call)
                results.append({"type": "tool_result", "tool_use_id": b.id, "content": out, "is_error": is_err})
            # 롤링 캐시 breakpoint: 이전 표시는 지우고 마지막 tool_result에만 둔다(system 1개 + 여기 1개)
            _strip_cache_marks(messages)
            results[-1]["cache_control"] = {"type": "ephemeral"}
            messages.append({"role": "user", "content": results})
        return TaskResult(None, usage, latency, "tool_use", "", f"도구 호출이 {MAX_TOOL_ROUNDS}회를 넘김", thinking, meta)
    except anthropic.APIError as e:
        return _error(e, usage, latency, meta)


def _clean_resolution(resolution, db):
    """조회 결과를 DB와 맞춰 정리한다. 없는 게임/참가자가 아닌 닉네임은 버리고 unresolved로 옮긴다."""
    res = {"game_id": None, "game_id_source": "특정 불가", "targets": [], "unresolved": [], "note": ""}
    res.update({k: resolution.get(k) for k in res if k in (resolution or {})})
    res["game_id"] = rubric.normalize_game_id(res.get("game_id"))
    match = db["matches"].get(res["game_id"]) if res["game_id"] else None
    if match is None:
        res["unresolved"] = list(res.get("unresolved") or []) + [t["nickname"] for t in res.get("targets") or []]
        res.update(game_id=None, game_id_source="특정 불가", targets=[])
        return res
    roster = {facts.norm_nick(p["nickname"]): p["nickname"] for p in match["participants"]}
    kept = []
    for t in res.get("targets") or []:
        real = roster.get(facts.norm_nick(t.get("nickname")))
        if real and real not in [k["nickname"] for k in kept]:
            kept.append({"nickname": real, "source": t.get("source") if t.get("source") in rubric.TARGET_SOURCES else "조회"})
        elif not real:
            res["unresolved"].append(t.get("nickname"))
    res["targets"] = kept
    return res


def score_case(case, *, version=None, db=None, reporter=None):
    """채점. case = {report, category, extraction, resolution}. 사실 묶음은 코드가 DB에서 만든다."""
    db = db or facts.load_db()
    if reporter is None and case.get("reporter_account"):
        reporter = (db["accounts"].get(str(case["reporter_account"])) or {}).get("nickname")
    resolution = _clean_resolution(case["resolution"], db)
    bundle = facts.build_bundle(db, case["category"], resolution, reporter)
    r = _single("score", version, score_message({**case, "resolution": resolution}, bundle["markdown"]))
    r.meta.update(facts_md=bundle["markdown"], facts=bundle["data"], resolution=resolution)
    if r.output:
        h = rubric.history_score(facts.histories_for(db, [t["nickname"] for t in resolution["targets"]]))
        judged = {"specificity": r.output["specificity"]["score"],
                  "corroboration": r.output["corroboration"]["verdict"],
                  "severity": r.output["severity"]["score"]}
        r.meta["derived"] = rubric.derive(case["category"], resolution, judged, h)
    return r
