import os
import random

import anthropic
from dotenv import load_dotenv

load_dotenv()

# 분류 카테고리: 장애 / 권한 / 사용법 / 기타
SYSTEM_PROMPT = """당신은 회사 IT 헬프데스크 담당자입니다.
들어온 IT 문의를 읽고 다음 네 가지 중 하나로 분류하세요: 장애, 권한, 사용법, 기타.
- 장애: 시스템, 장비, 네트워크, 소프트웨어가 정상적으로 동작하지 않는 문제
- 권한: 계정, 접근 권한, 승인, 라이선스 부여 등과 관련된 요청
- 사용법: 기능이나 설정을 어떻게 쓰는지 묻는 질문
- 기타: 위 세 가지에 해당하지 않는 문의

답변은 표, 목록, 마크다운, JSON 같은 형식 없이 평범한 자연어 문장으로만 쓰세요.
어떤 분류인지와 그렇게 판단한 이유를 말하고, 이어서 문의자에게 도움이 될 간단한 안내를 한두 문장으로 덧붙이세요."""

# 미리 준비해 둔 IT 문의 목록
INQUIRIES = [
    "아침부터 사내 VPN에 접속이 안 돼요. 계속 연결 시간 초과가 뜹니다.",
    "신규 입사자인데 공유 드라이브 접근 권한을 받고 싶습니다.",
    "화상회의에서 화면 공유는 어떻게 하나요?",
    "메일 서버가 응답이 없어서 오전 내내 메일을 못 보내고 있어요.",
    "개발 서버에 SSH로 접속할 수 있게 권한을 열어주세요.",
    "엑셀에서 피벗 테이블 만드는 방법을 알려주세요.",
    "다음 주 회식 장소 추천 좀 해주실 수 있나요?",
    "회사 노트북이 부팅하다가 파란 화면이 뜨고 계속 재시작됩니다.",
    "프린터에서 스캔한 파일을 메일로 보내려면 어떻게 설정해야 하나요?",
    "퇴사하는 팀원의 계정을 비활성화하고 메일함 접근 권한을 제게 넘겨주세요.",
]

client = anthropic.Anthropic(api_key=os.environ["CLAUDE_API_KEY"])

inquiry = random.choice(INQUIRIES)

response = client.messages.create(
    model="claude-haiku-5-5",
    max_tokens=16000,
    system=SYSTEM_PROMPT,
    messages=[{"role": "user", "content": inquiry}],
)

print(f"[문의] {inquiry}\n")

if response.stop_reason == "refusal":
    print("요청이 거절되었습니다:", response.stop_details)
else:
    for block in response.content:
        if block.type == "text":
            print(block.text)
