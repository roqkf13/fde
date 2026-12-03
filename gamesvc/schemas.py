"""각 단계의 Structured Output(JSON Schema)과 조회 도구 정의.

스키마는 property 순서를 일부러 정했다. 근거(basis)를 먼저 쓰고 결론(category, score)을 뒤에 쓰게 해서
결론이 근거를 따라가도록 만든다. 모든 object는 additionalProperties: false (Structured Outputs 필수 조건).
"""
from .rubric import CATEGORIES, GAME_SOURCES, TARGET_SOURCES, VERDICTS

NULLABLE_STR = {"anyOf": [{"type": "string"}, {"type": "null"}]}

CLASSIFY = {
    "type": "object",
    "properties": {
        "basis": {"type": "string", "description": "신고문에서 인용한 표현과 그 유형으로 본 이유 한두 문장"},
        "category": {"type": "string", "enum": CATEGORIES},
    },
    "required": ["basis", "category"],
    "additionalProperties": False,
}

EXTRACT = {
    "type": "object",
    "properties": {
        "game_id": {**NULLABLE_STR, "description": "G- + 숫자 6자리로 정규화한 게임 번호. 원문에 없으면 null"},
        "targets": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nickname": {**NULLABLE_STR, "description": "원문 표기 그대로의 닉네임. 없으면 null"},
                    "description": {**NULLABLE_STR, "description": "역할·영웅·팀 등 원문의 지목 표현. 없으면 null"},
                },
                "required": ["nickname", "description"],
                "additionalProperties": False,
            },
        },
        "content": {
            "type": "object",
            "properties": {
                "summary": {**NULLABLE_STR, "description": "신고 행위 한두 문장 요약. 행위 서술이 없으면 null"},
                "claims": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["summary", "claims"],
            "additionalProperties": False,
        },
    },
    "required": ["game_id", "targets", "content"],
    "additionalProperties": False,
}

INVESTIGATE = {
    "type": "object",
    "properties": {
        "note": {"type": "string", "description": "어떤 조회로 무엇을 확인했는지 한두 문장"},
        "game_id": NULLABLE_STR,
        "game_id_source": {"type": "string", "enum": GAME_SOURCES},
        "targets": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "nickname": {"type": "string", "description": "DB에 있는 참가자 닉네임 그대로"},
                    "source": {"type": "string", "enum": TARGET_SOURCES},
                },
                "required": ["nickname", "source"],
                "additionalProperties": False,
            },
        },
        "unresolved": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["note", "game_id", "game_id_source", "targets", "unresolved"],
    "additionalProperties": False,
}


def _judged(enum_values, key="score"):
    return {
        "type": "object",
        "properties": {
            "basis": {"type": "string"},
            key: {"type": "integer" if key == "score" else "string", "enum": enum_values},
        },
        "required": ["basis", key],
        "additionalProperties": False,
    }


SCORE = {
    "type": "object",
    "properties": {
        "specificity": _judged([0, 1, 2]),
        "corroboration": _judged(VERDICTS, key="verdict"),
        "severity": _judged([0, 1, 2, 3]),
        "supplement_requests": {"type": "array", "items": {"type": "string"}},
        "review_note": {"type": "string"},
    },
    "required": ["specificity", "corroboration", "severity", "supplement_requests", "review_note"],
    "additionalProperties": False,
}


# ---------------------------------------------------------------------------
# 조회 도구 (Function calling). 신고자 계정은 서버가 주입하므로 입력에 없다.
# ---------------------------------------------------------------------------
TOOLS = [
    {
        "name": "list_recent_matches",
        "description": (
            "신고자가 참가한 최근 게임 목록을 최신순으로 돌려준다. 각 게임의 번호, 시작 시각, 모드, 길이, "
            "신고자의 팀·역할·영웅, 승패, 참가자 10명의 닉네임·팀·역할·영웅이 들어 있다. "
            "신고문에 게임 번호가 없거나 DB에 없는 번호일 때, '방금 판', '어제 밤' 같은 표현으로 게임을 찾을 때 쓴다."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"limit": {"type": "integer", "description": "가져올 게임 수 (1에서 10)"}},
            "required": ["limit"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_match",
        "description": (
            "게임 번호로 게임 기록을 조회한다. 게임 요약, 참가자 표(닉네임, 팀, 역할, 영웅, KDA, 잠수 시간, 접속 끊김), "
            "타임라인 이벤트를 돌려준다. 번호가 DB에 없으면 오류와 함께 비슷한 번호 후보를 준다. "
            "신고자가 참가하지 않은 게임은 조회할 수 없다. 대상 닉네임이 참가자인지, 역할·영웅 묘사가 누구인지 확인할 때 쓴다."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {"game_id": {"type": "string", "description": "예: G-482019"}},
            "required": ["game_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_chat_log",
        "description": (
            "게임의 채팅 기록(시각, 닉네임, 팀/전체, 내용)을 조회한다. nickname을 주면 그 사람의 발언만, null이면 전체를 준다. "
            "음성 채팅은 기록되지 않는다. 닉네임 없이 '욕한 사람', '채팅으로 도발한 상대'처럼 발언으로 대상을 지목했을 때 쓴다."
        ),
        "strict": True,
        "input_schema": {
            "type": "object",
            "properties": {
                "game_id": {"type": "string"},
                "nickname": NULLABLE_STR,
            },
            "required": ["game_id", "nickname"],
            "additionalProperties": False,
        },
    },
]
