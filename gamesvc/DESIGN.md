# 게임 신고 검토 서비스 설계 (크로노 아레나)

유저 신고를 LLM으로 분류·추출·채점해 운영자의 검토 순서를 정하는 서비스. 게임은 가상의 5대5 MOBA "크로노 아레나"다.
이 문서는 서비스 코드, 데이터셋, 평가 스크립트가 함께 따르는 기준이다.

## 1. 흐름

```
신고 접수(신고자 로그인 후 자유 텍스트)
  -> [1] 분류      LLM, Structured Output      신고 유형 7종
  -> [2] 추출      LLM, Structured Output      게임 ID, 신고 대상, 신고 내용
  -> [3] 조회      LLM + Function calling      게임과 대상을 DB에서 특정 (도구 3개)
  -> [4] 사실 묶음  코드                        특정된 게임/대상으로 DB 사실을 모으고 유형에 맞게 선별
  -> [5] 채점      LLM, Structured Output      행위 구체성, 기록 대조, 심각도
  -> [6] 집계      코드                        증거 완성도(0-8), 검토 우선순위(0-7), 등급, 보완 필요 여부
검토 페이지: 신고자 주장 | DB 조회 사실 | AI 판단 을 구분해 표시, 우선순위 순으로 정렬
```

원칙: 판단이 필요한 것만 LLM이 하고, 구조화된 데이터에서 규칙으로 정해지는 값(게임 특정, 대상 특정, 누적 이력, 합계, 등급)은 코드가 계산한다.

## 2. 도메인 상수

- 게임 ID: `G-` + 숫자 6자리 (예: `G-482019`). 평가 데이터와 DB는 `G-100000`부터 `G-899999`까지만 쓴다. `G-9xxxxx`는 프롬프트 예시 전용.
- 역할: 탑, 정글, 미드, 원딜, 서포터. 팀: 블루, 레드. 모드: 랭크, 일반.
- 영웅(15): 강철수호자, 서리마녀, 그림자추적자, 화염술사, 바람검객, 대지거인, 독안개약사, 번개창병, 달빛사수, 빛의성기사, 폭풍주술사, 모래전갈, 철갑포수, 숲의정령, 핏빛광전사
- 오늘 날짜(DB 기준일): 2026-11-24
- 프롬프트 예시 전용 닉네임(데이터셋과 DB에서 사용 금지): 푸른늑대, 달토끼, 검은고양이, 철벽수비, 하늘다람쥐, 노을빛, 여우비, 산들바람, 붉은매, 은하수

## 3. 분류 (신고 유형 7종)

| 유형 | 정의 |
|---|---|
| 욕설·비하 | 채팅이나 음성으로 다른 플레이어를 욕하거나 모욕, 비하, 혐오 표현, 성희롱, 가족 모욕(패드립), 현실 위협을 함 |
| 고의 트롤 | 플레이를 계속하면서 일부러 게임을 망침: 고의로 죽기(적 포탑 돌진 반복), 아이템 판매, 아군 방해(길막, 오브젝트 스틸), 고의 패배 유도 |
| 탈주·잠수 | 게임 도중 나가거나 접속을 끊음, 오랫동안 조작하지 않음(기지에 가만히 있음), 시작부터 참여하지 않음 |
| 불법 프로그램 | 핵, 매크로, 스크립트, 자동 조준, 맵핵 등 허용되지 않은 외부 프로그램 사용 의심 |
| 대리 게임 | 계정 주인이 아닌 사람이 플레이함: 대리 랭크, 계정 공유, 계정 거래 |
| 기타 | 위 다섯 유형에 없는 운영정책 위반: 부적절한 닉네임, 버그 악용, 승부 조작·상대팀과 결탁, 사칭, 광고·도배, 현금 거래 유도 |
| 판단 불가 | 신고문에서 위반 행위를 특정할 수 없음: 내용이 없음("신고합니다"), 무슨 행위인지 알 수 없음, 실력·운·매칭 불만처럼 위반이 아닌 내용, 다른 플레이어에 대한 신고가 아닌 문의(내 계정 해킹, 결제, 단순 버그 제보) |

경계 규칙
1. 유형은 신고자가 주장하는 행위로 정한다. 사실 여부는 판단하지 않는다("0/12로 일부러 죽었다"는 사실 확인 전이라도 고의 트롤).
2. 여러 행위가 섞이면 신고자가 주로 문제 삼는 행위(신고 이유로 명시하거나 가장 길고 구체적으로 서술한 것)를 고른다. 비중이 비슷하면 심각도 순서 `불법 프로그램 > 대리 게임 > 욕설·비하 > 고의 트롤 > 탈주·잠수 > 기타`로 고른다.
3. 접속을 끊거나 조작을 멈춘 것은 탈주·잠수, 플레이를 계속하면서 망친 것은 고의 트롤. "일부러 나갔다"도 탈주·잠수.
4. 고의를 주장하지 않고 실력만 탓하면("너무 못해요", "실력 맞는 사람이랑 매칭해 주세요") 판단 불가.
5. 발언 내용이 문제면 욕설·비하, 닉네임 자체가 문제면 기타. 같은 말 반복(도배)이나 광고는 기타, 도배 내용이 욕이면 욕설·비하.
6. 외부 프로그램 의심은 불법 프로그램, 게임 안의 버그를 이용한 것은 기타.
7. "티어에 안 맞게 잘한다, 평소와 다른 사람 같다"는 대리 게임, "벽 너머를 다 본다, 스킬이 다 맞는다"는 불법 프로그램.

출력 스키마: `{"basis": string, "category": enum(7)}` (근거를 먼저 쓰게 property 순서를 둔다)

## 4. 추출

출력 스키마
```json
{
  "game_id": "G-482019 또는 null",
  "targets": [{"nickname": "string 또는 null", "description": "string 또는 null"}],
  "content": {"summary": "string 또는 null", "claims": ["string"]}
}
```
규칙
- game_id: 원문에 게임(매치) 번호가 있을 때만 쓴다. `G-` + 6자리로 정규화한다(`g482019`, `G 482019`, "게임번호 482019" -> `G-482019`). 자릿수가 6이 아니면 원문 표기 그대로 쓴다(조회 단계에서 확인). 번호가 여러 개면 신고 행위가 일어난 게임 하나. 시간 표현만 있으면 null.
- targets: 신고 대상 플레이어만. 피해자, 목격자, 신고자 본인, 칭찬 대상은 넣지 않는다. 닉네임은 원문 표기 그대로(따옴표, 괄호만 제거). 닉네임 없이 역할·영웅·팀으로만 지목하면 nickname null, description에 원문 표현. 닉네임과 묘사가 같이 있으면 둘 다 쓴다. 대상이 전혀 없으면 빈 배열.
- content.summary: 신고 행위를 한두 문장으로, 원문에 있는 내용만. claims: 확인 가능한 개별 주장(행위, 시점, 횟수, 발언 내용). 행위 서술이 없으면 summary null, claims 빈 배열.
- 빠진 항목(`missing`)은 코드가 계산한다: game_id null -> game_id, targets 빈 배열 -> target, summary null -> content.

## 5. 더미 DB (`data/game/game_db.json`, 생성기 `data/game/build_game_db.py`)

```json
{
  "meta": {"game": "크로노 아레나", "today": "2026-11-24",
           "reference": {"skill_hit_rate_avg": 0.38, "skill_hit_rate_top1pct": 0.62,
                         "avg_reaction_ms_avg": 260, "avg_reaction_ms_top1pct": 180}},
  "accounts": {"1": {"nickname": "새벽별빛", "role": "reporter"},
               "2": {"nickname": "고구마전사", "role": "reporter"},
               "3": {"nickname": "민트초코칩", "role": "reporter"},
               "admin": {"nickname": "운영자", "role": "operator"}},
  "players": {
    "<닉네임>": {"nickname": "...", "tier": "골드 2", "level": 87, "created_at": "2024-03-02",
                "main_roles": ["미드", "원딜"], "usual_login": {"region": "서울", "device": "PC-7F21"},
                "season_history": ["실버 1 (2026 시즌 1)"],
                "reports_received": [{"date": "2026-11-02", "type": "욕설·비하", "game_id": "G-...", "result": "제재|경고|기각|검토중"}],
                "sanctions": [{"date": "2026-11-03", "action": "채팅 제한 3일", "reason": "욕설·비하"}]}
  },
  "matches": {
    "G-482019": {
      "game_id": "G-482019", "started_at": "2026-11-23T21:40", "duration": "31:20", "mode": "랭크", "winner": "레드",
      "participants": [{"nickname": "...", "team": "블루", "role": "정글", "hero": "그림자추적자",
                        "kills": 0, "deaths": 12, "assists": 1, "cs": 41, "gold": 5200, "damage": 3100,
                        "afk_sec": 0, "disconnects": [["12:30", "19:10"]],
                        "login": {"region": "서울", "device": "PC-7F21", "new_device": false},
                        "skill_hit_rate": 0.36, "avg_reaction_ms": 255}],
      "timeline": [{"time": "14:05", "nickname": "...", "event": "아이템 판매", "detail": "보유 아이템 전량 판매"}],
      "chat": [{"time": "08:12", "nickname": "...", "scope": "팀", "text": "..."}]
    }
  },
  "samples": {"1": ["신고 예시 문장", "..."], "2": [], "3": []}
}
```
- 모든 매치는 참가자 10명(팀별 5명, 역할 하나씩). 신고 계정(1, 2, 3)의 닉네임은 각자 최근 매치 5개 이상에 참가.
- timeline event 값: 사망, 아이템 판매, 접속 종료, 재접속, 이동 없음, 항복 투표, 기타. 사망은 눈에 띄는 것만 기록(예: "적 포탑 아래 단독 진입").
- 채팅 욕설은 일부 마스킹한 형태로 쓴다(예: "ㅂㅅ", "느금***"). 음성 채팅은 기록되지 않는다.

## 6. 조회 (Function calling)

도구 (모두 `strict: true`, 신고자 계정은 서버가 주입)
- `list_recent_matches(limit)`: 신고자의 최근 매치 목록(시작 시각, 모드, 신고자 영웅, 승패, 참가자 닉네임·역할·영웅)
- `get_match(game_id)`: 매치 요약, 참가자 표, 타임라인. 없는 ID면 오류와 비슷한 ID 후보
- `get_chat_log(game_id, nickname | null)`: 해당 매치 채팅(닉네임 지정 시 그 사람 발언만)

출력 스키마 (resolution)
```json
{"game_id": "G-... 또는 null", "game_id_source": "신고문 | 조회 | 특정 불가",
 "targets": [{"nickname": "...", "source": "신고문 | 조회"}],
 "unresolved": ["특정하지 못한 대상 묘사"], "note": "조회 과정 한 줄 요약"}
```
- 신고문: 신고문의 게임 번호(정규화 후)가 DB에 있고 그대로 맞음 / 신고문의 닉네임이 그 게임 참가자와 같음(공백·대소문자 차이 허용)
- 조회: 신고문에 없거나 틀렸지만 도구 조회로 특정함(최근 매치, 역할·영웅 묘사, 채팅 발언, 닉네임 오타 교정)
- 특정 불가: 후보가 여럿이거나 근거가 없음

## 7. 사실 묶음 (코드, `gamesvc/facts.py`)

특정된 게임과 대상으로 DB에서 사실을 모아 마크다운으로 만든다. 유형별로 넣는 섹션이 다르다(Context 선별).

| 유형 | 참가자 표 열 | 타임라인 | 채팅 | 프로필 |
|---|---|---|---|---|
| 욕설·비하 | 기본 | - | 대상 발언 + 앞뒤 맥락 | - |
| 고의 트롤 | 기본(KDA, CS, 골드, 피해량) | 대상 이벤트 | 대상 발언 | - |
| 탈주·잠수 | 기본 + 잠수·끊김 | 대상 이벤트 | - | - |
| 불법 프로그램 | 기본 + 명중률·반응속도 + 기준값 | - | - | - |
| 대리 게임 | 기본 + 접속 지역·기기 | - | - | 티어, 주 포지션, 평소 접속, 시즌 이력 |
| 기타 | 기본 | 대상 이벤트 | 대상 발언 | 닉네임 |
| 판단 불가 | 기본 | - | - | - |

신고·제재 이력은 LLM에 넣지 않는다(코드가 이력 점수를 계산하고 검토 화면에만 표시).

## 8. 채점 (LLM 루브릭 3항목 + 코드 계산 3항목)

LLM 출력 스키마
```json
{"specificity": {"basis": "...", "score": 0|1|2},
 "corroboration": {"basis": "...", "verdict": "확인됨 | 일부 확인 | 확인 불가 | 기록과 다름"},
 "severity": {"basis": "...", "score": 0|1|2|3},
 "supplement_requests": ["신고자에게 받을 정보"],
 "review_note": "운영자용 한 줄 요약"}
```

LLM 루브릭
- 행위 구체성 E3 (신고문 기준): 2 = 행위가 구체적이고 확인 가능한 세부 정보(시점·시간대, 횟수·수치, 발언 인용, 위치·상황)가 2개 이상 / 1 = 행위는 알 수 있으나 세부 정보 0-1개 / 0 = 무슨 행위인지 알 수 없음 또는 다른 플레이어의 행위를 신고하는 내용이 아님(본인 계정·결제 문의)
- 기록 대조 E4 (조회 사실 기준): 확인됨 = 핵심 주장이 기록(채팅 원문, 타임라인 이벤트, 수치)으로 직접 확인됨 / 일부 확인 = 일부만 확인되거나 간접 정황뿐(데스는 많지만 고의 이벤트 없음, 무례하지만 욕설 수준은 아님, 접속 기기만 바뀜) / 확인 불가 = 확인할 기록이 없음(게임 미특정, 음성 채팅처럼 기록되지 않는 행위) / 기록과 다름 = 기록이 주장과 반대(욕했다는데 대상 발언이 없거나 정상, 잠수했다는데 잠수·끊김 0초). 판단 불가 유형은 대조할 위반 주장이 없으므로 항상 확인 불가
- 심각도 S (신고 내용 기준, 조회된 채팅이 더 심하면 그 기준): 3 = 불법 프로그램, 또는 욕설·비하 중 혐오(성별·지역·장애 등)·성희롱·패드립·현실 위협 / 2 = 대리 게임, 일반 욕설·모욕, 고의 트롤 / 1 = 탈주·잠수, 기타 / 0 = 판단 불가

코드 계산 (`gamesvc/rubric.py`)
- 게임 특정 E1: game_id_source 신고문 2, 조회 1, 특정 불가 0
- 대상 특정 E2: 특정된 대상이 없으면 0, 모두 신고문 닉네임으로 특정되고 unresolved가 없으면 2, 그 외 1
- 기록 대조 점수: 확인됨 2, 일부 확인 1, 확인 불가 0, 기록과 다름 0
- 누적 이력 H (대상별 최댓값, 기준일 2026-11-24): 2 = 180일 안 제재가 있거나 30일 안 기각 아닌 신고 3건 이상 / 1 = 90일 안 기각 아닌 신고 1건 이상 / 0 = 그 외. 기각 아닌 신고 = 결과가 제재, 경고, 검토중
- 증거 완성도 = E1 + E2 + E3 + E4점수 (0-8): 충분 7-8, 보통 4-6, 부족 0-3
- 검토 우선순위 = S + E4점수 + H (0-7): P1 긴급 6-7, P2 높음 4-5, P3 보통 2-3, P4 낮음 0-1
- 보완 필요 = E1 == 0 또는 E2 == 0 또는 E3 == 0 또는 유형이 판단 불가
- 허위 신고 의심 = 기록 대조가 기록과 다름
- 검토 대기열 정렬: 우선순위 점수 내림차순, 증거 완성도 내림차순, 접수 시각 오름차순

## 9. 태스크 함수 인터페이스 (`gamesvc/tasks.py`, 평가 스크립트가 호출)

```python
@dataclass
class TaskResult:
    output: dict | None      # 구조화 출력(파싱 실패/거절이면 None)
    usage: dict              # {"input", "output", "cache_read", "cache_write"} 토큰 합계
    latency: float           # 이 태스크의 API 호출 시간 합(초)
    stop_reason: str
    raw_text: str
    error: str | None        # 거절, 예외, 파싱 실패 사유
    thinking: str = ""
    meta: dict = field(default_factory=dict)   # 조회: tool_calls, rounds / 채점: derived, facts_md

MODEL = "claude-haiku-5-5"
VERSIONS: dict[str, list[str]]       # {"cls": ["v1", ...], "ext": [...], "inv": [...], "score": [...]}
DEFAULT: dict[str, str]              # 서비스가 쓰는 버전
def fingerprint(task: str, version: str) -> str   # system 프롬프트+스키마+파라미터의 sha 앞 12자

def classify(report: str, *, version=None) -> TaskResult
def extract(report: str, category: str, *, version=None) -> TaskResult
def investigate(report: str, category: str, extraction: dict, reporter_account: str, *, version=None) -> TaskResult
def score_case(case: dict, *, version=None) -> TaskResult
#   case = {"report", "category", "extraction", "resolution"}; meta["derived"] = rubric.derive(...) 결과
```

`gamesvc/rubric.py` (순수 함수, API 없음)
```python
CATEGORIES = ["욕설·비하", "고의 트롤", "탈주·잠수", "불법 프로그램", "대리 게임", "기타", "판단 불가"]
VERDICTS = ["확인됨", "일부 확인", "확인 불가", "기록과 다름"]
def normalize_game_id(s) -> str | None
def game_score(resolution) -> int
def target_score(resolution) -> int
def history_score(histories: list[dict], today: str) -> int      # histories: 대상별 {"reports_received", "sanctions"}
def derive(category, resolution, judged, history) -> dict
#   judged = {"specificity": int, "corroboration": str, "severity": int}
#   반환: e1, e2, e3, e4, s, h, evidence_total, evidence_level, priority_score, priority_level, needs_supplement, false_report_suspected
```

## 10. 평가 데이터 (`evals/game/data/`)

- `cls.jsonl` (80): `{"id": "GCLS-001", "report", "label", "difficulty": "easy|medium|hard", "tags": [], "rationale"}`
- `ext.jsonl` (50): `{"id": "GEXT-001", "report", "upstream": {"category"}, "gold": {"game_id": str|null, "target_nicknames": [], "target_description_only": bool, "content_present": bool, "content_keywords": [["대체1", "대체2"], ...]}, "difficulty", "tags", "rationale"}`
  - target_description_only: 닉네임 없이 묘사로만 지목된 대상이 하나라도 있으면 true
- `score.jsonl` (36): `{"id": "GSCR-001", "report", "reporter_account", "upstream": {"category", "extraction", "resolution"}, "gold": {"specificity", "corroboration", "severity"}, "difficulty", "confidence": "high|medium|low", "tags", "rationale"}` (DB의 매치를 참조)
- `inv.jsonl` (15): `{"id": "GINV-001", "report", "reporter_account", "upstream": {"category", "extraction"}, "gold": {"game_id", "game_id_source", "target_nicknames": [], "target_sources": {"닉네임": "신고문|조회"}}, "difficulty", "tags", "rationale"}`

평가 결과는 `evals/game/results/<task>_runs.csv`에 실행마다 한 줄씩 쌓고(날짜, 변경사항 필수), 혼동 행렬과 문항별 예측을 함께 저장한다.
