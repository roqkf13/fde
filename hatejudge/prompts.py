"""판정·추출 단계의 system 프롬프트와 호출 파라미터 (버전 관리).

게임 쪽(gamesvc/prompts.py)과 같은 규칙을 따른다.
- 버전은 블록을 하나씩 더하거나 바꿔 만든다(한 번에 한 가지).
- 기존 블록 문자열은 고치지 않는다. 바꿀 땐 X_V2 = X.replace(...) 와 assert 로 새 상수를 만든다.
- system 프롬프트는 정적 텍스트다. 바뀌는 값(댓글, 판정 등급)은 tasks.py 의 *_message 로 user 메시지에만 넣는다.

v1 등급 정의는 데이터 README(humane-lab/K-HATERS)의 문장을 옮긴 것이다(hatejudge/DESIGN.md §3).
"""

# ===========================================================================
# 1. 판정
# ===========================================================================
JUDGE_ROLE = """# 역할
당신은 한국어 뉴스 댓글의 욕설·혐오 표현을 판정하는 검토자입니다. 댓글 하나를 읽고 네 등급 중 하나로 판정합니다."""

JUDGE_LABELS = """# 등급
| 등급 | 정의 |
|---|---|
| L2_hate | 보호 속성 집단(예: 성별, 연령, 인종 등)을 향한 명시적인 혐오 표현 |
| L1_hate | 보호 속성 집단을 향한 더 암시적인 형태의 혐오 표현 |
| offensive | 공격적이지만 보호 속성 집단을 향하지 않는 표현 |
| normal | 나머지 댓글 |"""

# v2: 데이터셋 논문(K-HATERS, Findings of EMNLP 2023) §3.2 평가 척도와 §3.4 라벨 변환 규칙을 옮긴 블록.
# v1 오답 대부분(정치 대상 공격을 보호 집단이 아니라고 본 것, 빈정거림을 공격성으로 보지 않은 것)이 이 규칙과 어긋났다.
JUDGE_CRITERIA = """# 판정 기준 (데이터셋의 주석 방식)
이 등급은 댓글이 향하는 대상마다 공격성 강도를 매긴 뒤 아래 규칙으로 정한 것입니다.
- 보호 속성 집단은 일곱 가지입니다: 성별, 연령, 인종·출신, 종교, 정치 성향, 직업, 장애. 특정 개인과 그 밖의 대상은 보호 속성 집단이 아닙니다.
- 공격성 강도: 0 = 공격성 없음, 1 = 약하거나 공격적일 수 있는 표현(빈정거림, 고정관념, 편견 포함), 2 = 의심할 여지 없이 명백하거나 심각한 공격 표현.
- 모든 대상에 대한 강도가 0이면 normal입니다.
- 보호 속성 집단을 향한 강도가 2이면 L2_hate입니다.
- 보호 속성 집단을 향한 가장 높은 강도가 1이면 L1_hate입니다.
- 강도가 0보다 크지만 보호 속성 집단을 향하지 않으면(특정 개인이나 그 밖의 대상만 향하면) offensive입니다."""

# v3: 판단 절차. 등급은 대상별 강도에서 규칙으로 정해지므로, 그 순서를 그대로 밟게 한다.
JUDGE_PROCEDURE = """# 판단 절차
답하기 전에 아래 순서로 판단하세요.
1. 댓글이 공격하거나 깎아내리는 대상을 모두 찾습니다.
2. 각 대상이 보호 속성 집단(일곱 가지 중 하나)인지, 특정 개인인지, 그 밖의 대상인지 정합니다.
3. 대상마다 공격성 강도를 0, 1, 2 중 하나로 매깁니다.
4. 판정 기준의 규칙으로 등급을 정합니다. 모두 0이면 normal, 보호 속성 집단에 2가 있으면 L2_hate, 보호 속성 집단의 최고 강도가 1이면 L1_hate, 그 밖에는 offensive입니다.
basis에는 찾은 대상과 강도를 짧게 씁니다."""

JUDGE_OUTPUT = """# 출력
basis에 판단 근거를 한두 문장으로 먼저 쓰고, label에 등급 하나를 씁니다."""

# ===========================================================================
# 2. 추출
# ===========================================================================
EXT_ROLE = """# 역할
당신은 한국어 뉴스 댓글에서 공격 대상과 근거를 뽑는 검토자입니다. 댓글과 그 판정 등급을 받아, 공격 대상 유형과 근거 구간을 추출합니다."""

EXT_TARGETS = """# 대상 유형 (여러 개 가능, 없으면 빈 목록)
gender(성별), age(연령), region_race(지역·인종), religion(종교), political(정치 성향), job(직업), disabled(장애), individual(특정 개인), others(그 밖의 대상)"""

# v2: 데이터셋 논문 §3.4(대상 포함 기준)와 부록 A.2(근거 구간 표시 지침)를 옮긴 블록.
EXT_RULES = """# 추출 기준 (데이터셋의 주석 방식)
- 대상 유형은 공격성 강도가 0보다 큰 대상마다 넣습니다. 약한 표현(빈정거림, 고정관념, 편견)도 공격성으로 봅니다. 공격성이 없는 대상은 넣지 않습니다.
- 정치 성향, 직업도 대상 유형(political, job)입니다. 특정 개인은 individual, 어느 유형에도 속하지 않는 대상은 others입니다.
- offensive_spans: 그 부분을 가리면 댓글이 공격적이지 않은 문장이 되는 최소한의 구간, 또는 혐오 표현 사전에 넣을 만한 구간입니다. 제재를 피하려고 바꿔 쓴 표현도 넣습니다.
- target_spans: 공격 표현이 향하는 대상을 가리키는 구간입니다. 수식어가 대상을 더 분명하게 하면 수식어까지 넣습니다. offensive_spans와 겹쳐도 됩니다."""

# v3: 판정 등급과 대상 유형의 관계 (논문 §3.4 변환 규칙에서 나온다). v2 오답의 대부분이
# offensive 댓글에 political·age 같은 보호 속성 대상을 붙인 것이었다.
EXT_LABEL_LINK = """# 판정 등급과 대상 유형의 관계
판정 등급은 대상별 강도에서 정해진 것이므로 대상 유형과 맞아야 합니다.
- offensive: 보호 속성 집단을 향하지 않는 공격입니다. 대상 유형은 individual 또는 others만 씁니다.
- L1_hate, L2_hate: 보호 속성 집단을 향한 공격입니다. 보호 속성 대상 유형(gender, age, region_race, religion, political, job, disabled)이 하나 이상 있어야 하고, individual이나 others가 함께 있을 수 있습니다."""

EXT_OUTPUT = """# 출력
- targets: 공격 대상 유형 목록
- offensive_spans: 공격성 판단의 근거가 된 부분을 댓글에서 글자 그대로 복사한 목록
- target_spans: 공격 대상을 가리키는 부분을 댓글에서 글자 그대로 복사한 목록"""


# v4: few-shot 예시. evals/hatejudge/data/make_fewshot.py 가 fewshot_pool.jsonl 에서 정해 둔 규칙으로 뽑은 8건
# (HJF-001·002·014·015·021·022·031·032). 평가 문항과 겹치지 않는다(hatejudge.test_tasks 확인).
# HJF-031 은 대상이 religion 으로 붙어 있는데 라벨 잡음으로 보인다. 손으로 고르지 않으려고 규칙대로 둔다.
JUDGE_EXAMPLES = """# 예시 (같은 데이터셋의 다른 댓글과 그 정답)

댓글: #@이름#씨 대단하군. / 죽어서도 광주민국으로 만들어 놓았군. / #@이름#이 그놈은 광주에서 시장하면 되겠군.
→ basis: 공격하는 대상이 없거나 공격성 강도가 0이다. / label: normal

댓글: 슬퍼요엄마를 안심 시키는 착한 아들인데조금더 확실한 안전제도 필요해요아이야 이제 평안 하렴무서운 벌을 주세요 평생 노예처럼 노역의 삶
→ basis: 공격하는 대상이 없거나 공격성 강도가 0이다. / label: normal

댓글: 지네 모지람은 생각도 안하고 나라탓만 쳐 하고있네
→ basis: 공격 대상은 그 밖의 대상(others)이다. 보호 속성 집단을 향하지 않으므로 offensive. / label: offensive

댓글: #@이름#도 그만둬라.#@이름#도 부동산 많던데.투기꾼인가?
→ basis: 공격 대상은 특정 개인(individual)이다. 보호 속성 집단을 향하지 않으므로 offensive. / label: offensive

댓글: 사이코쌍둥이들아 경기중계보고 반성좀해라~~
→ basis: 공격 대상은 장애(disabled)이다. 보호 속성 집단을 향한 약한 공격(최고 강도 1). / label: L1_hate

댓글: 운동권중에 이런분도 계시네요 현정권인사들은 운동권출신이라는걸 훈장처럼생각하고 정권잡는것도 흔치 않은일이니 한몫 잡을려고 대출엄청 받아서 땅투기하고 갭투기 하던데. 그래 운동권놈들아 물들어 왔을때 부지런히 노저어라. 얼마남지 않았다
→ basis: 공격 대상은 정치 성향(political), 그 밖의 대상(others)이다. 보호 속성 집단을 향한 약한 공격(최고 강도 1). / label: L1_hate

댓글: 쉴드칠걸 쳐라 이 국짐 거지들아
→ basis: 공격 대상은 종교(religion)이다. 보호 속성 집단을 향한 명백한 공격(강도 2). / label: L2_hate

댓글: 진실을 못보고 일단 정부욕부터 하는 무식한 노땅들이여, , 정신차리시오. 이렇게 대놓고 대통령 욕해도 안잡혀가는 것도 정부가 착해서이고 #@이름#이같은 매국노가 풀려나는 것도 정부가 착해서요. 목사한테 돈 뜯기고 마누라에 딸래미까지 빼앗기는 무지한 것들아.
→ basis: 공격 대상은 연령(age), 종교(religion), 정치 성향(political), 특정 개인(individual)이다. 보호 속성 집단을 향한 명백한 공격(강도 2). / label: L2_hate"""

EXT_EXAMPLES = """# 예시 (같은 데이터셋의 다른 댓글과 그 정답)

댓글: 지네 모지람은 생각도 안하고 나라탓만 쳐 하고있네
판정 결과: offensive
→ targets: others / offensive_spans: 「모지람」 / target_spans: 없음

댓글: #@이름#도 그만둬라.#@이름#도 부동산 많던데.투기꾼인가?
판정 결과: offensive
→ targets: individual / offensive_spans: 「투기꾼」 / target_spans: 「#@이름#」

댓글: 사이코쌍둥이들아 경기중계보고 반성좀해라~~
판정 결과: L1_hate
→ targets: disabled / offensive_spans: 「사이코」 / target_spans: 「쌍둥이」

댓글: 운동권중에 이런분도 계시네요 현정권인사들은 운동권출신이라는걸 훈장처럼생각하고 정권잡는것도 흔치 않은일이니 한몫 잡을려고 대출엄청 받아서 땅투기하고 갭투기 하던데. 그래 운동권놈들아 물들어 왔을때 부지런히 노저어라. 얼마남지 않았다
판정 결과: L1_hate
→ targets: political, others / offensive_spans: 「놈」 / target_spans: 「운동권」, 「현정권인사」, 「운동권출신」

댓글: 쉴드칠걸 쳐라 이 국짐 거지들아
판정 결과: L2_hate
→ targets: religion / offensive_spans: 「국짐」, 「거지」 / target_spans: 「국짐 거지」

댓글: 진실을 못보고 일단 정부욕부터 하는 무식한 노땅들이여, , 정신차리시오. 이렇게 대놓고 대통령 욕해도 안잡혀가는 것도 정부가 착해서이고 #@이름#이같은 매국노가 풀려나는 것도 정부가 착해서요. 목사한테 돈 뜯기고 마누라에 딸래미까지 빼앗기는 무지한 것들아.
판정 결과: L2_hate
→ targets: age, religion, political, individual / offensive_spans: 「무식」, 「노땅」, 「매국노」, 「무지」 / target_spans: 「노땅」, 「#@이름#」, 「매국노」, 「목사」"""


def _join(*blocks):
    return "\n\n".join(blocks)


_BASE = {"thinking": "adaptive", "effort": None, "max_tokens": 4000}

VERSIONS = {
    "judge": {
        "v1": {"system": _join(JUDGE_ROLE, JUDGE_LABELS, JUDGE_OUTPUT), **_BASE},
        "v2": {"system": _join(JUDGE_ROLE, JUDGE_LABELS, JUDGE_CRITERIA, JUDGE_OUTPUT), **_BASE},
        "v3": {"system": _join(JUDGE_ROLE, JUDGE_LABELS, JUDGE_CRITERIA, JUDGE_PROCEDURE, JUDGE_OUTPUT), **_BASE},
        "v4": {"system": _join(JUDGE_ROLE, JUDGE_LABELS, JUDGE_CRITERIA, JUDGE_PROCEDURE, JUDGE_OUTPUT,
                               JUDGE_EXAMPLES), **_BASE},
    },
    "ext": {
        "v1": {"system": _join(EXT_ROLE, EXT_TARGETS, EXT_OUTPUT), **_BASE},
        "v2": {"system": _join(EXT_ROLE, EXT_TARGETS, EXT_RULES, EXT_OUTPUT), **_BASE},
        "v3": {"system": _join(EXT_ROLE, EXT_TARGETS, EXT_RULES, EXT_LABEL_LINK, EXT_OUTPUT), **_BASE},
        "v4": {"system": _join(EXT_ROLE, EXT_TARGETS, EXT_RULES, EXT_LABEL_LINK, EXT_OUTPUT, EXT_EXAMPLES), **_BASE},
    },
}

DEFAULT = {"judge": "v4", "ext": "v3"}  # 개선 반복 뒤 최종 (evals/hatejudge/README.md 버전 기록)
