"""hatejudge 평가 테스트용 가짜 TaskResult 와 기록기 (API 호출 없음, hatejudge.tasks 를 쓰지 않음)."""

import json
from dataclasses import dataclass, field
from datetime import datetime

MODEL = "claude-haiku-5-5"
FIXED_NOW = datetime(2026, 11, 26, 9, 0, 0)
VERSIONS = {"judge": ["v1", "v2"], "ext": ["v1"]}
USAGE = {"input": 100, "output": 20, "cache_read": 10, "cache_write": 5}  # 응답 하나당 토큰


@dataclass
class FakeResult:
    """hatejudge.tasks.TaskResult 와 같은 필드."""
    output: dict | None
    usage: dict
    latency: float
    stop_reason: str
    raw_text: str
    error: str | None
    thinking: str = ""
    meta: dict = field(default_factory=dict)


def ok(output, latency=0.5):
    return FakeResult(output=output, usage=dict(USAGE), latency=latency, stop_reason="end_turn",
                      raw_text=json.dumps(output, ensure_ascii=False), error=None)


def failed(error, stop_reason="refusal", raw_text="원문 응답"):
    return FakeResult(output=None, usage=dict(USAGE), latency=0.25, stop_reason=stop_reason,
                      raw_text=raw_text, error=error)


class Recorder:
    """(text, *args, version=None) 를 받아 responses[text] 를 돌려주거나(예외면 던진다) 호출을 남긴다."""

    def __init__(self, responses):
        self.responses = responses
        self.calls = []

    def __call__(self, text, *args, version=None):
        self.calls.append((text, args, version))
        res = self.responses[text]
        if isinstance(res, Exception):
            raise res
        return res
