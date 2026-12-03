# AI-X 과정 실습 — LLM 단계 설계와 평가

LLM 단계(분류·추출·조회·채점)를 프롬프트와 코드로 만들고, 평가셋으로 재면서 버전을 올린 실습 모음이다.
Anthropic API를 쓰고, 모델은 모두 `claude-haiku-5-5`다.

## 무엇이 있나

| 폴더 | 내용 | 먼저 읽을 문서 |
|---|---|---|
| `gamesvc/` | **게임 신고 검토 서비스.** 가상 게임 「크로노 아레나」의 유저 신고를 분류·추출·조회(function calling)·채점해 운영자의 검토 순서를 정한다. FastAPI와 정적 화면(신고자 · 운영자 · 평가셋 보기)으로 되어 있다 | `gamesvc/README.md`(실행 · 구조 · 과제 조건 대응표 · 쓰는 버전과 평가 결과), `gamesvc/DESIGN.md` |
| `evals/game/` | 위 서비스의 네 태스크 평가: 평가셋(`data/`), 실행 기록 CSV, 실행별 지표와 문항별 예측(`results/`) | `evals/game/README.md` |
| `hatejudge/`, `evals/hatejudge/` | **실데이터 판정 버전.** 같은 개선 방법을 실제 한국어 뉴스 댓글(K-HATERS 2.0)과 사람 라벨에 적용한 욕설·혐오 판정과 근거 구간 추출 | `hatejudge/DESIGN.md`, `evals/hatejudge/README.md`(API 실행 결과 · 버전 기록 · 홀드아웃 검증) |
| `itsvc/`, 루트 `llm_*.py`, `evals/*.py` | 첫 실습: IT 헬프데스크 문의 분류·추출·채점과 function calling 챗봇 | `evals/README.md` |
| `reports/`, `research/` | 게임 신고 평가셋으로 쓸 수 있는 공개 데이터셋 조사 보고서와 근거 | `reports/게임 신고 평가셋 후보 데이터셋.md` |
| `data/` | `game/`: 더미 게임 DB와 생성기 · `users/`, 루트 `asset_db.json`: IT 실습용 가상 사용자와 자산 · `external/*/SOURCE.md`: 조사한 공개 데이터셋의 출처·라이선스·받은 날(원본 데이터는 올리지 않았다) | 각 `SOURCE.md` |
| `tools/gen_versions_table.py` | 실행 기록 CSV에서 단계별 버전 비교표를 만든다 | — |

## 실행

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
cp .env.example .env          # CLAUDE_API_KEY 를 채운다
```

서버 실행, 평가 명령, 지표 정의는 위 표의 문서에 있다. 게임 서비스 로그인은 데모용이라 ID만 받는다.

테스트(API 호출 없음):

```bash
.venv/bin/python -m unittest discover -s evals/game -p "test_*.py"
.venv/bin/python -m unittest discover -s evals/hatejudge -p "test_*.py"
.venv/bin/python -m unittest discover -s evals -p "test_eval_*.py"
.venv/bin/python -m unittest hatejudge.test_tasks gamesvc.test_service gamesvc.test_evalsets
```

## 데이터와 라이선스

- 게임 DB, 신고문, IT 문의·사용자·자산은 모두 실습용으로 만든 가상 데이터다.
- `evals/hatejudge/`의 평가셋과 예측 기록에는 **K-HATERS 2.0**(CC BY 4.0) 댓글 원문이 들어 있다. 욕설·혐오 표현이 그대로 있다.
  출처: [humane-lab/K-HATERS](https://huggingface.co/datasets/humane-lab/K-HATERS) —
  *K-HATERS: A Hate Speech Detection Corpus in Korean with Target-Specific Ratings* (Findings of EMNLP 2023).
- `data/external/`에는 데이터셋마다 출처와 라이선스를 적은 `SOURCE.md`만 있다. 라이선스가 섞여 있어(비상업·변경 금지, 표기 없음 등) 원본은 올리지 않았다.
