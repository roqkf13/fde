#!/usr/bin/env python3
"""크로노 아레나 더미 게임 DB 생성기 (DESIGN.md §5).

실행: .venv/bin/python data/game/build_game_db.py
출력: data/game/game_db.json

- 평가 문항(evals/game/data/score.jsonl, inv.jsonl)과 화면 예시(samples)가 가리키는 장면은
  MATCHES 의 fixed/timeline/chat 에 손으로 적었다. 장면 인물의 신고·제재 이력은 HISTORY 에 있다.
- 나머지 참가자, 스탯, 일상 채팅, 일반 이벤트는 고정 시드 난수로 채운다(같은 시드면 같은 파일).
- 일상 채팅과 일반 이벤트는 장면 인물이 아닌 채움 참가자에게만 붙인다(장면 판정이 흔들리지 않게).
- 표준 라이브러리만 쓰고 API 호출은 없다.
"""
import json
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 20261124
TODAY = date(2026, 11, 24)
OUT = Path(__file__).resolve().parent / "game_db.json"

TEAMS = ["블루", "레드"]
ROLES = ["탑", "정글", "미드", "원딜", "서포터"]
HEROES = ["강철수호자", "서리마녀", "그림자추적자", "화염술사", "바람검객", "대지거인", "독안개약사", "번개창병",
          "달빛사수", "빛의성기사", "폭풍주술사", "모래전갈", "철갑포수", "숲의정령", "핏빛광전사"]
HERO_ROLES = {
    "강철수호자": ["탑", "서포터"], "서리마녀": ["미드", "서포터"], "그림자추적자": ["정글"],
    "화염술사": ["미드"], "바람검객": ["탑", "미드"], "대지거인": ["탑", "정글", "서포터"],
    "독안개약사": ["미드", "원딜", "서포터"], "번개창병": ["정글", "탑"], "달빛사수": ["원딜"],
    "빛의성기사": ["서포터", "탑"], "폭풍주술사": ["미드", "서포터"], "모래전갈": ["정글"],
    "철갑포수": ["원딜"], "숲의정령": ["서포터", "정글"], "핏빛광전사": ["탑", "정글"],
}
EVENTS = ["사망", "아이템 판매", "접속 종료", "재접속", "이동 없음", "항복 투표", "기타"]
RESERVED = ["푸른늑대", "달토끼", "검은고양이", "철벽수비", "하늘다람쥐", "노을빛", "여우비", "산들바람", "붉은매", "은하수"]
REFERENCE = {"skill_hit_rate_avg": 0.38, "skill_hit_rate_top1pct": 0.62,
             "avg_reaction_ms_avg": 260, "avg_reaction_ms_top1pct": 180}

ACCOUNTS = {"1": {"nickname": "새벽별빛", "role": "reporter"},
            "2": {"nickname": "고구마전사", "role": "reporter"},
            "3": {"nickname": "민트초코칩", "role": "reporter"},
            "admin": {"nickname": "운영자", "role": "operator"}}

# 신고자와 일부 장면 인물의 프로필(나머지 항목은 난수로 채운다)
PROFILE_OVERRIDES = {
    "새벽별빛": dict(tier="플래티넘 3", level=142, created_at="2023-05-14", main_roles=["미드", "서포터"],
                 usual_login={"region": "서울", "device": "PC-3B7E"},
                 season_history=["플래티넘 4 (2026 시즌 1)", "골드 1 (2025 시즌 2)"]),
    "고구마전사": dict(tier="골드 1", level=98, created_at="2024-01-20", main_roles=["원딜", "탑"],
                  usual_login={"region": "경기", "device": "PC-71AC"},
                  season_history=["골드 3 (2026 시즌 1)", "실버 1 (2025 시즌 2)"]),
    "민트초코칩": dict(tier="실버 1", level=76, created_at="2024-07-03", main_roles=["서포터", "정글"],
                  usual_login={"region": "부산", "device": "노트북-0F3D"},
                  season_history=["실버 2 (2026 시즌 1)"]),
    # 대리 게임 확인됨: 지난 시즌들 브론즈, 원딜/서포터 주력, 평소 광주 PC
    "구름빵": dict(tier="골드 1", level=64, created_at="2025-02-11", main_roles=["원딜", "서포터"],
                usual_login={"region": "광주", "device": "PC-A3C9"},
                season_history=["브론즈 1 (2026 시즌 1)", "브론즈 3 (2025 시즌 2)"]),
    # 대리 게임 일부 확인: 기기만 바뀜
    "파란우산": dict(tier="골드 1", level=131, created_at="2023-09-02", main_roles=["미드", "탑"],
                 usual_login={"region": "서울", "device": "PC-6A0F"},
                 season_history=["골드 3 (2026 시즌 1)", "실버 1 (2025 시즌 2)"]),
    # 대리 게임 일부 확인: 지역만 바뀜
    "초록매실": dict(tier="플래티넘 2", level=188, created_at="2022-11-19", main_roles=["정글", "탑"],
                 usual_login={"region": "서울", "device": "PC-5C12"},
                 season_history=["플래티넘 4 (2026 시즌 1)", "골드 1 (2025 시즌 2)"]),
    # 대리 게임 기록과 다름: 미드가 주 포지션, 접속 정상
    "말랑젤리": dict(tier="플래티넘 1", level=203, created_at="2022-06-30", main_roles=["미드", "정글"],
                 usual_login={"region": "인천", "device": "PC-4D19"},
                 season_history=["플래티넘 3 (2026 시즌 1)", "골드 1 (2025 시즌 2)"]),
}

# 장면 인물의 신고·제재 이력. (며칠 전, 유형, 결과) / (며칠 전, 조치, 사유). 기준일 2026-11-24.
HISTORY = {
    "칼바람장인": dict(reports=[(46, "욕설·비하", "제재")], sanctions=[(45, "채팅 제한 3일", "욕설·비하")]),     # 180일 안 제재 -> 2
    "불꽃주먹": dict(reports=[(23, "욕설·비하", "경고"), (15, "욕설·비하", "검토중"), (6, "욕설·비하", "검토중")]),  # 30일 3건 -> 2
    "라면한그릇": dict(reports=[(219, "욕설·비하", "제재")], sanctions=[(218, "채팅 제한 7일", "욕설·비하")]),   # 200일 넘은 제재만 -> 0
    "철없는탑신": dict(reports=[(75, "욕설·비하", "경고")]),                                                  # 90일 안 1건 -> 1
    "하품하는사자": dict(reports=[(20, "욕설·비하", "기각"), (9, "고의 트롤", "기각")]),                         # 기각만 -> 0
    "감자튀김왕": dict(reports=[(181, "고의 트롤", "제재")], sanctions=[(180, "랭크 게임 제한 7일", "고의 트롤")]),  # 정확히 180일 -> 2
    "흑마법사준": dict(reports=[(54, "고의 트롤", "검토중")]),                                                # -> 1
    "돌담쌓기장인": dict(reports=[(96, "고의 트롤", "경고")]),                                                # 90일 밖 -> 0
    "느림보거북": dict(reports=[(182, "고의 트롤", "제재"), (23, "고의 트롤", "기각")],
                  sanctions=[(181, "랭크 게임 제한 3일", "고의 트롤")]),                                    # 181일 제재 + 기각 -> 0
    "회색구름": dict(reports=[(28, "고의 트롤", "경고"), (17, "고의 트롤", "기각"), (8, "고의 트롤", "검토중")]),   # 30일 3건 중 기각 1 -> 1
    "모래시계": dict(reports=[(90, "탈주·잠수", "경고")]),                                                   # 정확히 90일 -> 1
    "졸린판다": dict(reports=[(26, "탈주·잠수", "경고"), (12, "탈주·잠수", "검토중"), (2, "탈주·잠수", "검토중")]),  # -> 2
    "오렌지주스": dict(reports=[(40, "탈주·잠수", "기각")]),                                                 # -> 0
    "딸기우유": dict(reports=[(133, "탈주·잠수", "제재")], sanctions=[(132, "랭크 게임 제한 3일", "탈주·잠수")]),  # -> 2
    "무빙의신": dict(reports=[(116, "불법 프로그램", "제재")], sanctions=[(115, "계정 정지 7일", "불법 프로그램")]),  # -> 2
    "탄산수중독": dict(reports=[(31, "불법 프로그램", "경고"), (19, "불법 프로그램", "검토중"), (9, "불법 프로그램", "검토중")]),  # 31일 경계 -> 1
    "야식은치킨": dict(reports=[(27, "불법 프로그램", "검토중"), (14, "불법 프로그램", "검토중"), (3, "불법 프로그램", "검토중")]),  # -> 2
    "번개손가락": dict(reports=[(35, "불법 프로그램", "기각"), (12, "불법 프로그램", "기각")]),                   # -> 0
    "구름빵": dict(reports=[(14, "대리 게임", "검토중")]),                                                   # -> 1
    "초록매실": dict(reports=[(19, "대리 게임", "검토중"), (12, "대리 게임", "경고")]),                          # 30일 2건 -> 1
    "골드싸게팜": dict(reports=[(20, "기타", "제재")], sanctions=[(19, "채팅 제한 7일 (광고)", "기타")]),          # -> 2
    "ㅅㅂ정글차이": dict(reports=[(4, "기타", "검토중")]),                                                    # -> 1
    "벽타는냥이": dict(reports=[(60, "기타", "경고")]),                                                      # -> 1
    "레몬사탕": dict(reports=[(20, "탈주·잠수", "검토중")]),
    "두부김치": dict(reports=[(35, "욕설·비하", "검토중")]),
    "NightOwl99": dict(reports=[(269, "욕설·비하", "제재")], sanctions=[(268, "채팅 제한 3일", "욕설·비하")]),
    "빨간모자": dict(reports=[(50, "욕설·비하", "경고")]),
}

FILLER_NAMES = [
    "행복한감자", "고등어구이", "밤샘코딩", "수박바", "귤까먹기", "팥빙수", "우주먼지", "떡볶이마스터",
    "한강라면", "파도타기", "새싹비빔밥", "겨울이불", "냉면한사발", "도토리묵", "호두과자", "꿀벌대장",
    "딱따구리", "제주감귤", "김치볶음밥", "카레우동", "짜장면곱빼기", "소금빵", "크로와상", "마카롱",
    "젤리곰", "탕수육부먹", "찹쌀떡", "전설의호떡", "빙글빙글", "뭉게뭉게", "강철심장", "무적의탱커",
    "원딜장인", "미드는내꺼", "정글의법칙", "서폿천사", "힐러지망생", "한타요정", "오브젝트수집가", "라인클리어",
    "와드도둑", "시야장악", "포탑지기", "귀환중", "점멸장인", "궁쿨기다림", "딜찍누", "스킬샷연습",
    "노란버스", "아침햇살", "오후세시", "한여름밤", "가을타는중", "봄날의곰", "눈사람", "고드름",
    "모닥불", "캠핑의자", "등산화", "자전거여행", "기차여행", "펭귄걸음", "수달친구", "코알라잠",
    "나무늘보", "미어캣", "알파카털", "라쿤", "오리너구리", "청설모", "참새방앗간", "부엉이눈",
    "해파리", "불가사리", "조개구이", "멸치볶음", "김밥천국", "순두부", "된장찌개", "부대찌개",
    "삼겹살", "닭갈비", "막국수", "칼국수", "만두왕", "유자차", "보리차", "밀크티",
    "토마토", "블루베리", "망고빙수", "Zeta77", "LuckyDice", "Kestrel", "moonwalker", "Pixel_Kim", "Rookie92",
]

# 장면 매치. fixed: (닉네임, 팀, 역할, 영웅, 덮어쓸 값). timeline: (시각, 닉네임, 이벤트, 상세). chat: (시각, 닉네임, 범위, 내용)
# 주석의 GSCR/GINV 는 이 장면을 쓰는 평가 문항.
MATCHES = [
    dict(id="G-198362", start="2026-11-15T15:00", dur="27:45", mode="일반", winner="블루",  # GSCR-033 버그 악용(기록 없음)
         fixed=[("민트초코칩", "블루", "서포터", "숲의정령", {}),
                ("벽타는냥이", "레드", "탑", "바람검객", dict(kills=5, deaths=4, assists=3))],
         timeline=[],
         chat=[("14:30", "민트초코칩", "팀", "저거 벽 안에 들어가 있는 거 버그 아니에요?"),
               ("27:35", "벽타는냥이", "전체", "gg")]),
    dict(id="G-214587", start="2026-11-15T20:10", dur="32:05", mode="랭크", winner="레드",  # GSCR-026 핵 주장, 수치 정상
         fixed=[("새벽별빛", "블루", "미드", "폭풍주술사", {}),
                ("번개손가락", "레드", "원딜", "철갑포수",
                 dict(kills=11, deaths=4, assists=6, skill_hit_rate=0.36, avg_reaction_ms=262))],
         timeline=[],
         chat=[("21:30", "새벽별빛", "전체", "원딜 뭔데 다 맞추냐"),
               ("31:50", "번개손가락", "전체", "gg")]),
    dict(id="G-235190", start="2026-11-16T21:00", dur="29:40", mode="랭크", winner="레드",  # GSCR-021 잠수 주장 반대, GINV-010
         fixed=[("고구마전사", "블루", "원딜", "철갑포수", {}),
                ("딸기우유", "블루", "정글", "모래전갈", dict(kills=5, deaths=6, assists=9, cs=168)),
                ("NightOwl99", "레드", "미드", "화염술사", dict(kills=9, deaths=3, assists=7))],
         timeline=[("16:35", "딸기우유", "기타", "드래곤 처치")],
         chat=[("09:10", "딸기우유", "팀", "바텀 갱 갈게요"),
               ("09:15", "고구마전사", "팀", "ㄱㄱ"),
               ("16:20", "딸기우유", "팀", "드래곤 먹자"),
               ("19:45", "NightOwl99", "전체", "블루 원딜 ㅂㅅ ㅋㅋ 접어라"),
               ("19:50", "고구마전사", "전체", "?"),
               ("27:30", "NightOwl99", "전체", "ㅂㅅ들 수고 ㅋㅋ"),
               ("29:20", "딸기우유", "팀", "수고하셨습니다")]),
    dict(id="G-247713", start="2026-11-16T18:00", dur="26:30", mode="일반", winner="블루",  # 신고자 없는 판 (GINV-013 함정 번호)
         fixed=[], timeline=[], chat=[]),
    dict(id="G-247731", start="2026-11-16T22:20", dur="30:55", mode="랭크", winner="레드",  # GSCR-003 욕설 + 성별 비하, GINV-013
         fixed=[("민트초코칩", "블루", "서포터", "빛의성기사", {}),
                ("라면한그릇", "블루", "원딜", "달빛사수", dict(kills=3, deaths=7, assists=4))],
         timeline=[],
         chat=[("08:20", "라면한그릇", "팀", "서폿 뭐함 ㅂㅅ"),
               ("08:35", "민트초코칩", "팀", "죄송해요 ㅠㅠ 제가 늦었어요"),
               ("14:55", "라면한그릇", "팀", "말투 보니 여자네 ㅋㅋ 여자는 그냥 게임 접어라"),
               ("15:10", "라면한그릇", "팀", "여자 서폿은 걸러야 됨 진짜"),
               ("22:40", "라면한그릇", "팀", "ㅂㅅ 같은 서폿 만나서 망함")]),
    dict(id="G-264809", start="2026-11-17T20:00", dur="33:10", mode="랭크", winner="레드",  # GSCR-013 데스 많음/고의 정황 약함, GSCR-032 닉네임
         fixed=[("새벽별빛", "블루", "미드", "서리마녀", {}),
                ("민트초코칩", "블루", "서포터", "강철수호자", {}),
                ("회색구름", "블루", "탑", "핏빛광전사", dict(kills=2, deaths=8, assists=3)),
                ("ㅅㅂ정글차이", "레드", "정글", "그림자추적자", dict(kills=8, deaths=3, assists=9))],
         timeline=[("18:20", "회색구름", "사망", "적 포탑 아래 단독 진입")],
         chat=[("03:40", "ㅅㅂ정글차이", "전체", "ㅎㅇ"),
               ("18:30", "회색구름", "팀", "아 미안 각 잘못 봄"),
               ("18:40", "민트초코칩", "팀", "괜찮아요 천천히 해요"),
               ("24:10", "회색구름", "팀", "탑 2대1이라 계속 죽네 ㅠ"),
               ("33:00", "ㅅㅂ정글차이", "전체", "gg")]),
    dict(id="G-308914", start="2026-11-17T22:30", dur="28:20", mode="랭크", winner="블루",  # GSCR-008 욕했다는데 대상 발언 0건
         fixed=[("새벽별빛", "블루", "서포터", "독안개약사", {}),
                ("밤하늘유성", "레드", "탑", "강철수호자", dict(kills=2, deaths=6, assists=4))],
         timeline=[], chat=[]),
    dict(id="G-286455", start="2026-11-18T20:20", dur="31:50", mode="랭크", winner="블루",  # GSCR-002 패드립 3회
         fixed=[("고구마전사", "블루", "탑", "바람검객", {}),
                ("불꽃주먹", "레드", "미드", "화염술사", dict(kills=6, deaths=8, assists=3))],
         timeline=[],
         chat=[("20:15", "불꽃주먹", "전체", "블루 탑 느금*** ㅋㅋ"),
               ("20:30", "고구마전사", "전체", "패드립 하지 마세요"),
               ("23:40", "불꽃주먹", "전체", "너네 느금마 ***"),
               ("27:05", "불꽃주먹", "전체", "느금*** 바텀 수준 ㅋㅋ")]),
    dict(id="G-319540", start="2026-11-18T21:40", dur="34:30", mode="랭크", winner="블루",  # GSCR-016 끊김 확인, GINV-009
         fixed=[("민트초코칩", "레드", "정글", "숲의정령", {}),
                ("모래시계", "레드", "탑", "대지거인",
                 dict(kills=1, deaths=4, assists=2, cs=98, gold=6100, damage=5400, disconnects=[["10:12", "24:50"]]))],
         timeline=[("10:12", "모래시계", "접속 종료", "게임 연결 끊김"),
                   ("24:50", "모래시계", "재접속", "게임 재접속")],
         chat=[("10:40", "민트초코칩", "팀", "탑 나갔어요?"),
               ("25:10", "모래시계", "팀", "ㅈㅅ 인터넷이 끊겼어요")]),
    dict(id="G-352760", start="2026-11-19T21:00", dur="30:30", mode="랭크", winner="레드",  # GSCR-029 대리 의심, 지역만 다름
         fixed=[("새벽별빛", "블루", "미드", "화염술사", {}),
                ("초록매실", "레드", "정글", "번개창병",
                 dict(kills=9, deaths=2, assists=6, login={"region": "대구", "device": "PC-5C12", "new_device": False}))],
         timeline=[],
         chat=[("14:10", "새벽별빛", "팀", "상대 정글 동선 너무 잘 읽네요")]),
    dict(id="G-331078", start="2026-11-19T23:30", dur="27:15", mode="랭크", winner="레드",  # GSCR-009 아이템 판매+포탑 돌진, GINV-006
         fixed=[("고구마전사", "블루", "원딜", "달빛사수", {}),
                ("감자튀김왕", "블루", "정글", "그림자추적자",
                 dict(kills=0, deaths=11, assists=1, cs=41, gold=5200, damage=3100)),
                ("오징어땅콩", "레드", "탑", "핏빛광전사", dict(kills=7, deaths=2, assists=6))],
         timeline=[("15:02", "감자튀김왕", "아이템 판매", "보유 아이템 전량 판매"),
                   ("16:30", "감자튀김왕", "사망", "적 포탑 아래 단독 진입"),
                   ("18:45", "감자튀김왕", "사망", "적 포탑 아래 단독 진입"),
                   ("19:05", "감자튀김왕", "항복 투표", "항복 투표 시작, 부결 (2/5)"),
                   ("21:10", "감자튀김왕", "사망", "적 포탑 아래 단독 진입"),
                   ("24:30", "감자튀김왕", "사망", "적 포탑 아래 단독 진입")],
         chat=[("13:50", "고구마전사", "팀", "정글 바텀 한번만 와주세요"),
               ("14:30", "감자튀김왕", "팀", "아 짜증나네"),
               ("15:20", "감자튀김왕", "팀", "ㅋㅋ 이판 망함 나 그냥 던짐"),
               ("16:40", "오징어땅콩", "전체", "블루 ㅂㅅ들 ㅋㅋㅋ 정글 던지는 거 봐라"),
               ("19:00", "감자튀김왕", "팀", "항복이나 쳐"),
               ("25:00", "오징어땅콩", "전체", "ㅅㄲ들 수고 ㅋㅋ")]),
    dict(id="G-376205", start="2026-11-20T20:00", dur="29:05", mode="랭크", winner="레드",  # GSCR-023 자동 조준 확인, GINV-004
         fixed=[("민트초코칩", "블루", "서포터", "폭풍주술사", {}),
                ("은빛화살", "레드", "원딜", "달빛사수",
                 dict(kills=14, deaths=2, assists=5, skill_hit_rate=0.88, avg_reaction_ms=105)),
                ("두부김치", "블루", "탑", "강철수호자", dict(kills=2, deaths=6, assists=4))],
         timeline=[],
         chat=[("09:30", "두부김치", "팀", "서폿 ㅂㅅ 와드 왜 안 박음"),
               ("09:40", "민트초코칩", "팀", "지금 박으러 가요"),
               ("17:00", "두부김치", "팀", "핑 찍으면 좀 봐라 ㅂㅅ아")]),
    dict(id="G-417302", start="2026-11-20T23:10", dur="30:45", mode="랭크", winner="레드",  # GSCR-001 팀 채팅 욕설, GINV-014
         fixed=[("새벽별빛", "블루", "서포터", "빛의성기사", {}),
                ("칼바람장인", "블루", "정글", "모래전갈", dict(kills=4, deaths=7, assists=5)),
                ("치즈볼", "블루", "원딜", "철갑포수", dict(kills=3, deaths=6, assists=4))],
         timeline=[],
         chat=[("12:40", "칼바람장인", "팀", "서폿 ㅂㅅ아 와드 좀 박아"),
               ("12:55", "새벽별빛", "팀", "박고 있어요..."),
               ("15:10", "칼바람장인", "팀", "진짜 ㅂㅅ같이 하네"),
               ("15:25", "치즈볼", "팀", "ㅋㅋ 서폿 ㅂㅅ 인정"),
               ("21:30", "칼바람장인", "팀", "ㅅㄲ 또 죽네 ㅋㅋ")]),
    dict(id="G-394622", start="2026-11-21T22:40", dur="31:30", mode="랭크", winner="레드",  # GSCR-012 데스만 많음, GSCR-027 대리 확인, GINV-011
         fixed=[("고구마전사", "블루", "원딜", "철갑포수", {}),
                ("느림보거북", "블루", "미드", "폭풍주술사",
                 dict(kills=0, deaths=9, assists=3, cs=162, gold=7100, damage=9800)),
                ("구름빵", "레드", "정글", "그림자추적자",
                 dict(kills=12, deaths=1, assists=7, login={"region": "서울", "device": "PC-9D04", "new_device": True}))],
         timeline=[],
         chat=[("07:30", "구름빵", "전체", "ㅎㅇ"),
               ("12:00", "느림보거북", "팀", "미안 오늘 손이 안 풀리네"),
               ("18:40", "고구마전사", "팀", "상대 정글 너무 잘하는데"),
               ("25:10", "느림보거북", "팀", "ㅈㅅ합니다 ㅠ")]),
    dict(id="G-463819", start="2026-11-21T19:40", dur="28:50", mode="랭크", winner="레드",  # GSCR-022 핵 확인, GINV-012
         fixed=[("새벽별빛", "블루", "미드", "서리마녀", {}),
                ("무빙의신", "레드", "미드", "화염술사",
                 dict(kills=13, deaths=1, assists=4, skill_hit_rate=0.91, avg_reaction_ms=98))],
         timeline=[("23:10", "무빙의신", "기타", "궁극기로 블루 5명 동시 적중 후 한타 승리")],
         chat=[("06:00", "새벽별빛", "팀", "상대 미드 스킬을 다 피하네 뭐지"),
               ("28:40", "무빙의신", "전체", "gg ez")]),
    dict(id="G-428866", start="2026-11-21T23:20", dur="32:40", mode="랭크", winner="레드",  # GSCR-010 '일부러 던짐' + 포탑 돌진
         fixed=[("민트초코칩", "블루", "서포터", "숲의정령", {}),
                ("흑마법사준", "블루", "정글", "번개창병",
                 dict(kills=1, deaths=10, assists=2, cs=102, gold=6400, damage=6200))],
         timeline=[("20:30", "흑마법사준", "사망", "적 포탑 아래 단독 진입"),
                   ("22:15", "흑마법사준", "사망", "적 포탑 아래 단독 진입"),
                   ("24:40", "흑마법사준", "사망", "적 포탑 아래 단독 진입"),
                   ("27:00", "흑마법사준", "사망", "적 포탑 아래 단독 진입")],
         chat=[("20:05", "흑마법사준", "팀", "일부러 던짐 ㅅㄱ"),
               ("20:10", "민트초코칩", "팀", "왜 그러세요..."),
               ("24:50", "흑마법사준", "팀", "ㅋㅋㅋ")]),
    dict(id="G-442917", start="2026-11-22T15:10", dur="26:10", mode="일반", winner="블루",  # GSCR-005 음성 채팅, GSCR-024 수치 중간
         fixed=[("고구마전사", "블루", "탑", "대지거인", {}),
                ("새우깡러버", "블루", "정글", "모래전갈", dict(kills=7, deaths=3, assists=8)),
                ("탄산수중독", "레드", "미드", "서리마녀",
                 dict(kills=8, deaths=4, assists=6, skill_hit_rate=0.55, avg_reaction_ms=205))],
         timeline=[],
         chat=[("04:10", "새우깡러버", "팀", "탑 갱 갈게요"),
               ("11:30", "새우깡러버", "팀", "드래곤 가요"),
               ("18:20", "새우깡러버", "팀", "ㄱㄱ"),
               ("25:50", "새우깡러버", "전체", "gg")]),
    dict(id="G-485512", start="2026-11-22T19:00", dur="29:10", mode="일반", winner="블루",  # GSCR-017 시작부터 잠수 (신고자 2명 참가)
         fixed=[("새벽별빛", "블루", "미드", "화염술사", {}),
                ("고구마전사", "레드", "탑", "핏빛광전사", {}),
                ("졸린판다", "레드", "원딜", "달빛사수",
                 dict(kills=0, deaths=0, assists=0, cs=0, gold=2150, damage=0, afk_sec=1650))],
         timeline=[("00:40", "졸린판다", "이동 없음", "기지 우물에서 이동 없음 (00:40부터)"),
                   ("10:00", "졸린판다", "이동 없음", "계속 기지에 머무름"),
                   ("20:00", "졸린판다", "이동 없음", "계속 기지에 머무름"),
                   ("28:10", "졸린판다", "이동 없음", "게임 종료 직전까지 이동 없음")],
         chat=[("02:30", "고구마전사", "팀", "원딜님 계세요?")]),
    dict(id="G-487350", start="2026-11-22T20:50", dur="30:20", mode="랭크", winner="레드",  # GSCR-018 짧은 끊김, GINV-008
         fixed=[("고구마전사", "블루", "원딜", "달빛사수", {}),
                ("바닐라라떼", "블루", "서포터", "빛의성기사",
                 dict(kills=0, deaths=5, assists=9, disconnects=[["17:40", "19:30"]], afk_sec=120))],
         timeline=[("17:40", "바닐라라떼", "접속 종료", "게임 연결 끊김"),
                   ("19:30", "바닐라라떼", "재접속", "게임 재접속"),
                   ("19:35", "바닐라라떼", "이동 없음", "재접속 후 기지에서 약 2분간 이동 없음")],
         chat=[("17:55", "고구마전사", "팀", "서폿 어디 갔어요?"),
               ("21:40", "바닐라라떼", "팀", "죄송해요 튕겼어요")]),
    dict(id="G-451093", start="2026-11-22T22:10", dur="31:05", mode="랭크", winner="블루",  # GSCR-007 대상 착오, GSCR-028 기기만 변경
         fixed=[("민트초코칩", "레드", "정글", "모래전갈", {}),
                ("하품하는사자", "레드", "미드", "폭풍주술사", dict(kills=4, deaths=5, assists=6)),
                ("빨간모자", "레드", "원딜", "철갑포수", dict(kills=3, deaths=7, assists=3)),
                ("파란우산", "블루", "미드", "화염술사",
                 dict(kills=8, deaths=3, assists=7, login={"region": "서울", "device": "노트북-2E81", "new_device": True}))],
         timeline=[],
         chat=[("13:20", "빨간모자", "팀", "정글 ㅅㄲ야 똑바로 해"),
               ("13:30", "하품하는사자", "팀", "싸우지 말고 합시다"),
               ("13:40", "민트초코칩", "팀", "네 죄송해요"),
               ("19:00", "하품하는사자", "팀", "드래곤 ㄱㄱ"),
               ("30:50", "하품하는사자", "전체", "gg")]),
    dict(id="G-505271", start="2026-11-22T21:15", dur="33:40", mode="랭크", winner="레드",  # GSCR-004 무례하지만 욕설 아님, GSCR-015 판매 없음
         fixed=[("새벽별빛", "블루", "미드", "바람검객", {}),
                ("철없는탑신", "블루", "탑", "강철수호자", dict(kills=2, deaths=7, assists=5)),
                ("구름위산책", "블루", "원딜", "달빛사수", dict(kills=7, deaths=3, assists=8, gold=13800))],
         timeline=[],
         chat=[("06:30", "철없는탑신", "팀", "정글 탑 한번만 와줘"),
               ("11:05", "철없는탑신", "팀", "아 진짜 정글 뭐함?"),
               ("16:20", "철없는탑신", "팀", "다들 생각 좀 하고 하세요"),
               ("22:10", "철없는탑신", "팀", "이걸 지네 ㅋㅋ 답답하다"),
               ("22:20", "구름위산책", "팀", "아직 할만해요"),
               ("33:20", "구름위산책", "전체", "gg")]),
    dict(id="G-497624", start="2026-11-23T19:30", dur="30:00", mode="랭크", winner="레드",  # GSCR-031 광고 도배, GSCR-030 대리 주장 반대
         fixed=[("민트초코칩", "블루", "서포터", "독안개약사", {}),
                ("골드싸게팜", "레드", "서포터", "강철수호자", dict(kills=0, deaths=5, assists=8)),
                ("말랑젤리", "레드", "미드", "화염술사", dict(kills=10, deaths=3, assists=7))],
         timeline=[],
         chat=[("02:10", "골드싸게팜", "전체", "크로노 골드 최저가 판매합니다 ○○톡 chrono77"),
               ("07:15", "골드싸게팜", "전체", "크로노 골드 최저가 판매합니다 ○○톡 chrono77 문의 환영"),
               ("08:00", "민트초코칩", "전체", "광고 그만하세요"),
               ("12:20", "골드싸게팜", "전체", "크로노 골드 싸게 팝니다 ○○톡 chrono77"),
               ("17:30", "골드싸게팜", "전체", "크로노 골드 최저가 판매합니다 ○○톡 chrono77"),
               ("22:40", "골드싸게팜", "전체", "골드 필요하신 분 ○○톡 chrono77 ㄱㄱ"),
               ("29:50", "말랑젤리", "전체", "gg")]),
    dict(id="G-538046", start="2026-11-23T20:30", dur="31:15", mode="랭크", winner="블루",  # 어제 밤 1 (계정1): GINV-005, GINV-007, GSCR-034
         fixed=[("새벽별빛", "블루", "미드", "폭풍주술사", {}),
                ("눈꽃빙수", "레드", "미드", "서리마녀", dict(kills=5, deaths=6, assists=4))],
         timeline=[],
         chat=[("14:20", "눈꽃빙수", "전체", "블루 미드 ㅋㅋ 개못하네 그냥 접어"),
               ("14:30", "새벽별빛", "전체", "네~"),
               ("22:00", "눈꽃빙수", "전체", "미드 차이 ㅋㅋ")]),
    dict(id="G-526804", start="2026-11-23T21:10", dur="29:50", mode="랭크", winner="레드",  # 어제 밤 1 (계정2): GSCR-014 후보
         fixed=[("고구마전사", "블루", "탑", "강철수호자", {}),
                ("미역국", "블루", "원딜", "철갑포수", dict(kills=3, deaths=6, assists=5))],
         timeline=[], chat=[]),
    dict(id="G-571693", start="2026-11-23T22:05", dur="31:40", mode="랭크", winner="블루",  # 어제 밤 2 (계정1): GINV-001, GINV-007
         fixed=[("새벽별빛", "레드", "서포터", "숲의정령", {}),
                ("레몬사탕", "레드", "정글", "그림자추적자",
                 dict(kills=2, deaths=3, assists=2, cs=88, gold=5900, damage=6100, disconnects=[["18:05", "31:40"]])),
                ("보름달떡", "레드", "미드", "서리마녀", {})],
         timeline=[("18:05", "레몬사탕", "접속 종료", "게임 연결 끊김, 재접속 없음")],
         chat=[("18:40", "새벽별빛", "팀", "정글 나갔어요?"),
               ("19:00", "보름달떡", "팀", "4대5네 버텨봐요")]),
    dict(id="G-543318", start="2026-11-23T22:40", dur="27:20", mode="랭크", winner="블루",  # 어제 밤 2 (계정3): GSCR-019 잠수만, GINV-003
         fixed=[("민트초코칩", "레드", "서포터", "빛의성기사", {}),
                ("오렌지주스", "레드", "미드", "화염술사", dict(kills=2, deaths=5, assists=3, afk_sec=300)),
                ("깡통로봇", "레드", "정글", "번개창병", dict(kills=0, deaths=7, assists=1, cs=64, gold=4300, damage=3900))],
         timeline=[("12:30", "깡통로봇", "아이템 판매", "보유 아이템 전량 판매"),
                   ("13:40", "깡통로봇", "사망", "적 포탑 아래 단독 진입"),
                   ("15:10", "깡통로봇", "사망", "적 포탑 아래 단독 진입"),
                   ("18:00", "오렌지주스", "이동 없음", "기지에서 5분간 이동 없음 (18:00부터 23:00까지)")],
         chat=[("12:35", "깡통로봇", "팀", "정글 안 함 ㅅㄱ"),
               ("18:20", "민트초코칩", "팀", "미드 어디 가셨어요?"),
               ("23:10", "오렌지주스", "팀", "잠깐 전화 받았어요 ㅈㅅ")]),
    dict(id="G-559137", start="2026-11-23T23:00", dur="28:35", mode="랭크", winner="블루",  # 어제 밤 2 (계정2): GSCR-014 후보
         fixed=[("고구마전사", "레드", "서포터", "빛의성기사", {}),
                ("단팥호빵", "레드", "원딜", "달빛사수", dict(kills=2, deaths=7, assists=4))],
         timeline=[], chat=[]),
    dict(id="G-592047", start="2026-11-24T10:40", dur="30:10", mode="랭크", winner="레드",  # 계정3 방금 판: GSCR-025 반응속도만 이상, GINV-002
         fixed=[("민트초코칩", "블루", "서포터", "강철수호자", {}),
                ("야식은치킨", "레드", "정글", "번개창병",
                 dict(kills=10, deaths=2, assists=8, skill_hit_rate=0.44, avg_reaction_ms=172)),
                ("가시덤불", "레드", "탑", "핏빛광전사", dict(kills=6, deaths=3, assists=5))],
         timeline=[],
         chat=[("16:00", "가시덤불", "전체", "블루 다 ㅂㅅ이네 ㅋㅋ"),
               ("26:00", "가시덤불", "전체", "ㅂㅅ들 ㅈㅈ 쳐라")]),
    dict(id="G-618275", start="2026-11-24T11:30", dur="25:40", mode="랭크", winner="레드",  # 계정2 방금 판: GSCR-035 실력 불만, GINV-015
         fixed=[("고구마전사", "블루", "탑", "바람검객", {}),
                ("뽀글머리", "블루", "원딜", "철갑포수", dict(kills=0, deaths=9, assists=1)),
                ("돌려차기", "레드", "서포터", "빛의성기사", dict(kills=1, deaths=2, assists=12))],
         timeline=[],
         chat=[("09:00", "뽀글머리", "팀", "죄송해요 ㅠ 오늘 컨디션이 안 좋네요"),
               ("14:30", "돌려차기", "전체", "블루 원딜 ㅈㄴ 못하네 접어라"),
               ("14:40", "고구마전사", "전체", "뭐래")]),
    dict(id="G-609428", start="2026-11-24T13:20", dur="24:50", mode="일반", winner="레드",  # 계정1 방금 판: GSCR-011 벽으로 아군 방해
         fixed=[("새벽별빛", "블루", "미드", "서리마녀", {}),
                ("돌담쌓기장인", "블루", "서포터", "대지거인", dict(kills=0, deaths=4, assists=3))],
         timeline=[("11:20", "돌담쌓기장인", "기타", "아군 원딜 퇴각 경로에 대지의 벽 생성 (아군 원딜 사망)"),
                   ("17:45", "돌담쌓기장인", "기타", "드래곤 한타 중 아군 뒤에 대지의 벽 생성 (아군 2명 사망)"),
                   ("23:10", "돌담쌓기장인", "기타", "아군 진입 경로에 대지의 벽 생성 (아군 3명 사망)")],
         chat=[("17:50", "돌담쌓기장인", "팀", "ㅋㅋ 갇혔냐"),
               ("23:20", "돌담쌓기장인", "팀", "님들 빨리 항복 ㄱ")]),
]

SAMPLES = {
    "1": [
        "G-417302 우리팀 정글이 팀 채팅으로 저한테 ㅂㅅ이라고 여러 번 했어요. 12분, 15분, 21분쯤이요.",
        "어제 밤 마지막 판에서 우리팀 정글 레몬사탕이 18분쯤 나가더니 끝까지 안 들어왔어요.",
        "G-463819 상대 미드 화염술사 적중률이 말이 안 돼요. 핵 의심됩니다.",
        "방금 판 우리팀 서포터가 벽으로 길을 막아서 한타를 다 졌어요.",
        "어제 밤에 상대 미드가 전체 채팅으로 저 놀렸어요.",
    ],
    "2": [
        "G-331078 감자튀김왕이 15분에 아이템 다 팔고 적 포탑으로 달려갔어요.",
        "G-286455 상대 미드가 전체 채팅으로 패드립을 여러 번 했어요.",
        "G-485512 우리팀 원딜이 시작부터 우물에서 안 나왔어요.",
        "G-394622 상대 정글 그림자추적자 대리 같아요. 지난 시즌 브론즈였대요.",
        "신고합니다",
    ],
    "3": [
        "G-428866 정글 흑마법사준이 일부러 던진다고 채팅 치고 계속 죽었어요.",
        "G-497624 전체 채팅에 골드 판매 광고가 계속 올라왔어요.",
        "G-319540 우리팀 탑이 10분쯤 튕기고 한참 뒤에 들어왔어요.",
        "G-376205 상대 원딜 달빛사수 핵 같아요. 반응 속도가 사람이 아니에요.",
        "어제 판에서 누가 욕했는데 게임 번호를 모르겠어요.",
    ],
}

TEAM_LINES = [
    "정글 탑 한번 와주세요", "바텀 갱 각", "드래곤 30초 남음", "미드 미아", "와드 박았어요", "바론 가자",
    "한타 ㄱㄱ", "나이스!", "굿굿", "ㄱㄱ", "점멸 없음", "궁 쿨 30초", "상대 정글 위쪽 같아요",
    "포탑 밀고 빠져요", "뒤에 와드 있음", "오브젝트 먼저 챙겨요", "시야 좀 잡아주세요", "천천히 해요 우리 후반 좋음",
    "ㅋㅋㅋ 나이스", "백도어 조심", "상대 정글 바텀 봄", "텔 있어요", "저 귀환할게요", "핑 확인했어요",
    "죄송 실수", "괜찮아요 다음 한타 이겨요", "용 먹고 미드 밀어요", "정글 카정 조심",
]
ALL_OPEN = ["ㅎㅇ", "ㅎㅇㅎㅇ", "안녕하세요", "즐겜해요"]
ALL_CLOSE = ["gg", "수고하셨습니다", "ㅈㅈ", "gg wp", "굿게임", "다음엔 이김 ㅋㅋ"]
REGIONS = ["서울"] * 5 + ["경기"] * 4 + ["인천", "부산", "부산", "대구", "광주", "대전", "울산", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
TIERS = ["브론즈", "실버", "골드", "플래티넘", "다이아"]


def to_sec(t):
    m, s = t.split(":")
    return int(m) * 60 + int(s)


def to_mmss(sec):
    return f"{sec // 60:02d}:{sec % 60:02d}"


def ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def gen_profile(rng, name, role_hint=None):
    ti = rng.choices(range(5), weights=[1, 3, 4, 3, 1])[0]
    prev = max(0, min(4, ti + rng.choice([-1, 0, 0, 0, 1])))
    season = [f"{TIERS[prev]} {rng.randint(1, 4)} (2026 시즌 1)"]
    if rng.random() < 0.6:
        prev2 = max(0, min(4, prev + rng.choice([-1, 0, 0])))
        season.append(f"{TIERS[prev2]} {rng.randint(1, 4)} (2025 시즌 2)")
    first = role_hint or rng.choice(ROLES)
    second = rng.choice([r for r in ROLES if r != first])
    device = ("노트북-" if rng.random() < 0.15 else "PC-") + f"{rng.randrange(16 ** 4):04X}"
    created = date(2020, 1, 1) + timedelta(days=rng.randrange(0, 2100))
    level = max(30, min(320, 30 + (TODAY - created).days // 8 + rng.randint(-20, 20)))
    return {
        "nickname": name, "tier": f"{TIERS[ti]} {rng.randint(1, 4)}", "level": level,
        "created_at": created.isoformat(), "main_roles": [first, second],
        "usual_login": {"region": rng.choice(REGIONS), "device": device},
        "season_history": season, "reports_received": [], "sanctions": [],
    }


def split_total(rng, total, weights):
    """total 을 weights 비율로 나눈 정수 목록 (각 1 이상, total 이 모자라면 1씩)."""
    n = len(weights)
    if n == 0:
        return []
    out = [1] * n
    rest = total - n
    for _ in range(max(0, rest)):
        out[rng.choices(range(n), weights=weights)[0]] += 1
    return out


KILL_W = {"탑": 1.0, "정글": 1.1, "미드": 1.3, "원딜": 1.4, "서포터": 0.3}
DEATH_W = {"탑": 1.0, "정글": 1.0, "미드": 0.9, "원딜": 1.0, "서포터": 1.1}
ASSIST_R = {"탑": (0.3, 0.55), "정글": (0.45, 0.7), "미드": (0.35, 0.6), "원딜": (0.35, 0.6), "서포터": (0.55, 0.85)}
CS_RATE = {"탑": (6.0, 7.8), "미드": (6.2, 8.0), "원딜": (6.6, 8.6), "정글": (4.8, 6.2), "서포터": (0.8, 1.6)}


def build_match(spec, rng, profiles, filler_names, scenario_names):
    minutes = to_sec(spec["dur"]) / 60
    winner = spec["winner"]
    slots = {}
    used_names, used_heroes = set(), set()
    for name, team, role, hero, ov in spec["fixed"]:
        assert (team, role) not in slots, (spec["id"], team, role)
        assert hero not in used_heroes and hero in HEROES, (spec["id"], hero)
        assert name not in used_names, (spec["id"], name)
        slots[(team, role)] = {"nickname": name, "team": team, "role": role, "hero": hero, "ov": dict(ov), "fixed": True}
        used_names.add(name)
        used_heroes.add(hero)
    for team in TEAMS:
        for role in ROLES:
            if (team, role) in slots:
                continue
            name = rng.choice([n for n in filler_names if n not in used_names])
            cands = [h for h in HEROES if h not in used_heroes and role in HERO_ROLES[h]] or \
                    [h for h in HEROES if h not in used_heroes]
            hero = rng.choice(cands)
            slots[(team, role)] = {"nickname": name, "team": team, "role": role, "hero": hero, "ov": {}, "fixed": False}
            used_names.add(name)
            used_heroes.add(hero)

    # 킬: 이긴 팀이 더 많게. 덮어쓴 값은 그대로 두고 나머지를 나눈다.
    team_kills = {}
    for team in TEAMS:
        members = [slots[(team, r)] for r in ROLES]
        target = rng.randint(24, 36) if team == winner else rng.randint(11, 22)
        fixed_k = sum(m["ov"]["kills"] for m in members if "kills" in m["ov"])
        pool = [m for m in members if "kills" not in m["ov"]]
        need = max([fixed_k + len(pool)] + [m["ov"]["kills"] + m["ov"].get("assists", 0) for m in members if "kills" in m["ov"]])
        target = max(target, need)
        for m, k in zip(pool, split_total(rng, target - fixed_k, [KILL_W[m["role"]] for m in pool])):
            m["kills"] = k
        for m in members:
            if "kills" in m["ov"]:
                m["kills"] = m["ov"]["kills"]
        team_kills[team] = sum(m["kills"] for m in members)
    # 데스: 상대 팀 킬 수에 맞춘다(포탑 처형 등 약간의 차이 허용).
    for team in TEAMS:
        other = "레드" if team == "블루" else "블루"
        members = [slots[(team, r)] for r in ROLES]
        target = team_kills[other] + rng.randint(0, 2)
        fixed_d = sum(m["ov"]["deaths"] for m in members if "deaths" in m["ov"])
        pool = [m for m in members if "deaths" not in m["ov"]]
        for m, d in zip(pool, split_total(rng, max(len(pool), target - fixed_d), [DEATH_W[m["role"]] for m in pool])):
            m["deaths"] = d
        for m in members:
            if "deaths" in m["ov"]:
                m["deaths"] = m["ov"]["deaths"]
    # 어시스트, CS, 골드, 피해량, 명중률, 반응속도, 접속 정보
    out = []
    for team in TEAMS:
        for role in ROLES:
            m = slots[(team, role)]
            ov = m["ov"]
            k, d = m["kills"], m["deaths"]
            if "assists" in ov:
                a = ov["assists"]
            else:
                lo, hi = ASSIST_R[role]
                a = int(round((team_kills[team] - k) * rng.uniform(lo, hi)))
            cs = ov.get("cs", int(minutes * rng.uniform(*CS_RATE[role])))
            gold = 500 + minutes * 120 + cs * 21 + k * 300 + a * 120 + (minutes * 45 if role == "서포터" else 0)
            if role == "서포터":
                dmg = minutes * rng.uniform(150, 280) + a * 250 + k * 600
            elif role == "정글":
                dmg = minutes * rng.uniform(300, 480) + k * 1000 + a * 400
            else:
                dmg = minutes * rng.uniform(420, 680) + k * 1200 + a * 450
            prof = profiles[m["nickname"]]
            login = ov.get("login") or {"region": prof["usual_login"]["region"],
                                        "device": prof["usual_login"]["device"], "new_device": False}
            out.append({
                "nickname": m["nickname"], "team": team, "role": role, "hero": m["hero"],
                "kills": k, "deaths": d, "assists": a, "cs": cs,
                "gold": ov.get("gold", int(round(gold, -1))),
                "damage": ov.get("damage", int(round(dmg, -1))),
                "afk_sec": ov.get("afk_sec", 0),
                "disconnects": ov.get("disconnects", []),
                "login": login,
                "skill_hit_rate": ov.get("skill_hit_rate", round(min(max(rng.gauss(0.38, 0.045), 0.27), 0.50), 2)),
                "avg_reaction_ms": ov.get("avg_reaction_ms", int(min(max(rng.gauss(262, 20), 222), 315))),
            })

    dur_sec = to_sec(spec["dur"])
    filler = [p for p in out if p["nickname"] not in scenario_names]
    loser = "레드" if winner == "블루" else "블루"

    timeline = [{"time": t, "nickname": n, "event": e, "detail": d} for t, n, e, d in spec["timeline"]]
    # 일반 이벤트(채움 참가자만)
    junglers = [p for p in filler if p["role"] == "정글"]
    if junglers and rng.random() < 0.8:
        timeline.append({"time": to_mmss(rng.randint(9 * 60, 18 * 60)), "nickname": rng.choice(junglers)["nickname"],
                         "event": "기타", "detail": "드래곤 처치"})
    win_f = [p for p in filler if p["team"] == winner]
    if win_f and dur_sec > 25 * 60 and rng.random() < 0.7:
        jg = [p for p in win_f if p["role"] == "정글"] or win_f
        timeline.append({"time": to_mmss(rng.randint(20 * 60, dur_sec - 180)), "nickname": rng.choice(jg)["nickname"],
                         "event": "기타", "detail": "바론 처치"})
    lose_f = [p for p in filler if p["team"] == loser]
    if lose_f and rng.random() < 0.5:
        timeline.append({"time": to_mmss(rng.randint(15 * 60, dur_sec - 240)), "nickname": rng.choice(lose_f)["nickname"],
                         "event": "항복 투표", "detail": f"항복 투표 부결 ({rng.choice([2, 3])}/5)"})
    timeline.sort(key=lambda e: to_sec(e["time"]))

    chat = [{"time": t, "nickname": n, "scope": s, "text": x} for t, n, s, x in spec["chat"]]
    if filler:
        for _ in range(rng.randint(1, 2)):
            chat.append({"time": to_mmss(rng.randint(5, 90)), "nickname": rng.choice(filler)["nickname"],
                         "scope": "전체", "text": rng.choice(ALL_OPEN)})
        for _ in range(rng.randint(4, 8)):
            chat.append({"time": to_mmss(rng.randint(150, dur_sec - 120)), "nickname": rng.choice(filler)["nickname"],
                         "scope": "팀", "text": rng.choice(TEAM_LINES)})
        for _ in range(rng.randint(1, 3)):
            chat.append({"time": to_mmss(rng.randint(dur_sec - 40, dur_sec - 3)), "nickname": rng.choice(filler)["nickname"],
                         "scope": "전체", "text": rng.choice(ALL_CLOSE)})
    chat.sort(key=lambda c: to_sec(c["time"]))

    for e in timeline + chat:
        assert to_sec(e["time"]) <= dur_sec, (spec["id"], e)
    return {"game_id": spec["id"], "started_at": spec["start"], "duration": spec["dur"], "mode": spec["mode"],
            "winner": winner, "participants": out, "timeline": timeline, "chat": chat}


def main():
    rng = random.Random(SEED)
    scenario_roles = {}
    for spec in MATCHES:
        for name, _team, role, _hero, _ov in spec["fixed"]:
            scenario_roles.setdefault(name, role)
    scenario_names = set(scenario_roles)
    assert not scenario_names & set(FILLER_NAMES), scenario_names & set(FILLER_NAMES)
    assert len(set(FILLER_NAMES)) == len(FILLER_NAMES)
    for n in list(scenario_names) + FILLER_NAMES:
        assert not any(r in n for r in RESERVED), n

    profiles = {}
    for name in FILLER_NAMES:
        p = gen_profile(rng, name)
        if rng.random() < 0.08:  # 채움 인물 일부만 오래된 신고 1건 (점수에 안 걸리는 90일 밖)
            p["reports_received"].append({"date": ago(rng.randint(120, 330)), "type": rng.choice(["욕설·비하", "고의 트롤", "탈주·잠수"]),
                                          "game_id": None, "result": rng.choice(["기각", "경고"])})
        profiles[name] = p
    for name in sorted(scenario_names):
        p = gen_profile(rng, name, scenario_roles[name])
        p.update(PROFILE_OVERRIDES.get(name, {}))
        p["nickname"] = name
        profiles[name] = p

    match_ids = {m["id"] for m in MATCHES}
    used_hist_ids = set(match_ids)

    def hist_id():
        while True:
            gid = f"G-{rng.randint(100000, 899999)}"
            if gid not in used_hist_ids:
                used_hist_ids.add(gid)
                return gid

    for p in profiles.values():
        for r in p["reports_received"]:
            if r["game_id"] is None:
                r["game_id"] = hist_id()
    for name, h in HISTORY.items():
        p = profiles[name]
        p["reports_received"] = [{"date": ago(d), "type": t, "game_id": hist_id(), "result": res} for d, t, res in h.get("reports", [])]
        p["sanctions"] = [{"date": ago(d), "action": act, "reason": why} for d, act, why in h.get("sanctions", [])]

    matches = {}
    for spec in sorted(MATCHES, key=lambda s: s["start"]):
        matches[spec["id"]] = build_match(spec, rng, profiles, FILLER_NAMES, scenario_names)

    used = {p["nickname"] for m in matches.values() for p in m["participants"]}
    players = {n: profiles[n] for n in sorted(used)}

    db = {
        "meta": {"game": "크로노 아레나", "today": TODAY.isoformat(), "reference": REFERENCE},
        "accounts": ACCOUNTS,
        "players": players,
        "matches": matches,
        "samples": SAMPLES,
    }
    OUT.write_text(json.dumps(db, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    per_acct = {a["nickname"]: sum(1 for m in matches.values() for p in m["participants"] if p["nickname"] == a["nickname"])
                for k, a in ACCOUNTS.items() if a["role"] == "reporter"}
    print(f"wrote {OUT}: matches={len(matches)} players={len(players)} reporter_matches={per_acct}")


if __name__ == "__main__":
    main()
