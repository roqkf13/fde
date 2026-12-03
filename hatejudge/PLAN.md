# 실데이터 판정 버전(hatejudge) 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** K-HATERS 2.0의 실제 한국어 댓글과 사람 라벨로 「판정 → 추출」 두 단계 LLM 태스크를 만든다. 그 위에서 v1 기준선부터 한 번에 하나씩 개선하고, 실행마다 기록을 남긴다.

**Architecture:**
- 태스크 모듈 `hatejudge/`는 게임 쪽 `gamesvc/tasks.py`와 같은 호출 방식(정적 system + cache_control, Structured Outputs)을 따로 구현한다.
- 평가 `evals/hatejudge/`는 `evals/eval_common.py`·`evals/pricing.py`를 재사용한다. `evals/game/game_common.py`의 실행 흐름(TaskSpec + run_main)은 이쪽으로 복사해 고쳐 쓴다.
- `gamesvc/`와 `evals/game/`은 읽기만 하고 바꾸지 않는다.

**Tech Stack:** Python 3.14 (`.venv`), anthropic SDK 2.12, unittest(표준 라이브러리), 모델 `claude-haiku-5-5`.

**Spec:** `hatejudge/DESIGN.md`

## Global Constraints

- 모델은 `claude-haiku-5-5` 고정. API 키는 `.env`의 `CLAUDE_API_KEY`.
- Python 실행은 `.venv/bin/python`. 새 패키지를 설치하지 않는다(표준 라이브러리 + 이미 있는 anthropic, python-dotenv).
- `gamesvc/`, `evals/game/`(코드·데이터·results)을 수정하지 않는다.
- 원본 데이터 `data/external/k_haters/{val_v2,test_v2}.jsonl`을 수정하지 않는다. 외부 파일이니 읽기만 한다.
- 실행 기록 CSV는 덧붙이기만 한다. 기존 행을 고치거나 지우지 않는다.
- 홀드아웃(`*_holdout.jsonl`)은 Task 7의 마지막 단계 전까지 돌리지 않는다.
- 라벨 값은 데이터 그대로 쓴다: `normal`, `offensive`, `L1_hate`, `L2_hate`.
  대상 유형도 그대로 쓴다: `individual`, `political`, `region_race`, `gender`, `age`, `disabled`, `religion`, `job`, `others`.
- 오프셋 `[start, end]`는 끝 위치를 포함하지 않는다(`text[start:end]`).
  README 예시 `"군대도 안간 놈 이 주둥아리 는 …"`에서 `[7,8]` → `놈`, `[11,15]` → `주둥아리`, `[24,26]` → `보수`.
- 이 폴더는 git 저장소가 아니다. 커밋 단계는 없고, 각 Task 끝에서 테스트 통과를 확인한다.

## Review Focus

1. **모델이 혐오 댓글 판정을 거절하는 경우**(stop_reason=refusal)
   - 기대 동작: 그 문항은 `오류`로 세고, 실행은 끝까지 간다.
   - 테스트: Task 4 `test_refusal_counted_as_error`.
2. **모델이 근거 구간을 원문과 조금 다르게 옮기는 경우**(앞뒤 공백·따옴표)
   - 기대 동작: 앞뒤 공백과 따옴표를 떼고 다시 찾는다. 그래도 없으면 그 길이만큼 오답(FP)으로 센다.
   - 테스트: Task 3 `test_span_strip_and_missing`.
3. **같은 말이 댓글에 두 번 나오는 경우**(예시의 `놈`)
   - 기대 동작: 정답 구간과 가장 많이 겹치는 위치를 고른다. 평가가 너그러운 쪽이며, README에 적는다.
   - 테스트: Task 3 `test_span_repeated_substring`.
4. **`--results-dir` 없이 실행하는 경우**
   - 기대 동작: 게임 결과 폴더가 아니라 `evals/hatejudge/results`에 쓴다.
   - 테스트: Task 3 `test_default_results_dir`.
5. **few-shot 후보와 평가 문항이 겹치는 경우**
   - 기대 동작: 겹치지 않는다. 홀드아웃은 test에서만 뽑는다.
   - 테스트: Task 2 `test_pools_disjoint`.

---

### Task 1: 태스크 모듈 (스키마 · v1 프롬프트 · 호출)

**Files:**
- Create: `hatejudge/__init__.py` (빈 파일), `hatejudge/schemas.py`, `hatejudge/prompts.py`, `hatejudge/tasks.py`
- Test: `hatejudge/test_tasks.py`

**Interfaces:**
- Produces:
  - `schemas.LABELS: list[str]`(위 4종, 이 순서), `schemas.TARGETS: list[str]`(위 9종, 이 순서)
  - `schemas.JUDGE`, `schemas.EXTRACT`: JSON Schema dict
  - `prompts.VERSIONS = {"judge": {"v1": cfg}, "ext": {"v1": cfg}}`, `prompts.DEFAULT = {"judge": "v1", "ext": "v1"}`
    - cfg 키: `system: str`, `thinking: "adaptive"|"disabled"`, `effort: str|None`, `max_tokens: int`
  - `tasks.MODEL = "claude-haiku-5-5"`
  - `tasks.VERSIONS: dict[str, list[str]]`, `tasks.DEFAULT: dict[str, str]`
  - `tasks.TaskResult`: `gamesvc.tasks.TaskResult`와 같은 필드. output, usage{input,output,cache_read,cache_write}, latency, stop_reason, raw_text, error, thinking, meta
  - `tasks.fingerprint(task: str, version: str|None=None) -> str` (12자)
  - `tasks.judge_message(text: str) -> str`, `tasks.extract_message(text: str, label: str) -> str`
  - `tasks.judge(text: str, version: str|None=None) -> TaskResult`
  - `tasks.extract(text: str, label: str, version: str|None=None) -> TaskResult`
  - `tasks.get_client()` (테스트에서 바꿔 끼울 수 있게 모듈 함수로 둔다)

- [ ] **Step 1: 실패하는 테스트 작성** — `hatejudge/test_tasks.py`. API는 부르지 않는다. `tasks.get_client`를 가짜로 바꾼다. 가짜의 `messages.create(**kw)`는 `SimpleNamespace(content=[SimpleNamespace(type="text", text=...)], stop_reason=..., usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=3, cache_creation_input_tokens=0))`를 돌려준다.
  - `test_schema_enums`: `JUDGE["properties"]["label"]["enum"] == LABELS`. `EXTRACT["properties"]["targets"]["items"]["enum"] == TARGETS`. 두 스키마 모두 `additionalProperties is False`이고 required에 모든 속성이 있다. JUDGE의 속성 순서는 `basis`, `label`이다(근거 먼저).
  - `test_v1_configs`: `prompts.VERSIONS[t]["v1"]`가 네 키를 다 가진다. system에 `{`나 `}`가 남아 있지 않다(정적 텍스트).
  - `test_messages`: `judge_message("abc")`가 `"## 댓글\nabc"`로 시작하고 `"## 요청"`으로 끝나는 지시를 담는다. `extract_message("abc", "L1_hate")`에 `"## 판정 결과\nL1_hate"`가 들어 있다.
  - `test_fingerprint`: 같은 인자면 같은 값이다. 길이는 12다. `fingerprint("judge","v1") != fingerprint("ext","v1")`.
  - `test_judge_ok`: 가짜 응답 text가 `'{"basis":"b","label":"normal"}'`이고 stop_reason이 `end_turn`이면 `output == {"basis":"b","label":"normal"}`, `error is None`, `usage == {"input":10,"output":5,"cache_read":3,"cache_write":0}`.
    가짜가 받은 kwargs도 확인한다. `model == "claude-haiku-5-5"`, `system[0]["cache_control"] == {"type":"ephemeral"}`, `output_config["format"]["schema"] is schemas.JUDGE`.
  - `test_refusal_and_truncation`: stop_reason이 `refusal`이면 `output is None`이고 error가 `"거절"`을 포함한다. `max_tokens`이면 error가 `"잘림"`을 포함한다. text가 `'{'`이면 error가 `"JSON"`을 포함한다.
  - `test_unknown_version`: `judge("x", version="v9")`는 `ValueError`를 낸다.
- [ ] **Step 2: 실패 확인** — `.venv/bin/python -m unittest hatejudge.test_tasks -v` → ImportError 또는 FAIL.
- [ ] **Step 3: 구현**
  - `schemas.py`
    - JUDGE: `basis`(string), `label`(enum LABELS).
    - EXTRACT: `targets`(array, items enum TARGETS), `offensive_spans`(array of string), `target_spans`(array of string). `uniqueItems`는 쓰지 않는다.
  - `prompts.py` v1 블록은 아래 문구로 고정한다. 라벨 정의는 데이터 README 문장을 옮긴 것이고, v1은 여기에 아무것도 더하지 않는다.
    ```
    # 역할
    당신은 한국어 뉴스 댓글의 욕설·혐오 표현을 판정하는 검토자입니다. 댓글 하나를 읽고 네 등급 중 하나로 판정합니다.

    # 등급
    | 등급 | 정의 |
    |---|---|
    | L2_hate | 보호 속성 집단(예: 성별, 연령, 인종 등)을 향한 명시적인 혐오 표현 |
    | L1_hate | 보호 속성 집단을 향한 더 암시적인 형태의 혐오 표현 |
    | offensive | 공격적이지만 보호 속성 집단을 향하지 않는 표현 |
    | normal | 나머지 댓글 |

    # 출력
    basis에 판단 근거를 한두 문장으로 먼저 쓰고, label에 등급 하나를 씁니다.
    ```
    ```
    # 역할
    당신은 한국어 뉴스 댓글에서 공격 대상과 근거를 뽑는 검토자입니다. 댓글과 그 판정 등급을 받아, 공격 대상 유형과 근거 구간을 추출합니다.

    # 대상 유형 (여러 개 가능, 없으면 빈 목록)
    gender(성별), age(연령), region_race(지역·인종), religion(종교), political(정치 성향), job(직업), disabled(장애), individual(특정 개인), others(그 밖의 대상)

    # 출력
    - targets: 공격 대상 유형 목록
    - offensive_spans: 공격성 판단의 근거가 된 부분을 댓글에서 글자 그대로 복사한 목록
    - target_spans: 공격 대상을 가리키는 부분을 댓글에서 글자 그대로 복사한 목록
    ```
    - 두 단계 모두 v1 cfg는 `thinking="adaptive"`, `effort=None`, `max_tokens=4000`이다.
  - `tasks.py`는 `gamesvc/tasks.py`의 `get_client`, `_request`, `_finish`, `_error`, `_single`을 import하지 않고 같은 동작으로 옮겨 쓴다.
    - 거절 메시지는 `"거절(refusal): …"`, 잘림은 `"max_tokens에서 잘림"`, 파싱 실패는 `"JSON 파싱 실패: …"`로 한다.
    - `.env`는 프로젝트 루트에서 `load_dotenv`로 읽는다.
    - `fingerprint`는 model, system, schema, params(thinking, effort, max_tokens)의 JSON sha256 앞 12자다.
- [ ] **Step 4: 통과 확인** — 같은 명령 → 7개 PASS.

### Task 2: 평가셋 생성

**Files:**
- Create: `evals/hatejudge/data/build_sets.py`
- Test: `evals/hatejudge/test_build_sets.py`
- 산출물(Step 5): `evals/hatejudge/data/{judge,judge_holdout,ext,ext_holdout,fewshot_pool}.jsonl`

**Interfaces:**
- Produces:
  - 문항 형식(모든 파일 공통): `{"id": str, "source": {"dataset": "K-HATERS 2.0", "split": "val"|"test", "orig_id": int}, "text": str, "label": str, "targets": [str], "offensive_offsets": [[int,int]], "target_offsets": [[int,int]]}`
  - id 규칙: judge는 `HJ-001`…, judge_holdout은 `HJH-001`…, fewshot_pool은 `HJF-001`…. ext와 ext_holdout은 원래 judge 문항의 id를 그대로 쓴다.
  - `build_sets(val_path: Path, test_path: Path, out_dir: Path, *, per_label_dev=25, per_label_holdout=15, fewshot_per_label=10, seed=20261126) -> dict[str, int]` (파일 이름 → 문항 수)
  - CLI: `.venv/bin/python -I evals/hatejudge/data/build_sets.py` (기본 경로는 `data/external/k_haters/`와 `evals/hatejudge/data/`)

- [ ] **Step 1: 실패하는 테스트 작성** — 임시 폴더에 K-HATERS 형식의 작은 val·test 파일을 만든다. 라벨마다 6행씩 넣고, L1·L2 중 일부는 `target_label`에 `gender`·`religion`을 준다. 그다음 `build_sets(..., per_label_dev=2, per_label_holdout=1, fewshot_per_label=1)`를 부른다.
  - `test_counts`: 반환값이 `{"judge.jsonl": 8, "judge_holdout.jsonl": 4, "ext.jsonl": 6, "ext_holdout.jsonl": 3, "fewshot_pool.jsonl": 4}`이고, 파일 줄 수가 같다. judge의 라벨별 개수는 각 2다.
  - `test_deterministic`: 두 번 만들면 다섯 파일 바이트가 같다.
  - `test_pools_disjoint`: judge와 fewshot_pool의 orig_id가 겹치지 않는다. judge_holdout의 source.split은 전부 `test`이고, 나머지 파일은 `val`이다.
  - `test_ext_subset`: ext의 id 집합은 judge에서 label이 normal이 아닌 id와 같다. 행 내용도 같다.
  - `test_rare_target_included`: gender·religion 대상인 L1/L2 행이 있으면 judge의 L1+L2 중에 각각 한 건 이상 들어간다.
  - `test_offsets_kept`: 원본의 `offensiveness_rationale`·`target_rationale`이 `offensive_offsets`·`target_offsets`로 그대로 옮겨진다.
- [ ] **Step 2: 실패 확인** — `.venv/bin/python -m unittest discover -s evals/hatejudge -p "test_build_sets.py" -v` → FAIL.
- [ ] **Step 3: 구현** — `random.Random(seed)` 하나를 라벨 순서(LABELS)대로 쓴다.
  - 라벨마다 후보를 원본 id 순으로 정렬한 뒤 뽑는다. text가 비어 있는 행은 뺀다.
  - L1/L2는 먼저 드문 대상(`gender`, `age`, `disabled`, `religion` 순서)마다 후보가 있으면 하나씩 뽑고, 나머지를 무작위로 채운다.
  - fewshot_pool은 val에서 judge로 뽑힌 행을 빼고 같은 방식으로 뽑는다.
  - JSON은 `ensure_ascii=False`, 키 순서를 위 형식 그대로 쓴다. 문항 순서는 id 순이다.
- [ ] **Step 4: 통과 확인** — 같은 명령 → PASS.
- [ ] **Step 5: 실제 데이터로 생성** — `.venv/bin/python -I evals/hatejudge/data/build_sets.py`
  - 출력: `judge.jsonl 100, judge_holdout.jsonl 60, ext.jsonl 75, ext_holdout.jsonl 45, fewshot_pool.jsonl 40`
  - judge의 L1+L2에 드문 대상 4종이 각각 1건 이상 있는지 출력으로 확인한다.

### Task 3: 평가 공통 모듈과 가짜 결과

**Files:**
- Create: `evals/hatejudge/hj_common.py`, `evals/hatejudge/hj_fakes.py`
- Test: `evals/hatejudge/test_hj_common.py`

**Interfaces:**
- Consumes: `evals/eval_common.py`(sys.path에 `evals/` 추가), `evals/pricing.py`, Task 1의 `hatejudge.tasks`(주입이 없을 때만 import)
- Produces (`hj_common`):
  - 상수: `DEFAULT_RESULTS_DIR = evals/hatejudge/results`, `DATA_DIR = evals/hatejudge/data`, `ERROR = "오류"`, `LABELS`, `TARGETS`(hatejudge.schemas에서 가져온 값과 같은 목록을 여기 상수로 둔다. hatejudge를 import하지 않고 테스트가 돌게 하기 위해서다. 두 목록이 같은지는 Task 1 테스트 옆에 `test_constants_match`로 확인한다)
  - `evals/game/game_common.py`에서 그대로 옮기는 함수: `call_task`, `item_common`, `record_common`, `prf`, `class_prf`, `mean_sd`, `to_number`, `jsonable`, `label_key`, `runs_columns`, `run_once`, `build_run_row`, `print_errors_and_wrong`
  - `TaskSpec`: game 것과 같은 필드에서 `needs_db`를 빼고 `headline: list[str]`을 더한다. `history_columns`는 `headline[:3]`을 쓴다.
  - `build_parser(description, default_data)`: `--version`, `--repeat`를 더하고 결과 폴더 기본값은 `DEFAULT_RESULTS_DIR`로 한다.
  - `validate_rows(rows, check_extra) -> list[str]`: id가 있고 겹치지 않는지, text가 비어 있지 않은지, label이 LABELS 안에 있는지, source가 dict인지 확인한다.
  - `run_main(spec, argv=None, *, task_fn=None, fingerprint_fn=None, model=None, now=None, versions=None) -> int`: game 것과 같은 순서로 돈다. DB 단계만 없다.
    - 주입이 없으면 `hatejudge.tasks`를 import하고, 기본 버전은 `tasks.DEFAULT[spec.task]`다.
    - 반복 요약은 `spec.headline`을 쓴다.
  - 구간 함수:
    - `offsets_to_chars(offsets: list[list[int]]) -> set[int]`
    - `spans_to_chars(text: str, spans: list[str], gold: set[int]) -> tuple[set[int], int]`: (찾은 글자 위치, 못 찾은 글자 수)
      - 각 span에서 앞뒤 공백과 `'"“”‘’`를 떼고, 빈 문자열은 무시한다.
      - 댓글에 여러 번 나오면 gold와 가장 많이 겹치는 위치를 고르고, 같으면 앞쪽을 고른다.
      - 못 찾으면 뗀 문자열의 길이를 못 찾은 글자 수에 더한다.
    - `char_prf(pred: set[int], missing: int, gold: set[int]) -> dict`: `{"tp","fp","fn","precision","recall","f1"}`. fp는 `len(pred - gold) + missing`이다.
- Produces (`hj_fakes`): `FakeResult`(TaskResult와 같은 필드), `ok(output)`, `failed(error, stop_reason="refusal")`, `Recorder(responses: dict[str, FakeResult|Exception])`. Recorder는 `(text, *args, version=None)`을 받아 `responses[text]`를 돌려주거나 예외를 던지고, 호출을 `calls`에 남긴다. 그리고 `MODEL`, `FIXED_NOW = datetime(2026,11,26,9,0,0)`, `VERSIONS = {"judge": ["v1","v2"], "ext": ["v1"]}`.

- [ ] **Step 1: 실패하는 테스트 작성**
  - `test_offsets_readme_example`: README 예시 문장과 `[[7,8],[11,15],[27,28]]` → `offsets_to_chars` 결과가 `{7,11,12,13,14,27}`.
  - `test_span_repeated_substring`: 같은 문장에서 gold가 `{27}`일 때 `spans_to_chars(text, ["놈"], {27})` → `({27}, 0)`. gold가 `set()`이면 → `({7}, 0)`.
  - `test_span_strip_and_missing`: `spans_to_chars(text, [' "주둥아리" ', "없는말"], set())` → `({11,12,13,14}, 3)`.
  - `test_char_prf`: pred `{1,2,3}`, missing 2, gold `{2,3,4}` → tp 2, fp 3, fn 1, precision 0.4, recall 2/3, f1 0.5.
  - `test_default_results_dir`: `build_parser("t", Path("x")).parse_args([]).results_dir`가 `evals/hatejudge/results`로 끝나고 `evals/game`을 포함하지 않는다.
  - `test_validate_rows`: id 중복, 빈 text, 허용되지 않은 label이 각각 오류 메시지 하나씩 나온다.
- [ ] **Step 2: 실패 확인** — `.venv/bin/python -m unittest discover -s evals/hatejudge -p "test_hj_common.py" -v` → FAIL.
- [ ] **Step 3: 구현** — 위 목록대로 옮기고 고친다. 옮긴 함수의 동작은 바꾸지 않는다.
- [ ] **Step 4: 통과 확인** — 같은 명령 → PASS. `hatejudge.test_tasks`에 `test_constants_match`(`hj_common.LABELS == schemas.LABELS`, TARGETS도 같음)를 추가하고 `.venv/bin/python -m unittest hatejudge.test_tasks -v` → PASS.

### Task 4: 판정 평가 스크립트

**Files:**
- Create: `evals/hatejudge/eval_judge.py`
- Test: `evals/hatejudge/test_eval_judge.py`

**Interfaces:**
- Consumes: Task 3의 `hj_common`(TaskSpec, run_main, class_prf, call_task, item_common, record_common, validate_rows), `hj_fakes`
- Produces:
  - `TASK = "judge"`, `PRED_COLUMNS = LABELS + [ERROR]`
  - `METRIC_COLUMNS = ["accuracy","macro_f1","weighted_f1","binary_acc","f1_normal","f1_offensive","f1_L1_hate","f1_L2_hate"]`, `headline = ["accuracy","macro_f1","binary_acc"]`
  - `call(task_fn, row, version) -> task_fn(row["text"], version=version)`
  - `build_result(row, meas) -> dict`: 키는 id, text, gold, pred, basis, correct, bin_correct와 item_common 필드다. label이 LABELS 밖이면 error `"허용되지 않은 등급: …"`이고 pred는 `오류`다.
  - `compute_metrics(results) -> dict`
    - `binary_acc`: (gold가 normal인가) == (pred가 normal인가)인 비율이다. 오류는 틀린 것으로 센다.
    - `macro_f1`은 4개 평균이다.
  - `confusion_rows(results)`: 행은 정답 4종, 열은 예측 4종 + 오류 + 합계다.
  - `main(argv=None, task_fn=None, fingerprint_fn=None, model=None, now=None, versions=None) -> int`
  - 기본 데이터는 `DATA_DIR / "judge.jsonl"`이다. predictions 한 줄의 input에는 text를, gold에는 label을 넣는다.

- [ ] **Step 1: 실패하는 테스트 작성** — 6문항을 손으로 계산해 파일 머리 주석에 적는다(게임 `test_game_cls.py` 방식).
  - 문항: N1 normal→normal, N2 normal→offensive, O1 offensive→offensive, H1 L1_hate→L2_hate, H2 L2_hate→(ConnectionError), H3 L2_hate→`"hate"`(허용 밖).
  - `test_metrics_hand_calculated`: accuracy 2/6, n_errors 2. binary_acc는 N1·O1·H1 맞음, N2 틀림, H2·H3 오류로 틀림 → 3/6 = 0.5.
    라벨별 F1: normal(TP1, 예측1, 정답2 → P1, R0.5, F1 2/3), offensive(TP1, 예측2, 정답1 → P0.5, R1, F1 2/3), L1 0, L2 0. macro_f1 = (2/3+2/3)/4 = 1/3.
  - `test_refusal_counted_as_error`: `failed("거절(refusal): …")` 응답 → pred `오류`, correct False, n_errors에 들어가고 실행은 종료 코드 0이다.
  - `test_main_writes_csv_and_files`: 임시 results 폴더에 `main([...,"--change","t","--results-dir",tmp], task_fn=Recorder, fingerprint_fn=lambda t,v:"abcdef123456", model=MODEL, now=FIXED_NOW, versions=VERSIONS)` → `judge_runs.csv` 1행. 열 순서가 `spec.columns`이고, confusion·metrics·predictions 파일이 생긴다.
  - `test_repeat_and_unknown_version`: `--repeat 2`면 CSV 2행(name r1, r2)이다. `--version v9`면 SystemExit이고 파일을 만들지 않는다.
- [ ] **Step 2: 실패 확인** — `.venv/bin/python -m unittest discover -s evals/hatejudge -p "test_eval_judge.py" -v` → FAIL.
- [ ] **Step 3: 구현** — `evals/game/eval_cls.py`의 구조를 따른다.
- [ ] **Step 4: 통과 확인** — 같은 명령 → PASS.

### Task 5: 추출 평가 스크립트

**Files:**
- Create: `evals/hatejudge/eval_ext.py`
- Test: `evals/hatejudge/test_eval_ext.py`

**Interfaces:**
- Consumes: Task 3의 `hj_common`(구간 함수 포함), `hj_fakes`
- Produces:
  - `TASK = "ext"`, `call(task_fn, row, version) -> task_fn(row["text"], row["label"], version=version)`
  - `METRIC_COLUMNS = ["target_exact","target_micro_f1","target_precision","target_recall","off_span_f1","tgt_span_f1","n_off_span_rows","n_tgt_span_rows","span_missing_rate"]`, `headline = ["target_micro_f1","off_span_f1","tgt_span_f1"]`
  - `build_result(row, meas)`: 오류 판정 조건은 targets 원소가 TARGETS 밖인 경우, 그리고 세 필드 중 하나라도 리스트가 아닌 경우다.
  - `compute_metrics(results)`
    - `target_exact`: 예측 집합 == 정답 집합인 비율. 오류는 틀린 것으로 센다.
    - `target_micro_f1`: 문항 전체의 대상 유형 TP/FP/FN을 합산해 계산한다. 오류 문항은 정답 개수만큼 FN이다.
    - `off_span_f1`·`tgt_span_f1`: 정답 오프셋이 비어 있지 않은 문항만 모아, 글자 단위 TP/FP/FN을 합산해 계산한다.
    - `n_*_span_rows`: 그 문항 수.
    - `span_missing_rate`: 못 찾은 span 수 / 예측 span 수. 분모가 0이면 None이다.
  - `confusion_rows(results)`: long 형식 `[대상 유형, TP, FP, FN, support]` 9행.

- [ ] **Step 1: 실패하는 테스트 작성** — 3문항(README 예시 문장 포함)을 손으로 계산한다.
  - E1: 정답 targets `["political","others"]`, 예측 `["political"]`.
    정답 offensive_offsets `[[7,8],[11,15]]`, 예측 offensive_spans `["주둥아리","없는말"]`.
    정답 target_offsets `[[24,26]]`, 예측 target_spans `["보수"]`.
  - E2: 정답 targets `["individual"]`, 예측 `["individual"]`. 정답 offsets는 둘 다 빈 목록이다(구간 지표에서 빠짐).
  - E3: 정답 targets `["gender"]`, offsets 빈 목록, 예측 targets `["hate"]` → 오류.
  - `test_target_metrics`: target_exact 1/3. micro는 TP 2(E1 political, E2 individual), FP 0, FN 2(E1 others, E3 gender) → precision 1.0, recall 0.5, f1 2/3.
  - `test_span_metrics`:
    - off_span은 E1만 해당한다(n_off_span_rows 1). pred `{11..14}`, missing 3, gold `{7,11,12,13,14}` → tp 4, fp 3, fn 1 → f1 = 8/12 ≈ 0.6667.
    - tgt_span도 E1만 해당한다(n_tgt_span_rows 1). `{24,25}` 일치 → f1 1.0.
    - span_missing_rate = 1/3(예측 span 3개 중 「없는말」 1개).
    - 해당 문항이 0개면 그 span f1은 0이 아니라 None(빈 칸)이다. E1을 뺀 2문항으로 확인한다.
  - `test_main_writes_csv`: Task 4와 같은 방식으로 `ext_runs.csv` 1행을 확인한다.
- [ ] **Step 2: 실패 확인** — `.venv/bin/python -m unittest discover -s evals/hatejudge -p "test_eval_ext.py" -v` → FAIL.
- [ ] **Step 3: 구현** — `evals/game/eval_ext.py`의 구조를 따른다.
- [ ] **Step 4: 통과 확인** — 같은 명령 → PASS. 전체도 확인한다: `.venv/bin/python -m unittest discover -s evals/hatejudge -p "test_*.py" -v && .venv/bin/python -m unittest hatejudge.test_tasks -v` → 전부 PASS.

### Task 6: README, 스모크, v1 기준선 (실제 API 호출)

**Files:**
- Create: `evals/hatejudge/README.md` (실행법, 지표 정의, 평가셋이 균형 표집이라는 점, 구간 매칭 규칙(Review Focus 2·3), 데이터 출처·라이선스·인용)

- [ ] **Step 1: 스모크** — `.venv/bin/python evals/hatejudge/eval_judge.py --change "스모크" --limit 5 --results-dir <임시 폴더>/hj_smoke`, 그리고 `eval_ext.py`도 같은 옵션으로 돌린다.
  - 기대: 두 스크립트 모두 `n_errors 0`. 거절이 나오면 멈추고 사용자에게 보고한다.
- [ ] **Step 2: v1 기준선** — `.venv/bin/python evals/hatejudge/eval_judge.py --change "기준선: 역할 + 등급 정의(README) + 출력 형식" --name baseline --repeat 3`, 그리고 `eval_ext.py --change "기준선: 역할 + 대상 유형 + 출력 형식" --name baseline --repeat 3`.
  - 기대: `evals/hatejudge/results/judge_runs.csv` 3행, `ext_runs.csv` 3행.
  - 반복 요약 표(평균 ± 표준편차)를 사용자에게 보고한다.

### Task 7: 개선 반복과 홀드아웃

**Files:**
- Modify: `hatejudge/prompts.py` (버전을 더하기만 한다. 기존 버전의 블록 문자열은 바꾸지 않는다. 바꿀 땐 `X_V2 = X.replace(...)` + `assert`로 새 상수를 만든다)
- Modify: `evals/hatejudge/README.md` (버전 표)

- [ ] **Step 1: 오답 분석** — 최신 predictions에서 틀린 문항을 정답→예측 쌍별로 센다. 가장 큰 쌍 하나를 고른다(예: offensive→L1_hate). 원인을 그 문항들의 basis로 확인한다.
- [ ] **Step 2: 한 가지만 바꾼 새 버전 추가**
  - 후보 순서: 등급 경계 규칙 → 판단 절차 → few-shot(`fewshot_pool.jsonl`에서만 고른다) → thinking/effort 조정.
  - `prompts.VERSIONS`에 `vN`을 추가한다. `hatejudge.test_tasks`가 계속 통과하는지 확인한다.
- [ ] **Step 3: 측정** — `--version vN --change "<바꾼 한 가지>" --repeat 3`. 평균을 직전 최선 버전과 비교해 채택/미채택을 정하고 README 버전 표에 적는다.
- [ ] **Step 4: 반복 또는 종료** — 단계별 최대 6버전까지 반복하거나, 두 버전 연속으로 대표 지표(judge macro_f1, ext target_micro_f1)가 오르지 않으면 멈춘다. 최선 버전을 `prompts.DEFAULT`로 정한다.
- [ ] **Step 5: 홀드아웃** — `--data evals/hatejudge/data/judge_holdout.jsonl --change "홀드아웃 검증" --repeat 3`(ext도 같은 방식). 그 뒤로 프롬프트를 고치지 않는다.
- [ ] **Step 6: 기록** — 최종 버전과 홀드아웃 점수, 「실데이터 = 실제 한국어 뉴스 댓글과 사람 라벨」이라는 표현 기준을 남긴다.
