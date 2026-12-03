# 실데이터 판정 버전 설계 (K-HATERS 기반 한국어 욕설·혐오 판정)

작성 2026-11-26. 사용자와 합의한 내용을 적은 문서다. 「제안」으로 표시한 것은 만드는 쪽이 정한 것이다.

## 1. 왜 만드나

게임 신고 검토 서비스(`gamesvc/`)의 평가는 LLM이 쓴 합성 데이터라는 약점이 있다. 사용자는 **「실제 데이터를 기반으로 고도화 작업을 실행했다」를 보여 주는 것**이 목적이다(보여 주기용).
공개 데이터에는 신고문이 없으므로(조사 보고서 `reports/게임 신고 평가셋 후보 데이터셋.md`) 게임 서비스의 평가셋을 바꾸지 않고,
**입력 글과 정답이 모두 진짜인 데이터**로 같은 방법론(기준선 → 한 번에 하나씩 바꾸기 → 매번 재기 → 홀드아웃 검증)을 따로 한 번 더 실행한다.

## 2. 목표 · 비목표 · 하지 말 것

- **목표**
  - 실제 한국어 댓글과 사람 라벨(K-HATERS 2.0)로 만든 평가셋에서 v1 기준선부터 개선 버전을 쌓고, 점수·속도·비용을 실행마다 기록한다.
  - 개선에 쓰지 않은 홀드아웃으로 최종 버전을 한 번 잰다.
- **비목표**
  - 서비스 화면(FastAPI 페이지)을 만들지 않는다. 결과는 CSV와 표로 본다. 발표 덱·`/evals` 반영은 결과가 나온 뒤 따로 정한다.
  - KoMultiText 같은 다른 출처의 교차 검증은 이번 범위에서 뺀다(사용자 답 없음, 나중에 붙일 수 있게만 둔다).
  - 게임 신고 7유형으로 바꾸어 판정하지 않는다. 데이터셋 자체의 라벨 체계를 그대로 쓴다.
- **하지 말 것**
  - `gamesvc/`의 프롬프트·`DEFAULT`, `evals/game/`의 데이터·실행 기록을 바꾸지 않는다.
  - 홀드아웃(test에서 뽑은 문항)을 보고 프롬프트를 고치지 않는다. 홀드아웃은 개선이 끝난 뒤 처음 돌린다.
  - few-shot 예시를 평가 문항에서 가져오지 않는다.
  - 「실제 게임 데이터」라고 말하지 않는다. 정확한 표현은 「실제 한국어 뉴스 댓글과 사람 라벨」이다.

## 3. 데이터

- 원본: `data/external/k_haters/`(HF `humane-lab/K-HATERS`, CC BY 4.0, 2026-11-26 내려받음). `val_v2.jsonl`·`test_v2.jsonl` 각 1만 건, 라벨 분포 동일.
  필드: `text`, `label`(normal / offensive / L1_hate / L2_hate), `target_label`(9종 다중 라벨), `offensiveness_rationale`·`target_rationale`(글자 오프셋 목록).
- 라벨 정의(데이터 README): L2_hate = 보호 속성 집단에 대한 명시적 혐오, L1_hate = 암시적 혐오, offensive = 보호 속성 집단이 아닌 대상에 대한 공격성, normal = 나머지.
- 출처 표기: 결과를 보여 줄 때 K-HATERS 논문(Findings of EMNLP 2023)을 인용한다.

### 평가셋 (제안)

`evals/hatejudge/data/build_sets.py`가 고정 시드로 뽑는다. 같은 원본이면 같은 파일이 나온다.

| 파일 | 출처 | 크기 | 뽑는 법 |
|---|---|---|---|
| `judge.jsonl` | val | 100 | 라벨별 25건씩 |
| `judge_holdout.jsonl` | test | 60 | 라벨별 15건씩 |
| `ext.jsonl` | `judge.jsonl`의 normal 아닌 75건 | 75 | 같은 문항 재사용 |
| `ext_holdout.jsonl` | `judge_holdout.jsonl`의 normal 아닌 45건 | 45 | 같은 문항 재사용 |
| `fewshot_pool.jsonl` | val에서 위 문항을 뺀 나머지 | 소수 | few-shot 후보 (평가 문항과 겹치지 않음) |

- L1/L2를 뽑을 때 드문 대상 유형(gender·age·disabled·religion)이 한 건 이상 들어가도록 대상 유형을 돌아가며 고른다.
- 문항마다 원본 `id`와 분할(val/test)을 남겨 다시 확인할 수 있게 한다.
- 실제 분포(offensive 41%, normal 27%, L2 21%, L1 11%)와 다르게 균형을 맞추므로, 결과 표에 그 사실을 적는다.

## 4. 태스크 (LLM 두 단계)

모델은 `claude-haiku-5-5` 고정. 호출 방식은 게임 쪽과 같다. system 프롬프트는 정적 텍스트 한 블록 + `cache_control`이고, 바뀌는 값은 user 메시지에만 넣는다.
출력은 Structured Outputs(JSON Schema)로 받고, 거절·잘림·파싱 실패는 오류로 기록한다.

| 단계 | 입력 | 출력 | 정답 |
|---|---|---|---|
| 판정 `judge` | 댓글 원문 | `{basis, label}` (label은 4종 중 하나) | `label` |
| 추출 `ext` | 댓글 원문 + 정답 라벨(앞 단계 정답을 넣어 단계를 따로 잰다) | `{targets: [대상 유형…], offensive_spans: [원문 그대로의 부분 문자열…], target_spans: [...]}` | `target_label`, 오프셋을 문자열로 바꾼 구간 |

## 5. 지표

- **판정:** accuracy, macro-F1, 라벨별 F1, 이진 정확도(normal vs 나머지), 혼동 행렬.
- **추출:**
  - 대상 유형: 집합 완전 일치율과 micro-F1.
  - 근거 구간: 글자 단위 겹침 F1. 예측한 부분 문자열을 원문에서 찾아 글자 위치 집합으로 바꾼 뒤 정답 위치 집합과 비교한다. 원문에 없는 문자열은 틀린 것으로 센다.
  - 정답 구간이 비어 있는 문항(작업자가 표시하지 않음)은 구간 지표에서 뺀다.
- **공통:** 오류 수, 평균·p50·p95 지연, 토큰 4종, 비용, 1천 건당 비용(`evals/pricing.py`).

## 6. 개선 방식

- 게임 쪽과 같은 규칙을 따른다. 버전은 블록을 하나씩 더하거나 바꿔 만들고, 한 버전에 한 가지만 바꾼다. 같은 버전을 3번 돌려 평균을 낸다.
- 기록은 지우거나 고치지 않고 덧붙인다.
- v1은 역할 + 라벨 정의(README 문장) + 출력 형식이다. 그다음 버전은 v1의 오답을 보고 정한다.
- 후보 순서(제안): 라벨 경계 규칙(특히 L1/L2, offensive/L1) → 판단 절차 → few-shot → thinking·effort 조정.
- 개선이 끝나면 최종 버전을 홀드아웃에서 2~3번 돌린다.

## 7. 코드 배치 (제안)

```
hatejudge/            태스크 모듈 (게임 쪽 gamesvc/에 대응, 서버 없음)
  DESIGN.md           이 문서
  prompts.py          단계별 system 블록과 VERSIONS, DEFAULT
  schemas.py          판정·추출 JSON Schema
  tasks.py            judge(text, version=), extract(text, label, version=), fingerprint()
evals/hatejudge/
  README.md           실행법과 지표 정의
  data/build_sets.py  평가셋 생성 (API 호출 없음)
  data/*.jsonl        생성된 평가셋
  hj_common.py        공통 (evals/eval_common.py·pricing.py 재사용)
  eval_judge.py, eval_ext.py
  test_*.py           가짜 태스크 함수로 지표·CSV 검사 (API 없음)
  results/            <task>_runs.csv, confusion/, predictions/, metrics/
```

- API 호출 코드는 `gamesvc/tasks.py`를 import하지 않고 작게 따로 둔다(사용자 요청: 「따로 둔다」, 게임 쪽 수정이 이쪽 기록을 흔들지 않게).
- runs CSV 앞부분 열은 게임 쪽과 같은 형식으로 한다(`run_id, date, ..., prompt_sha, data_file, data_sha, n, n_errors`).

## 8. 만드는 쪽에 맡기는 것

- 프롬프트 문구, 라벨 한국어 표기, few-shot 개수.
- 오프셋 → 문자열 변환에서 겹치거나 붙은 구간을 처리하는 방식.
- 병렬 개수(기본 8)와 재시도.
- 비용은 짧은 댓글(중앙값 약 42자)이라 전체 실험이 몇 달러 안쪽일 것으로 본다. 첫 실행은 `--limit 5` 스모크로 거절·오류부터 확인한다.
