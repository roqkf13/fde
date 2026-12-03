# IT 문의 파이프라인 평가 (분류 / 추출 / 채점)

세 단계 태스크를 각각 평가 데이터로 돌리고, 실행할 때마다 결과를 한 줄씩 쌓는다. 모든 평가는 속도와 비용도 함께 기록한다.

| 평가 | 스크립트 | 평가 대상 | 데이터 | 실행 기록 CSV |
|---|---|---|---|---|
| 분류 | `eval_cls.py` | `llm_cls_v2.classify` (`--classifier v1/v2/v3`) | `cls_eval.jsonl` | `cls_runs.csv` |
| 추출 | `eval_ext.py` | `llm_extract_<version>.extract` | `ext_eval.jsonl` | `ext_runs.csv` |
| 채점 | `eval_score.py` | `llm_scoring_<version>.score` | `score_eval.jsonl` | `score_runs.csv` |

공통 파일: `eval_common.py`(CSV/표/호출 측정/속도·비용 요약), `pricing.py`(단가, 비용, 지연 통계).
API 키는 `.env` 의 `CLAUDE_API_KEY` 를 쓰며 어떤 파일에도 저장하거나 출력하지 않는다(오류 문구에서도 가린다). 모델은 `claude-haiku-5-5`.

## 사용법

```bash
# 분류 / 추출 / 채점 (--change 필수: 이번에 바꾼 내용)
.venv/bin/python evals/eval_cls.py   --change "프롬프트에 빈값 규칙 강화"
.venv/bin/python evals/eval_ext.py   --change "모른다고 한 항목은 없음 규칙 추가"
.venv/bin/python evals/eval_score.py --change "게이트 지표 설명 보강"

# 버전 지정 (추출/채점): llm_extract_<version>.py, llm_scoring_<version>.py (기본 v2)
.venv/bin/python evals/eval_ext.py --change "v3 비교" --version v3

# 일부만 (API 비용 절약): --ids 를 먼저 적용하고 그 결과에서 앞 N개
.venv/bin/python evals/eval_score.py --change "스모크" --limit 5 --results-dir /tmp/score_smoke
.venv/bin/python evals/eval_ext.py   --change "재확인" --ids EXT-001,EXT-005

# 최근 10개 실행 기록 보기 (평가는 돌리지 않음)
.venv/bin/python evals/eval_cls.py --history

# 기존 cls_runs.csv 를 새 컬럼 형식으로 마이그레이션만 수행 (평가 안 함, 아래 참고)
.venv/bin/python evals/eval_cls.py --migrate [--results-dir ...]
```

공통 옵션: `--change`, `--data`, `--limit`, `--ids`, `--workers`(기본 8), `--results-dir`(기본 `evals/results`), `--name`, `--history`.
분류만 `--classifier v1|v2|v3`, `--migrate`. 추출/채점만 `--version`.

실행 순서: 데이터 검증(채점은 정답 지표 일치 검증 포함) -> 단가표에 있는 모델인지 확인 -> 기존 CSV 헤더 확인 -> 평가. 하나라도 어긋나면 API 호출 전에 종료하고 파일은 건드리지 않는다.

테스트(API 호출 없음): `.venv/bin/python -m unittest discover -s evals -p "test_*.py" -v`

## 출력 파일 (`--results-dir` 아래)

| 파일 | 내용 |
|---|---|
| `<task>_runs.csv` | 실행마다 한 줄 추가. 최초 생성 시 BOM(utf-8-sig)과 헤더를 쓴다. 기존 헤더가 다르면 오류로 종료하고 파일을 건드리지 않는다. |
| `confusion/<run_id>.csv` | 분류: 행=정답, 열=예측(5라벨+오류+합계). 추출: `field` 컬럼을 둔 long 형식(필드별 정답 상태 x 예측 상태). 채점: 처리 판정 행=정답, 열=예측 3종+형식오류+오류+합계. |
| `metric_confusion/<run_id>.csv` | 채점만. long 형식: `metric(m1..m6), gold_score(0/1/2), pred_0, pred_1, pred_2, pred_NA, pred_invalid, 합계`. 정답이 적용 대상인 문항만 센다. `pred_invalid` 는 읽을 수 없는 지표(형식 오류, API 오류 포함). |
| `predictions/<run_id>.jsonl` | 문항별 입력/정답/예측/일치 여부/지연/토큰/비용/error (id 순). 추출은 `확인 필요 사항`(to_check), 채점은 `보충 요청`(supplement)도 담는다. 추출 파싱 불가나 채점 형식 오류 문항은 응답 앞 2000자를 `raw_excerpt` 에 남긴다. |

`run_id` 는 `YYYYMMDD-HHMMSS-<prompt_sha 앞 6자>`이며, 같은 값이 이미 있으면 `-2`, `-3` 을 붙인다.
분모가 0인 비율은 CSV에서 빈 칸이다(분류의 P/R/F1 과 추출의 precision/recall/f1 은 0으로 처리).

## 속도와 비용 (모든 평가 공통 컬럼)

| 컬럼 | 설명 |
|---|---|
| wall_sec | 평가 전체 소요 시간(초). 병렬 호출 시작부터 끝까지 |
| avg_latency_sec, latency_p50_sec, latency_p95_sec | 문항당 호출 시간의 평균/중앙값/95 백분위(선형 보간). 실패한 호출 포함 |
| input_tokens, output_tokens, cache_read_tokens, cache_write_tokens | 전체 문항의 토큰 합계. `input_tokens` 에는 캐시 토큰이 포함되지 않고, `output_tokens` 에는 thinking 토큰이 포함된다 |
| cost_usd | 이번 실행 총 비용(USD, 소수 6자리) |
| cost_per_item_usd | 문항당 비용(소수 6자리) |
| cost_per_1k_items_usd | 1000문항당 비용(소수 4자리) |
| pricing | 사용한 단가 표시. 예: `claude-haiku-5-5@2026-11-21` |

단가(`pricing.py`, USD per MTok, 기준일 2026-11-21, 프롬프트 100K 토큰 이하):

| 모델 | 입력 | 출력 | 캐시 읽기 | 캐시 쓰기(5분 TTL) |
|---|---|---|---|---|
| claude-haiku-5-5 | 0.10 | 0.50 | 0.01 (가정) | 0.125 (가정) |

**가정**: 이 모델의 캐시 단가는 문서에 명시되어 있지 않아 입력 단가의 0.1배(읽기), 1.25배(쓰기)로 가정했다. 실제 청구액과 다를 수 있다.
단가표에 없는 모델이면 비용 계산이 `UnknownModelError` 로 실패하고, 평가는 API 호출 전에 중단된다(`PRICES` 에 추가하면 됨).

## 분류 평가 지표

- 예측값: 분류기 결과가 빈 문자열이면 `빈값`, 거절이거나 API 예외면 `오류`. 라벨 순서는 항상 장애, 권한, 사용법, 기타, 빈값.
- **accuracy** = 정답과 예측이 같은 문항 수 / 전체 문항 수. `오류`도 오답으로 세고 분모에 포함한다.
- **precision / recall / f1**: 라벨별로 `precision = TP / 예측 수`, `recall = TP / 정답 수(support)`, `f1 = 2PR / (P+R)`. 분모가 0이면 0.
- **macro_f1**: 다섯 라벨 f1의 단순 평균(정답이 없는 라벨 포함). **weighted_f1**: support 가중 평균.
- **acc_easy / acc_medium / acc_hard**: 난이도별 accuracy. 해당 난이도 문항이 없으면 빈 칸.

CSV 컬럼: `run_id, date, datetime, task(classification), name, change, model, prompt_sha, data_file, data_sha, n, n_errors, accuracy, macro_f1, weighted_f1, f1_장애, f1_권한, f1_사용법, f1_기타, f1_빈값, acc_easy, acc_medium, acc_hard`, 속도/비용 컬럼, `confusion_file, predictions_file`.

## 추출 평가 지표

데이터 한 줄: `id, question, upstream{category, basis}, asset_id, os, symptom_present, symptom_keywords, difficulty, tags, rationale`.
`upstream` 은 1단계 분류의 고정 출력이며 `extract(client, question, upstream.category, upstream.basis)` 로 호출한다(`빈값` 은 서비스처럼 빈 문자열로 넘긴다).

- **파싱**: 응답의 `## 추출 결과` 세 줄(`- asset_id`, `- os`, `- 증상`)을 읽는다. 값이 비었거나 `없음` 으로 시작하면 `없음`. 섹션이나 세 줄이 모두 없으면 파싱 불가(오류).
- **asset_id 정규화**: 서비스(`itsvc/memory.py`)와 같은 규칙. `[A-Za-z]{2,4}-\d{3,5}` 의 첫 일치를 대문자로, 없으면 `없음`.
- **os 일치**: 괄호 안 내용 제거, 공백 제거, 소문자로 정규화한 뒤 같거나, 예측이 정답으로 시작하고 남은 부분에 숫자가 없으면 일치. (정답 `macOS 14`, 예측 `macOS 14 Sonoma` 일치 / 정답 `Windows`, 예측 `Windows 11` 불일치.) 둘 다 `없음` 이면 일치.
- **필드별(asset_id, os) accuracy / precision / recall / f1**: TP = 정답이 값이고 예측이 일치, FP = 예측이 값인데 TP 가 아님, FN = 정답이 값인데 TP 가 아님. accuracy 는 정답이 `없음` 이고 예측도 `없음` 인 경우도 맞음으로 센다. 분모가 0이면 0.
- **증상 있음/없음(symptom_presence)**: 정답 `symptom_present` 와 예측(`없음` 이 아니면 있음)을 비교. 양성 = 있음.
- **symptom_kw_recall**: 정답에 증상이 있는 문항에서 `symptom_keywords` 그룹(대체 표현 목록) 중 하나라도 예측 증상 텍스트에 들어 있으면 그 그룹을 맞힌 것(공백 제거, 소문자). 문항별 맞힌 그룹/전체 그룹의 평균. 오류 문항은 0.
- **macro_f1** = f1_asset_id, f1_os, f1_symptom_presence 의 평균. **item_exact_acc** = asset_id, os 일치 + 증상 있음/없음 일치인 문항 비율.
- **hallucination_rate** = 정답이 `없음` 인 (asset_id, os) 필드 기회 중 예측이 값인 비율(기회가 없으면 빈 칸).
- **acc_easy/medium/hard** = 난이도별 item_exact_acc.
- **오류**(거절, 예외, 파싱 불가): 예측을 `오류` 로 기록하고 그 문항의 모든 필드를 오답으로 센다. 오류는 값이 아니므로 FP 가 아니고, 정답이 값이면 FN. `n_errors` 에 센다.
- **혼동 행렬**: `field, 정답, 정답 값, 다른 값, 있음, 없음, 오류, 합계`. asset_id/os 는 행=정답(값 있음/없음), 열=예측 상태(정답 값/다른 값/없음/오류), 증상은 행=정답(있음/없음), 열=있음/없음/오류. 해당 없는 열은 빈 칸. 정답이 `없음` 인데 예측이 값이면 `다른 값`.

CSV 컬럼: 공통(`run_id, date, datetime, task(extraction), name, change, model, prompt_sha, data_file, data_sha, n, n_errors`), `acc/f1/precision/recall` x `asset_id, os, symptom_presence`, `symptom_kw_recall, macro_f1, item_exact_acc, hallucination_rate, acc_easy, acc_medium, acc_hard`, 속도/비용 컬럼, `confusion_file, predictions_file`.

## 채점 평가 지표

데이터 한 줄: `id, question, upstream{category, basis, extracted, to_check}, gold{metrics, total, max, ratio, verdict}, difficulty, confidence, tags, rationale`.
`metrics` 는 지표 6개 순서(정보 충분성, 증상·요청 구체성, 발생 상황·재현 정보, 진단 단서, 요청 명확성, 긴급도·영향도 단서)대로 0~2 정수, 해당 없음은 null.

- **판정 규칙**(채점 프롬프트와 동일): 만점은 장애 12(지표 1~6), 그 외 8(지표 3, 4 해당 없음). 비율 = 합계/만점x100(0.5 올림). 게이트 = 지표 1, 5. 게이트 중 하나라도 0점이면 `재문의 필요`, 게이트 둘 다 2점이고 비율 >= 70 이면 `바로 처리 가능`, 나머지는 `추가 확인 후 처리`.
- **데이터 검증**: 시작할 때 gold.metrics 가 분류의 적용 범위와 맞는지, total/max/ratio/verdict 가 위 규칙으로 계산한 값과 같은지 검사하고, 어긋나는 문항 id 를 보고하며 종료한다.
- **파싱**: `- 지표 이름: N/2 — 근거` 또는 `해당 없음`, `- 합계: X/Y`, `- 비율: Z%`, `- 처리 판정: 이름 — 사유`. 지표 줄이 없거나 점수가 0~2/2 범위 밖이거나 합계/비율/판정 이름을 못 읽으면 **형식 오류**(`n_format_errors`). 거절/API 예외는 오류(`n_errors`).
- **처리 판정**: `accuracy`, `macro_f1`(3클래스 f1 평균), 클래스별 `precision/recall/f1_<바로처리|추가확인|재문의>`. 오류와 형식 오류는 어느 클래스도 아닌 오답이며 분모에 포함된다.
- **verdict_acc_excl_low**: confidence 가 low 인 문항을 뺀 판정 accuracy. **acc_easy/medium/hard**: 난이도별 판정 accuracy.
- **acc_m1..m6**: 지표별 정확 일치율. 정답이 적용 대상인 문항만 분모, 예측이 해당 없음이거나 읽지 못했으면 오답.
- **mae_m1..m6**: 지표별 평균 절대오차. 예측이 숫자인 문항만 계산하고, 해당 없음/읽지 못한 예측은 제외(해당 없음 불일치는 applicability_acc 로 따로 본다).
- **applicability_acc**: 문항 x 지표 쌍 중 (정답이 해당 없음) == (예측이 해당 없음)인 비율(읽지 못한 예측은 불일치). **metric_exact_acc**: 정답이 적용 대상인 쌍 중 정확 일치 비율. **all_metrics_exact_acc**: 6개 지표가 모두 일치한 문항 비율. **total_mae**: 모델이 쓴 합계와 정답 합계의 절대오차 평균(합계를 읽은 문항).
- **일관성**: `sum_error_rate` = 모델이 쓴 합계 != 모델 자신의 지표 점수 합(해당 없음 제외). `verdict_rule_violation_rate` = 모델 자신의 게이트 지표와 모델이 쓴 합계/만점으로 규칙을 적용한 판정 != 모델이 쓴 판정. 둘 다 판단에 필요한 값을 읽은 문항만 분모(형식 오류 문항도 읽은 만큼 포함). `format_error_rate` = n_format_errors / n.

CSV 컬럼: 공통(`... n, n_errors, n_format_errors`), `accuracy, macro_f1, verdict_acc_excl_low`, 판정별 `precision_/recall_/f1_` x `바로처리, 추가확인, 재문의`, `acc_m1..6, mae_m1..6, applicability_acc, metric_exact_acc, all_metrics_exact_acc, total_mae, sum_error_rate, verdict_rule_violation_rate, format_error_rate, acc_easy, acc_medium, acc_hard`, 속도/비용 컬럼, `confusion_file, metric_confusion_file, predictions_file`.

## cls_runs.csv 마이그레이션 (속도/비용 컬럼 추가)

분류 평가를 돌리기 전에 만들어진 `cls_runs.csv` 는 컬럼이 적다(구 형식). 이를 새 형식으로 바꾸는 규칙:

- **평가 실행 시작 시 자동 수행**: 기존 헤더가 구 컬럼 목록과 정확히 같으면 마이그레이션한 뒤 평가를 이어 간다. 이미 새 형식이면 아무것도 하지 않는다. 구 형식도 새 형식도 아니면 오류로 종료하고 파일은 그대로 둔다. 데이터 검증을 통과한 뒤에만 수행한다(잘못된 입력으로는 파일을 건드리지 않음).
- **원본 백업**: `cls_runs.before-cost-columns.csv` (이미 있으면 덮어쓰지 않고 건너뜀).
- **채우는 값**: 각 행의 `predictions_file` 에서 문항별 `latency_sec` 를 읽어 `latency_p50_sec`, `latency_p95_sec` 계산(파일이 없으면 빈 칸). 토큰과 비용은 CSV 에 기록된 토큰 합계로 계산(predictions 의 합과 같고 캐시 토큰까지 포함). `wall_sec` 는 예전에 기록한 적이 없어 **빈 칸**. 기존 값(`avg_latency_sec` 포함)은 그대로. 단가표에 없는 모델의 행은 비용 컬럼이 빈 칸.
- **단독 실행**: `.venv/bin/python evals/eval_cls.py --migrate [--results-dir ...]` — 평가 없이 마이그레이션만 하고 요약을 출력한다. 이미 새 형식이면 "이미 최신 형식입니다".
- `--history` 는 구 형식 파일도 읽기만 하며 마이그레이션하지 않는다.
