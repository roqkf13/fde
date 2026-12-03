"""판정·추출 단계의 JSON Schema (Structured Outputs). 라벨 값은 K-HATERS 2.0 데이터 그대로 쓴다."""

LABELS = ["normal", "offensive", "L1_hate", "L2_hate"]
TARGETS = ["individual", "political", "region_race", "gender", "age", "disabled", "religion", "job", "others"]

_STRINGS = {"type": "array", "items": {"type": "string"}}

JUDGE = {
    "type": "object",
    "properties": {
        "basis": {"type": "string"},  # 근거를 결론보다 먼저 쓰게 한다
        "label": {"type": "string", "enum": LABELS},
    },
    "required": ["basis", "label"],
    "additionalProperties": False,
}

EXTRACT = {
    "type": "object",
    "properties": {
        "targets": {"type": "array", "items": {"type": "string", "enum": TARGETS}},
        "offensive_spans": dict(_STRINGS),
        "target_spans": dict(_STRINGS),
    },
    "required": ["targets", "offensive_spans", "target_spans"],
    "additionalProperties": False,
}
