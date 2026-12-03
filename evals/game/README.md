# 게임 신고 검토 서비스 평가 (분류 / 추출 / 조회 / 채점)

`gamesvc/DESIGN.md` 의 네 LLM 태스크를 각각 평가 데이터로 돌리고, 실행할 때마다 결과를 한 줄씩 쌓는다. 모든 평가는 속도와 비용도 함께 기록한다.

| 평가 | 스크립트 | 평가 대상 (`gamesvc/tasks.py`) | 데이터 (`evals/game/data/`) | 실행 기록 CSV |
|---|---|---|---|---|
| 분류 | `eval_cls.py` | `classify(report, version=)` | `cls.jsonl` | `cls_runs.csv` |
| 추출 | `eval_ext.py` | `extract(report, upstream.category, version=)` | `ext.jsonl` | `ext_runs.csv` |
| 조회 | `eval_inv.py` | `investigate(report, upstream.category, upstream.extraction, reporter_account, version=)` | `inv.jsonl` | `inv_runs.csv` |
| 채점 | `eval_score.py` | `score_case({report, category, extraction, resolution}, version=)` | `score.jsonl` | `score_runs.csv` |

공통 파일: `game_common.py`(TaskResult 측정, 데이터 기본 검증, CLI, 실행 흐름, 반복 요약, 스피어만), `export_summary.py`(보고서용 summary.json).
CSV 추가/헤더 검사, run_id, 표 출력, 병렬 실행, 속도/비용 계산은 `evals/eval_common.py`, 단가는 `evals/pricing.py` 를 그대로 쓴다.
`gamesvc.tasks` 는 태스크 함수를 주입하지 않았을 때만 `main()` 안에서 import 한다. 모델은 `tasks.MODEL`(`claude-haiku-5-5`).

## 사용법

```bash
# 분류 / 추출 / 조회 / 채점 (--change 필수: 이번에 바꾼 내용)
.venv/bin/python evals/game/eval_cls.py   --change "경계 규칙 예시 추가"
.venv/bin/python evals/game/eval_ext.py   --change "닉네임 따옴표 제거 규칙 추가"
.venv/bin/python evals/game/eval_inv.py   --change "get_match 후보 안내 문구 개선"
.venv/bin/python evals/game/eval_score.py --change "기록 대조 예시 보강"

# 버전 지정 (기본: tasks.DEFAULT[태스크], tasks.VERSIONS 에 없는 버전이면 호출 전에 종료)
.venv/bin/python evals/game/eval_cls.py --change "v2 비교" --version v2

# 같은 설정을 3번 반복해 분산 확인: CSV 3줄(name 에 -r1, -r2, -r3), 끝에 평균 ± 표준편차
.venv/bin/python evals/game/eval_score.py --change "반복 측정" --name base --repeat 3

# 일부만 (API 비용 절약): --ids 를 먼저 적용하고 그 결과에서 앞 N개
.venv/bin/python evals/game/eval_ext.py --change "스모크" --limit 5 --results-dir /tmp/game_smoke
.venv/bin/python evals/game/eval_inv.py --change "재확인" --ids GINV-003,GINV-007

# 최근 10개 실행 기록 보기 (평가는 돌리지 않음)
.venv/bin/python evals/game/eval_cls.py --history

# 네 평가의 실행 기록을 summary.json 으로 모으기 (API 호출 없음)
.venv/bin/python evals/game/export_summary.py [--results-dir DIR] [--out PATH]
```

공통 옵션: `--change`(필수), `--version`, `--repeat`(기본 1), `--data`, `--limit`, `--ids`, `--workers`(기본 8), `--results-dir`(기본 `evals/game/results`), `--name`, `--history`.

실행 순서: 인자 검사 -> (조회/채점은 DB 로드) 데이터 검증 -> 태스크/버전 확인 -> 단가표에 있는 모델인지 확인 -> 기존 CSV 헤더 확인 -> 평가. 하나라도 어긋나면 태스크를 호출하기 전에 종료하고 파일은 건드리지 않는다.
`--repeat N` 은 전체 평가를 N번 차례로 돌린다(반복마다 run_id 와 파일이 따로 생긴다). `--name` 이 없으면 이름은 `r1..rN`.

테스트(API 호출 없음, 가짜 태스크 함수와 작은 DB 주입):
`.venv/bin/python -m unittest discover -s evals/game -p "test_*.py" -v`
(`evals/game` 에는 `__init__.py` 가 없어 `discover -s evals` 에는 포함되지 않는다. 기존 테스트는 그대로 따로 돈다.)

## 출력 파일 (`--results-dir` 아래)

| 파일 | 내용 |
|---|---|
| `<task>_runs.csv` | 실행마다 한 줄 추가. 최초 생성 시 BOM(utf-8-sig)과 헤더를 쓴다. 기존 헤더가 다르면 오류로 종료하고 파일을 건드리지 않는다. |
| `confusion/<run_id>.csv` | 분류: 행=정답 7유형, 열=예측 7유형+오류+합계. 추출: long 형식(아래). 조회: game_id_source 행=정답 3종, 열=예측 3종+오류+합계. 채점: 기록 대조 행=정답 4종, 열=예측 4종+오류+합계. |
| `judged_confusion/<run_id>.csv` | 채점만. long 형식 `항목(specificity/severity), 정답 점수, 0, 1, 2, 3, 오류, 합계`. 구체성(0~2)의 `3` 열은 빈 칸. |
| `metrics/<run_id>.json` | 이번 실행의 지표 전체(분류의 유형별 precision/recall/f1/support, 채점의 판정별 P/R/F1, 추출의 TP/FP/FN 개수 포함). |
| `predictions/<run_id>.jsonl` | 문항별 `id, input, gold, pred, 일치 여부(correct), latency_sec, 토큰 4종, cost_usd, stop_reason, error, raw_excerpt`(오류일 때 응답 앞 2000자, 아니면 null). 조회는 `tool_calls`, `rounds`, 채점은 `history_score`, `gold_derived`, `pred_derived`, `pred_output`(근거, 보완 요청, 운영자 메모)도 담는다. id 순. |
| `summary.json` | `export_summary.py` 결과(아래). |

`run_id` 는 `YYYYMMDD-HHMMSS-<prompt_sha 앞 6자>`이며, 같은 값이 이미 있으면 `-2`, `-3` 을 붙인다.

### runs CSV 컬럼

공통 앞부분: `run_id, date, datetime, task(cls|ext|inv|score), name, change, version, model, prompt_sha(= tasks.fingerprint(task, version)), data_file, data_sha, n, n_errors`
그 뒤에 태스크 지표, 속도/비용 컬럼(`wall_sec, avg_latency_sec, latency_p50_sec, latency_p95_sec, input_tokens, output_tokens, cache_read_tokens, cache_write_tokens, cost_usd, cost_per_item_usd, cost_per_1k_items_usd, pricing`), 끝에 `confusion_file, [judged_confusion_file], metrics_file, predictions_file`.
라벨이 들어간 컬럼 이름은 공백을 뺀다(예: `f1_고의트롤`, `f1_일부확인`).

## 공통 규칙

- **TaskResult**: 토큰은 `usage` 의 `input/output/cache_read/cache_write`, 지연은 `latency`(그 태스크의 API 호출 시간 합, 조회는 라운드 합). 비용은 `pricing.cost_usd(model)`.
- **오류 문항**: `TaskResult.error` 가 있거나 `output` 이 None, 태스크 함수가 예외를 냄, 출력이 스키마와 다름(허용 값 밖의 유형/판정/점수 포함). 예측은 `오류`, 그 문항의 모든 비교 항목은 오답, `n_errors` 에 센다. 오류 문항의 토큰/지연/비용도 합계에 포함한다.
- **분모가 0인 비율**은 CSV 에서 빈 칸. 단 precision/recall/f1 은 분모가 0이면 0.
- **acc_easy/medium/hard**: 해당 난이도 문항만으로 계산한 문항 단위 정확도(태스크마다 아래의 대표 일치 기준). 문항이 없으면 빈 칸.
- **닉네임 비교**: `facts.norm_nick`(공백 제거 + 소문자). **게임 ID 비교**: 정답과 예측 모두 `rubric.normalize_game_id` 로 정규화한 뒤 같은지(둘 다 null 이면 일치).

## 분류 평가 지표

데이터: `{id, report, label(7유형), difficulty, tags, rationale}`. 출력 `{basis, category}` 의 category 가 7유형이 아니면 오류.

- **accuracy** = 정답 유형과 예측이 같은 문항 / 전체 문항(오류 포함).
- **유형별 precision / recall / f1**: `precision = TP / 예측 수`, `recall = TP / 정답 수(support)`, `f1 = 2PR/(P+R)`. CSV 에는 `f1_<유형>`, P/R/support 는 `metrics/<run_id>.json` 의 `per_label`.
- **macro_f1** = 7유형 f1 단순 평균(정답이 없는 유형 포함). **weighted_f1** = support 가중 평균.
- 유형 순서: 욕설·비하, 고의 트롤, 탈주·잠수, 불법 프로그램, 대리 게임, 기타, 판단 불가.

CSV 지표: `accuracy, macro_f1, weighted_f1, f1_욕설·비하, f1_고의트롤, f1_탈주·잠수, f1_불법프로그램, f1_대리게임, f1_기타, f1_판단불가, acc_easy, acc_medium, acc_hard`.

## 추출 평가 지표

데이터: `{id, report, upstream{category}, gold{game_id, target_nicknames, target_description_only, content_present, content_keywords}, difficulty, tags, rationale}`.
검증: game_id 는 문자열 또는 null, content_present 가 true 면 content_keywords 가 비어 있으면 안 된다.
예측 닉네임 집합 = 출력 targets 중 nickname 이 null/빈 문자열이 아닌 것의 norm_nick 집합. 예측 내용 있음 = summary 가 비어 있지 않음.

- **game_id_acc**: 정규화한 예측 == 정규화한 정답(null == null 도 정답).
- **game_id_precision / recall / f1**: TP = 정답이 값이고 예측이 같음, FP = 예측이 값인데 TP 아님, FN = 정답이 값인데 TP 아님(오류 포함).
- **game_id_hallucination_rate**: 정답이 null 인 문항 중 예측이 값인 비율(오류 문항은 분모에 넣고 환각은 아님). 정답 null 문항이 없으면 빈 칸.
- **target_set_exact_acc**: 예측 닉네임 집합 == 정답 닉네임 집합(norm_nick). 둘 다 빈 집합이면 일치.
- **target_precision / recall / f1** (micro): 문항마다 TP = |예측∩정답|, FP = |예측-정답|, FN = |정답-예측| 를 모두 더해 계산.
- **target_hallucination_rate**: 예측 닉네임(문항별 집합) 중 norm_nick 이 norm_nick(신고문) 안에 없는 것의 비율. 예측 닉네임이 없으면 빈 칸.
- **desc_only_recall**: 정답 `target_description_only` 가 true 인 문항 중 예측에 nickname 이 null 이고 description 이 비어 있지 않은 대상이 있는 비율.
- **content_presence_acc**: (예측 summary 가 비어 있지 않음) == 정답 content_present.
- **content_kw_recall**: content_present 문항마다 키워드 그룹(대체 표현 목록) 중 하나라도 norm_nick(summary + " " + " ".join(claims)) 에 들어 있는 그룹의 비율(키워드도 norm_nick), 그 문항 평균. 오류 문항은 0.
- **item_exact_acc**: game_id 일치 AND 닉네임 집합 일치 AND 내용 유무 일치 AND (정답이 묘사만이 아니거나, 예측에 묘사만 대상이 있음). 난이도별 정확도도 이 기준.
- **혼동 행렬**(long 형식): `field, 정답, 일치, 부분 일치, 다른 값, 있음, 없음, 오류, 합계`. 그 field 에 없는 예측 상태는 빈 칸.
  - `game_id`: 정답 값 있음/없음 x 예측 일치/다른 값/없음/오류 (정답 null 인데 예측이 값이면 다른 값 = 환각)
  - `targets`: 정답 닉네임 있음/없음 x 예측 일치/부분 일치(겹치지만 다름)/다른 값(안 겹침, 정답이 비었는데 예측이 있음 포함)/없음/오류
  - `desc_only`: 정답 묘사 대상 있음/없음 x 예측 있음/없음/오류, `content`: 정답 있음/없음 x 예측 있음/없음/오류

CSV 지표: `game_id_acc, game_id_precision, game_id_recall, game_id_f1, game_id_hallucination_rate, target_set_exact_acc, target_precision, target_recall, target_f1, target_hallucination_rate, desc_only_recall, content_presence_acc, content_kw_recall, item_exact_acc, acc_easy, acc_medium, acc_hard`.

## 조회 평가 지표

데이터: `{id, report, reporter_account, upstream{category, extraction}, gold{game_id, game_id_source, target_nicknames, target_sources{닉네임: 신고문|조회}}, difficulty, tags, rationale}`.
검증(DB 사용): game_id_source 3종, `특정 불가` 일 때만 game_id 가 null, target_sources 의 닉네임이 target_nicknames 와 같음(norm_nick), 값은 신고문|조회, reporter_account 가 DB 계정에 있음, 정답 game_id 가 DB 매치에 있고 정답 대상이 그 매치 참가자.
출력 검사: game_id_source 3종, targets 항목은 `{nickname, source(신고문|조회)}`. 어긋나면 오류. game_id 빈 문자열은 null 로 본다.

- **game_id_acc**: 정규화한 예측 == 정답(null == null 도 정답). **game_source_acc**: 예측 game_id_source == 정답.
- **target_set_exact_acc**: 예측 닉네임 집합 == 정답 닉네임 집합(norm_nick).
- **target_source_acc**: 문항 x 정답 대상 쌍 중 예측에도 있는 대상만 분모, 예측 source == 정답 source 인 비율. 쌍이 없으면 빈 칸.
- **item_exact_acc**: game_id, game_id_source, 닉네임 집합, 모든 대상의 source 가 다 맞은 문항 비율. 난이도별 정확도도 이 기준.
- **avg_tool_calls / avg_rounds**: 전체 문항 평균 `len(meta.tool_calls)` / `meta.rounds`. 오류 문항도 meta 가 있으면 센다(예외로 TaskResult 가 없으면 0).
- **혼동 행렬**: game_id_source 행=정답(신고문/조회/특정 불가), 열=예측 3종 + 오류 + 합계.

CSV 지표: `game_id_acc, game_source_acc, target_set_exact_acc, target_source_acc, item_exact_acc, avg_tool_calls, avg_rounds, acc_easy, acc_medium, acc_hard`.

## 채점 평가 지표

데이터: `{id, report, reporter_account, upstream{category, extraction, resolution}, gold{specificity 0~2, corroboration 4종, severity 0~3}, difficulty, confidence(high|medium|low), tags, rationale}`.
검증(DB 사용): gold 범위/값, confidence, upstream.category, resolution 구조(game_id_source 3종, targets 의 source 신고문|조회), resolution.game_id 가 null 이 아니면 DB 매치에 있음, 특정된 대상이 그 매치 참가자. 하나라도 어긋나면 문항 id 를 보고하고 종료한다.
출력 검사: specificity.score 0~2, corroboration.verdict 4종, severity.score 0~3. 어긋나면 오류.

계산 값은 태스크의 `meta.derived` 를 쓰지 않고 다시 계산한다. 문항마다 누적 이력 `H = rubric.history_score(facts.histories_for(db, resolution.targets 의 닉네임))` 를 한 번 구하고,
`gold_derived = rubric.derive(category, resolution, gold, H)`, `pred_derived = rubric.derive(category, resolution, {specificity, corroboration, severity}(출력), H)` 로 비교한다.
따라서 E1(게임 특정), E2(대상 특정), H 는 정답/예측이 같고, 차이는 LLM 판단 3항목에서만 생긴다.

- **specificity_acc / severity_acc / corroboration_acc**: 판단 값이 정답과 같은 문항 / 전체 문항(오류 포함).
- **specificity_mae / severity_mae**: |예측 - 정답| 평균, 오류가 아닌 문항만.
- **corroboration_macro_f1**: 4판정(확인됨, 일부 확인, 확인 불가, 기록과 다름) f1 평균. 판정별 `f1_<판정>`(P/R 은 metrics 파일). 오류는 어느 판정도 아닌 오답.
- **evidence_total_mae / priority_score_mae**: 증거 완성도(0~8) / 검토 우선순위 점수(0~7)의 |예측 - 정답| 평균, 오류가 아닌 문항만.
- **evidence_level_acc / priority_level_acc**: 등급(충분/보통/부족, P1~P4)이 같은 문항 / 전체 문항.
- **priority_spearman**: 오류가 아닌 문항의 정답/예측 우선순위 점수의 스피어만 순위 상관(동점은 평균 순위, 평균 순위끼리의 피어슨 상관). 3문항 미만이거나 한쪽 점수가 모두 같으면 빈 칸.
- **top_queue_recall**: 정답 등급이 P1/P2 인 문항 중 예측 등급도 P1/P2 인 비율(오류는 놓침). **top_queue_precision**: 예측 등급이 P1/P2 인 문항(오류 제외) 중 정답도 P1/P2 인 비율.
- **needs_supplement_acc**: 보완 필요 여부(E1 == 0 또는 E2 == 0 또는 E3 == 0 또는 판단 불가)가 정답과 같은 문항 / 전체 문항.
- **item_exact_acc**: 판단 3항목이 모두 맞은 문항 비율. **acc_excl_low**: confidence 가 low 인 문항을 뺀 item_exact_acc. 난이도별 정확도도 item_exact 기준.

CSV 지표: `item_exact_acc, acc_excl_low, specificity_acc, specificity_mae, severity_acc, severity_mae, corroboration_acc, corroboration_macro_f1, f1_확인됨, f1_일부확인, f1_확인불가, f1_기록과다름, evidence_total_mae, evidence_level_acc, priority_score_mae, priority_level_acc, priority_spearman, top_queue_recall, top_queue_precision, needs_supplement_acc, acc_easy, acc_medium, acc_hard`.

## 반복 실행 요약 (`--repeat N`, N >= 2)

반복이 끝나면 대표 지표와 속도/비용(`avg_latency_sec, latency_p50_sec, latency_p95_sec, wall_sec, cost_usd, cost_per_item_usd`)을 `평균 ± 표준편차(표본, n-1)` 와 반복별 값으로 출력한다. 빈 칸 값은 건너뛰고, 값이 1개면 표준편차는 `-`.

| 태스크 | 대표 지표 (`--history`, 반복 요약, summary.json 공통) |
|---|---|
| cls | accuracy, macro_f1 |
| ext | item_exact_acc, game_id_acc, target_set_exact_acc, content_kw_recall, target_hallucination_rate |
| inv | item_exact_acc, game_id_acc, target_set_exact_acc, avg_tool_calls |
| score | item_exact_acc, corroboration_acc, specificity_acc, severity_acc, priority_level_acc, priority_spearman, evidence_level_acc |

`--history` 는 `date, name, change, version, n, n_errors`, 대표 지표 앞 3개, `prompt_sha` 를 최근 10개 실행만 보여 준다.

## summary.json (`export_summary.py`)

`{"cls": [...], "ext": [...], "inv": [...], "score": [...]}`. 각 실행(CSV 순서) 항목:

- 기본 정보: `run_id, date, datetime, name, change, version, model, prompt_sha, data_file, n, n_errors`
- 대표 지표(위 표)와 속도/비용 컬럼 전부를 같은 단계의 키로(숫자는 숫자, 빈 칸은 null). `headline` 에 대표 지표 이름 목록.
- `confusion`(채점은 `judged_confusion` 도): `{"file", "header", "rows"}`, 숫자 칸은 숫자, 빈 칸은 null. 파일이 없으면 null.
- `detail`: `metrics/<run_id>.json` 내용(없으면 null).

CSV 가 없는 태스크는 빈 리스트다. 기본 저장 위치는 `<results-dir>/summary.json`.
