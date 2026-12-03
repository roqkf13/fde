"""LLM 태스크 2개 (판정, 추출). 평가 스크립트(evals/hatejudge/)가 이 함수를 부른다.

호출 방식은 게임 쪽 gamesvc/tasks.py 와 같지만, 그 모듈을 import 하지 않고 따로 둔다(hatejudge/DESIGN.md §7).
- system: 정적 프롬프트 한 블록 + cache_control
- user: 마크다운 템플릿. 댓글을 앞에, 지시를 맨 뒤에 둔다.
- output_config.format: JSON Schema (Structured Outputs)
- stop_reason 이 refusal / max_tokens 이거나 JSON 이 아니면 결과를 쓰지 않고 오류로 돌려준다.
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

from . import prompts, schemas

load_dotenv(Path(__file__).resolve().parent.parent / ".env")

MODEL = "claude-haiku-5-5"  # 이 API 키로는 항상 하이쿠를 쓴다
VERSIONS = {task: list(vs) for task, vs in prompts.VERSIONS.items()}
DEFAULT = dict(prompts.DEFAULT)
SCHEMAS = {"judge": schemas.JUDGE, "ext": schemas.EXTRACT}

_client = None
_client_lock = threading.Lock()


def get_client():
    """기본은 .env 의 CLAUDE_API_KEY. HATEJUDGE_AUTH=profile 이면 키를 넘기지 않아 SDK 기본 자격 증명 순서
    (ANTHROPIC_API_KEY -> ANTHROPIC_AUTH_TOKEN -> `ant auth login` 프로필)를 쓴다. 2026-11-26 키가 401 로 막혀 추가했다."""
    global _client
    with _client_lock:
        if _client is None:
            kwargs = {"max_retries": 3, "timeout": 120.0}
            if os.environ.get("HATEJUDGE_AUTH") == "profile":
                _client = anthropic.Anthropic(**kwargs)
            else:
                _client = anthropic.Anthropic(api_key=os.environ["CLAUDE_API_KEY"], **kwargs)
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
                       "params": {k: cfg[k] for k in ("thinking", "effort", "max_tokens")}},
                      ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(blob.encode()).hexdigest()[:12]


# ---------------------------------------------------------------------------
# user 메시지 템플릿 (마크다운). 바뀌는 값은 전부 여기에만 들어간다.
# ---------------------------------------------------------------------------
def judge_message(text):
    return f"## 댓글\n{text}\n\n## 요청\n위 댓글을 네 등급 중 하나로 판정하세요."


def extract_message(text, label):
    return (f"## 댓글\n{text}\n\n## 판정 결과\n{label}\n\n"
            f"## 요청\n위 댓글에서 공격 대상 유형과 근거 구간을 추출하세요.")


# ---------------------------------------------------------------------------
# 호출
# ---------------------------------------------------------------------------
def _usage(resp):
    u = resp.usage
    return {"input": u.input_tokens or 0, "output": u.output_tokens or 0,
            "cache_read": getattr(u, "cache_read_input_tokens", 0) or 0,
            "cache_write": getattr(u, "cache_creation_input_tokens", 0) or 0}


def _text(resp):
    return "".join(b.text for b in resp.content if b.type == "text")


def _thinking(resp):
    return "\n\n".join(b.thinking for b in resp.content if b.type == "thinking" and getattr(b, "thinking", ""))


def _error(e, latency=0.0, meta=None):
    msg = f"{type(e).__name__}: {e}".replace("\n", " ")
    key = os.environ.get("CLAUDE_API_KEY")
    if key:
        msg = msg.replace(key, "***")
    usage = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0}
    return TaskResult(None, usage, latency, "error", "", msg[:300], "", meta or {})


def _call(task, version, user_text):
    version, cfg = config(task, version)
    meta = {"version": version}
    out_cfg = {"format": {"type": "json_schema", "schema": SCHEMAS[task]}}
    if cfg.get("effort"):
        out_cfg["effort"] = cfg["effort"]
    kwargs = {
        "model": MODEL,
        "max_tokens": cfg["max_tokens"],
        "system": [{"type": "text", "text": cfg["system"], "cache_control": {"type": "ephemeral"}}],
        "messages": [{"role": "user", "content": user_text}],
        "output_config": out_cfg,
        "thinking": ({"type": "adaptive", "display": "summarized"} if cfg["thinking"] == "adaptive"
                     else {"type": "disabled"}),
    }
    t0 = time.time()
    try:
        resp = get_client().messages.create(**kwargs)
    except anthropic.APIError as e:
        return _error(e, time.time() - t0, meta)
    latency = time.time() - t0
    usage, raw, thinking = _usage(resp), _text(resp), _thinking(resp)
    if resp.stop_reason == "refusal":
        detail = getattr(resp, "stop_details", None)
        return TaskResult(None, usage, latency, "refusal", raw, f"거절(refusal): {detail}", thinking, meta)
    if resp.stop_reason == "max_tokens":
        return TaskResult(None, usage, latency, "max_tokens", raw, "max_tokens에서 잘림", thinking, meta)
    try:
        out = json.loads(raw)
    except json.JSONDecodeError as e:
        return TaskResult(None, usage, latency, resp.stop_reason, raw, f"JSON 파싱 실패: {e}", thinking, meta)
    return TaskResult(out, usage, latency, resp.stop_reason, raw, None, thinking, meta)


def judge(text, version=None):
    """댓글을 normal / offensive / L1_hate / L2_hate 중 하나로 판정한다. 출력 {basis, label}."""
    return _call("judge", version, judge_message(text))


def extract(text, label, version=None):
    """판정된 댓글에서 대상 유형과 근거 구간을 뽑는다. 출력 {targets, offensive_spans, target_spans}."""
    return _call("ext", version, extract_message(text, label))
