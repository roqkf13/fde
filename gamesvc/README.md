# 크로노 아레나 신고 검토 서비스

유저 신고를 LLM으로 분류·추출·조회·채점해서 운영자의 검토 순서를 정하는 서비스. 설계 기준은 `DESIGN.md`.

## 실행

```bash
# 1) 더미 DB 생성 (API 호출 없음)
.venv/bin/python data/game/build_game_db.py
# 2) (선택) 데모 신고 채우기: DB의 신고 예시를 계정별로 접수해 파이프라인을 끝까지 돌린다 (API 호출)
.venv/bin/python -m gamesvc.seed --per-account 3 --reset
# 3) 서버
.venv/bin/uvicorn gamesvc.main:app --port 8100
```

- 로그인: ID만 입력. `1`, `2`, `3`은 신고자(새벽별빛, 고구마전사, 민트초코칩), `admin`은 운영자.
- 신고자 화면 `/report`: 신고 접수, 내 최근 게임(누르면 게임 번호 입력), 내 신고 상태, 보완 요청에 답하기.
- 운영자 화면 `/review`: 우선순위 순 대기열, 상세(신고자 주장 | DB 조회 사실 | AI 판단), 제재·경고·기각, 재분석, 단계별 토큰·캐시·시간.
- 평가셋 화면 `/evals` (운영자, 과제 평가자용, 읽기 전용): `evals/game/data/`의 8개 평가셋을 문항 단위로 본다. 문항마다 입력 | 정답과 근거, 서비스 기본 버전으로 돌린 실행별 모델 답과 항목별 일치 여부, 조회·채점 문항은 참조 게임의 DB 원본(참가자, 타임라인, 채팅). 난이도·결과(틀린 적 있음)·정답 유형 필터와 검색. 실행 기록은 지금 기본 버전의 prompt_sha와 지금 데이터 파일의 data_sha가 둘 다 같은 것만 모은다. 주소 끝에 `#score_holdout.jsonl`처럼 파일 이름을 붙이면 그 셋이 바로 열린다.
- 테스트(API 없음): `.venv/bin/python -m unittest gamesvc.test_service gamesvc.test_evalsets -v`

## 구조

| 파일 | 역할 |
|---|---|
| `main.py` | FastAPI 라우트, 세션(로그인 ID -> 역할), 신고자/운영자 접근 제한 |
| `evalsets.py` | 평가셋 화면 데이터: 평가 문항과, 서비스 기본 버전으로 돌린 실행 기록·문항별 예측을 묶는다(읽기 전용) |
| `pipeline.py` | 신고 한 건의 처리 순서, 상태 관리(분석 중, 검토 대기, 보완 필요, 처리 완료, 오류), 저장소 |
| `tasks.py` | LLM 태스크 4개(분류, 추출, 조회, 채점). 서비스와 평가가 같은 함수를 쓴다 |
| `prompts.py` | 단계별 system 프롬프트 블록과 버전(v1, v2...), 호출 파라미터 |
| `schemas.py` | 단계별 JSON Schema(Structured Outputs), 조회 도구 정의(strict) |
| `tools.py` | 조회 도구 실행(더미 DB). 신고자는 자기가 참가한 게임만 조회 |
| `facts.py` | DB 접근, 유형별로 고른 사실 묶음(채점 입력) |
| `rubric.py` | 코드가 계산하는 채점 규칙(게임·대상 특정, 누적 이력, 합계, 등급) |
| `seed.py` | 데모 신고 채우기 |

## 과제 필수 조건과 구현 위치

| 조건 | 구현 |
|---|---|
| System/User 분리 | 모든 단계가 정적 system 프롬프트(역할, 규칙, 루브릭, 예시)와 동적 user 메시지(신고문, 앞 단계 결과, 조회 사실)를 나눈다. `tasks.py`의 `*_message` 함수가 user 템플릿 |
| 주요 파라미터 | `model`, `max_tokens`(thinking 포함 상한), `thinking`(adaptive + summarized / disabled), `output_config.effort`, `output_config.format`, `tool_choice`, `cache_control`, 클라이언트 `timeout`·`max_retries`. `prompts.VERSIONS`에 단계별로 둔다. Haiku 5.5는 temperature·top_p를 기본값 이외로 보내면 400이라 쓰지 않고 Structured Output과 규칙으로 결정성을 확보 |
| Markdown 템플릿 | system 프롬프트를 `# 역할 / # 입력 / # 규칙 / # 루브릭 / # 출력 / # 예시` 섹션으로, user 메시지를 `## 신고문 / ## 분류 결과 / # 조회 사실` 섹션으로 구성. 사실 묶음도 마크다운 표 |
| Few-shot | 분류 7개, 추출 4개, 채점 3개. 평가 데이터와 겹치지 않게 예시 전용 닉네임과 G-9xxxxx 번호만 사용 |
| Decomposition | 신고 처리를 분류 -> 추출 -> 조회 -> 채점으로 쪼갬. 채점도 증거 완성도 4항목 + 우선순위 3항목으로 나누고, 판단이 필요한 3항목만 LLM이 맡고 나머지는 코드가 계산 |
| Prompt Chaining | 분류 유형이 추출 입력으로, 추출 결과가 조회 입력으로, 조회 결과로 만든 사실 묶음이 채점 입력으로 이어진다 (`pipeline._run`) |
| CoT | adaptive thinking에서 단계별 판단 절차(`CLS_PROCEDURE`, `SCORE_PROCEDURE`)를 따르게 하고 요약만 로그에 남긴다. 스키마는 근거(basis)를 결론보다 먼저 쓰게 property 순서를 둔다 |
| Rubric | 채점 루브릭: 행위 구체성 0-2, 기록 대조 4단계, 심각도 0-3과 유형별 대조 기준표 (`SCORE_RUBRIC_DETAIL`) |
| 정보 부족시 답변 불가 | 분류 `판단 불가`, 추출 null/빈 배열, 조회 `특정 불가`와 `unresolved`, 채점 `확인 불가`. 이 경우 상태가 `보완 필요`가 되고 신고자 화면에 보완 요청과 입력창이 뜬다 |
| Structured Outputs | 4단계 모두 `output_config.format` JSON Schema. enum으로 유형·판정·점수 범위를 제한 |
| Function calling | 조회 단계: `list_recent_matches`, `get_match`, `get_chat_log` (strict). 직접 짠 루프에서 tool_result를 돌려주고 오류는 `is_error`로 전달 |
| Context 선별 | 단계마다 필요한 값만 넘김. 채점에는 유형별로 고른 사실만(욕설이면 대상 채팅과 앞뒤 맥락, 잠수면 잠수·끊김 열과 타임라인, 불법 프로그램이면 명중률·반응속도와 기준값). 신고·제재 이력은 LLM에 넣지 않고 코드가 점수화 |
| 위치 배치 | 채점 user 메시지는 긴 조회 사실을 앞에, 신고자 주장과 지시를 맨 뒤에 둔다. "사실"과 "주장" 섹션 제목을 분리 |
| 상태 관리 | 로그인 ID가 세션 상태(역할, 닉네임). 신고는 상태 기계로 관리하고 보완 입력은 원문을 바꾸지 않고 `[추가 입력 n]`으로 덧붙여 재분석. 서버 재시작 시 중단된 건은 오류로 표시 |
| Prefix cache | 모든 system 프롬프트가 정적(시각·사용자 정보 없음)이고 마지막 블록에 `cache_control`. 조회 루프는 tools + system을 캐시하고 마지막 tool_result로 breakpoint를 옮긴다. 운영자 화면에서 단계별 캐시 읽기/쓰기 토큰 확인 |
| 여러 LLM 태스크 조합 | 분류, 추출, 조회(도구 사용), 채점 4개 LLM 호출 + 코드 집계 |
| 평가·개선 | `evals/game/`: 태스크별 평가셋, 자동 채점, 실행마다 CSV 한 줄(날짜, 변경사항, 버전, 지표, 속도, 비용), 혼동 행렬, 문항별 예측. 기준선(v1) 후 한 번에 한 블록씩 추가 |

## 서비스에 쓰는 버전과 평가 결과 (2026-11-24)

`prompts.DEFAULT = {"cls": "v7", "ext": "v6", "inv": "v3", "score": "v7"}`. 모든 수치는 같은 버전을 2회에서 3회 반복한 평균.

| 단계 | 대표 평가셋 | 기준선 v1 | 최종 | 개선 경로 |
|---|---|---|---|---|
| 분류 | 보강셋 40 (정확도) | 0.958 | 1.000 (v7) | v2 경계 규칙, v3 few-shot, v4 판단 절차, v5 thinking 끔(미채택), v6 규칙 9 보완(부작용), v7 규칙 5 보완 |
| 추출 | 홀드아웃 24 (완전 일치) | 0.771 | 0.979 (v6) | v2 규칙, v3 few-shot(회귀), v4 v2+용어 사전, v5 game_id 규칙, v6 thinking 끔 |
| 조회 | 개발셋 15 (완전 일치) | 0.889 | 0.956 (v3) | v2 첫 라운드 tool_choice=any, v3 번호 오타 처리 규칙 |
| 채점 | 홀드아웃 14 (세 항목 동시 일치) | 0.571 | 0.929 (v7) | v2 세부 루브릭, v3 채점 절차, v4 few-shot, v5 루브릭 보완, v6/v7 effort low/high |

- 평가셋: `evals/game/data/` (cls 80, cls_hard 40, cls_regress 10, ext 50, ext_holdout 24, inv 15, score 36, score_holdout 14). 정답은 독립 라벨러가 정답을 보지 않고 다시 라벨링해 대조(분류 120/120, 추출 50/50, 조회 15/15, 채점 47/50 일치, 불일치는 모두 경계 사례).
- 실행 기록: `evals/game/results/<task>_runs.csv` (날짜, 변경사항, 버전, prompt_sha, 지표, 지연, 토큰, 비용), 혼동 행렬, 문항별 예측. `evals/game/export_summary.py`가 `summary.json`으로 묶는다.
- 서비스 한 건(데모 15건 평균): LLM 4단계 약 17초, 입력 토큰의 약 81%가 캐시 읽기, 1천 건당 약 1.9달러.
