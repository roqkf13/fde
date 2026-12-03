"""사용자별 로컬 JSON DB와 function calling 도구.

도구는 항상 로그인한 사용자의 DB(data/users/<id>.json)만 읽는다.
user_id는 모델이 넘기는 인자가 아니라 서버가 세션에서 꺼내 주입한다.
"""
import json
import re
from pathlib import Path

USERS_DIR = Path(__file__).resolve().parent.parent / "data" / "users"
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}$")


def valid_user_id(user_id):
    return bool(_ID_RE.match(user_id or ""))


def user_db_path(user_id):
    if not valid_user_id(user_id):
        raise ValueError("잘못된 사용자 ID입니다.")
    return USERS_DIR / f"{user_id}.json"


def user_exists(user_id):
    return valid_user_id(user_id) and user_db_path(user_id).is_file()


def load_user_db(user_id):
    with open(user_db_path(user_id), encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------------------
# 도구 정의 (Messages API tools 형식). 프롬프트 캐시를 위해 바이트가 변하지 않는 상수로 둔다.
# ---------------------------------------------------------------------------
TOOLS = [
    {
        "name": "get_asset_status",
        "description": (
            "자산번호로 로그인한 사용자의 자산 DB에서 자산의 기본 정보(종류, 모델, OS, 담당 부서, 보증 만료일)와 "
            "현재 상태(정상, 점검 필요, 수리 접수, 교체 예정 등)와 상태 비고를 조회합니다. "
            "문의에서 자산번호가 확인된 경우에만 호출하세요. "
            "로그인한 사용자의 자산이 아니거나 DB에 없는 자산번호이면 found가 false로 돌아옵니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "asset_id": {
                    "type": "string",
                    "description": "문의에 적힌 자산번호 또는 장비 식별 코드. 예: NB-0392, PRN-0301",
                }
            },
            "required": ["asset_id"],
            "additionalProperties": False,
        },
    },
    {
        "name": "get_known_incidents",
        "description": (
            "자산번호로 그 자산에 영향을 주는 알려진 장애 목록을 조회합니다. "
            "각 장애의 ID, 제목, 진행 상태(진행 중, 모니터링, 해결됨), 심각도, 시작일, 임시 조치, 해결 예정 일정, "
            "영향 받는 자산 수를 돌려줍니다. 문의에서 자산번호가 확인된 경우에만 호출하세요. "
            "로그인한 사용자의 자산이 아니거나 DB에 없는 자산번호이면 asset_found가 false이고 장애 목록은 비어 있습니다."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "asset_id": {
                    "type": "string",
                    "description": "문의에 적힌 자산번호 또는 장비 식별 코드. 예: NB-0392, PRN-0301",
                }
            },
            "required": ["asset_id"],
            "additionalProperties": False,
        },
    },
]


def _find_asset(db, asset_id):
    key = str(asset_id).strip().upper()
    return next((a for a in db["assets"] if a["asset_id"].upper() == key), None)


def get_asset_status(db, asset_id):
    asset = _find_asset(db, asset_id)
    if asset is None:
        return {"found": False, "asset_id": asset_id,
                "message": "로그인한 사용자의 자산 목록에서 해당 자산번호를 찾을 수 없습니다."}
    return {"found": True, "asset": asset}


def get_known_incidents(db, asset_id):
    asset = _find_asset(db, asset_id)
    if asset is None:
        return {"asset_found": False, "asset_id": asset_id, "incidents": [],
                "message": "로그인한 사용자의 자산 목록에 없는 자산번호라 알려진 장애를 조회하지 못했습니다."}
    key = asset["asset_id"].upper()
    incidents = []
    for inc in db["incidents"]:
        if key in (a.upper() for a in inc["affected_assets"]):
            item = {k: v for k, v in inc.items() if k != "affected_assets"}
            item["affected_asset_count"] = len(inc["affected_assets"])
            incidents.append(item)
    return {"asset_found": True, "asset_id": asset["asset_id"], "incident_count": len(incidents), "incidents": incidents}


_FUNCS = {"get_asset_status": get_asset_status, "get_known_incidents": get_known_incidents}


def execute_tool(user_id, name, tool_input):
    """모델이 요청한 도구를 실행하고 (결과 문자열, 오류 여부)를 돌려준다. DB는 user_id의 것만 연다."""
    func = _FUNCS.get(name)
    if func is None:
        return f"알 수 없는 도구입니다: {name}", True
    try:
        db = load_user_db(user_id)
        return json.dumps(func(db, **tool_input), ensure_ascii=False, separators=(",", ":")), False
    except Exception as e:
        return f"도구 실행 중 오류가 발생했습니다: {e}", True
