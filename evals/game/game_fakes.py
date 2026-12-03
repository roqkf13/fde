"""게임 평가 테스트용 가짜 TaskResult, 작은 DB, 실행 도우미 (API 호출 없음, gamesvc.tasks 를 쓰지 않음)."""

import contextlib
import csv
import hashlib
import io
import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

MODEL = "claude-haiku-5-5"
FIXED_NOW = datetime(2026, 11, 24, 9, 30, 0)
VERSIONS = {"cls": ["v1", "v2"], "ext": ["v1"], "inv": ["v1"], "score": ["v1", "v2"]}
USAGE = {"input": 100, "output": 20, "cache_read": 10, "cache_write": 5}  # 응답 하나당 토큰


@dataclass
class FakeResult:
    """gamesvc.tasks.TaskResult 와 같은 필드."""
    output: dict | None
    usage: dict
    latency: float
    stop_reason: str
    raw_text: str
    error: str | None
    thinking: str = ""
    meta: dict = field(default_factory=dict)


def ok(output, meta=None, latency=0.5):
    return FakeResult(output=output, usage=dict(USAGE), latency=latency, stop_reason="end_turn",
                      raw_text=json.dumps(output, ensure_ascii=False), error=None, meta=meta or {})


def failed(error, raw_text="원문 응답", meta=None, output=None):
    return FakeResult(output=output, usage=dict(USAGE), latency=0.25, stop_reason="refusal",
                      raw_text=raw_text, error=error, meta=meta or {})


def fake_fingerprint(task, version):
    return hashlib.sha256(f"{task}:{version}".encode()).hexdigest()[:12]


class Recorder:
    """호출을 기록하는 가짜 태스크 함수. responses: 신고문(report) -> FakeResult 또는 예외 인스턴스."""

    def __init__(self, responses, key=lambda *a, **k: a[0]):
        self.responses = responses
        self.key = key
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append((args, kwargs))
        res = self.responses[self.key(*args, **kwargs)]
        if isinstance(res, Exception):
            raise res
        return res


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def read_jsonl(path):
    with open(path, encoding="utf-8") as f:
        return [json.loads(line) for line in f if line.strip()]


def run_main(module, argv, **kwargs):
    """module.main(argv, **kwargs) 를 stdout/stderr 를 잡은 채 실행한다. 반환: (종료 코드, stdout)."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(io.StringIO()):
        code = module.main(argv, **kwargs)
    return code, out.getvalue()


def _p(nick, team="블루", role="미드"):
    return {"nickname": nick, "team": team, "role": role, "hero": "서리마녀"}


# 기준일 2026-11-24 기준 누적 이력 H:
#   악당 2 (54일 전 제재), 보통이 1 (54일 전 경고 신고), 깨끗 0, 기각맨 0 (기각만 3건), Big Boss 2 (14일 전 검토중 3건)
DB = {
    "meta": {"game": "크로노 아레나", "today": "2026-11-24"},
    "accounts": {"1": {"nickname": "새벽별빛", "role": "reporter"},
                 "2": {"nickname": "고구마전사", "role": "reporter"}},
    "players": {
        "악당": {"nickname": "악당", "reports_received": [],
               "sanctions": [{"date": "2026-10-01", "action": "채팅 제한 3일", "reason": "욕설·비하"}]},
        "보통이": {"nickname": "보통이", "sanctions": [],
                "reports_received": [{"date": "2026-10-01", "type": "고의 트롤", "game_id": "G-100001",
                                      "result": "경고"}]},
        "깨끗": {"nickname": "깨끗", "reports_received": [], "sanctions": []},
        "기각맨": {"nickname": "기각맨", "sanctions": [],
                "reports_received": [{"date": "2026-11-20", "type": "기타", "game_id": "G-100002",
                                      "result": "기각"}] * 3},
        "Big Boss": {"nickname": "Big Boss", "sanctions": [],
                     "reports_received": [{"date": "2026-11-10", "type": "고의 트롤", "game_id": "G-100001",
                                           "result": "검토중"}] * 3},
        "새벽별빛": {"nickname": "새벽별빛", "reports_received": [], "sanctions": []},
    },
    "matches": {
        "G-100001": {"game_id": "G-100001",
                     "participants": [_p("악당"), _p("보통이"), _p("깨끗"), _p("새벽별빛"), _p("Big Boss")]},
        "G-100002": {"game_id": "G-100002", "participants": [_p("기각맨"), _p("깨끗"), _p("새벽별빛")]},
    },
}
