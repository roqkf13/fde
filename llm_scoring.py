import os
import random

import anthropic
from dotenv import load_dotenv

load_dotenv()

SYSTEM_PROMPT = """당신은 회사 IT 헬프데스크의 문의 품질 평가자입니다.
들어온 IT 문의가 담당자가 바로 처리할 수 있을 만큼 정보가 충분한지, 정보 완성도를 0점에서 2점 사이로 평가하세요.
0점은 정보가 거의 없는 경우, 1점은 일부 정보만 있어 추가 확인이 필요한 경우, 2점은 바로 처리할 수 있을 만큼 충분한 경우입니다.
점수와 그렇게 판단한 이유를 알아서 자연스럽게 설명하세요."""

# 정보 완성도가 제각각인 IT 문의 샘플
SAMPLES = [
    "안 돼요. 확인 좀 해주세요.",
    "컴퓨터가 이상해요.",
    "인터넷이 안 됩니다.",
    "VPN이 안 붙어요.",
    "메일이 안 보내져요. 오늘 아침부터 그런 것 같아요.",
    "공유 드라이브 권한을 신청하고 싶습니다. 마케팅팀 신규 입사자입니다.",
    "어제부터 사내 VPN(GlobalProtect)에 접속하면 '연결 시간 초과' 오류가 뜹니다. 재택근무 중이고 "
    "Windows 11 노트북, 집 와이파이를 쓰고 있으며 재부팅과 재설치는 해봤는데 동일합니다.",
    "마케팅팀 김지원 대리입니다. 다음 주 월요일부터 진행하는 캠페인 때문에 공유 드라이브 "
    "'/marketing/2026-campaign' 폴더에 읽기·쓰기 권한이 필요합니다. 팀장님 승인은 받았고 "
    "승인 메일을 첨부합니다. 사번은 M20481입니다.",
    "회사 노트북(모델 ThinkPad T14, 자산번호 NB-0392)이 오늘 오전 9시경부터 부팅 중 "
    "파란 화면(CRITICAL_PROCESS_DIED)이 뜨고 계속 재시작됩니다. 어제 윈도우 업데이트를 했고, "
    "안전 모드도 진입되지 않습니다. 중요한 파일이 있어 급합니다.",
    "엑셀에서 피벗 테이블은 어떻게 만드나요? 버전은 Microsoft 365이고 매출 데이터를 월별로 요약하고 싶습니다.",
]

client = anthropic.Anthropic(api_key=os.environ["CLAUDE_API_KEY"])

sample = random.choice(SAMPLES)

response = client.messages.create(
    model="claude-haiku-5-5",
    max_tokens=16000,
    system=SYSTEM_PROMPT,
    messages=[{"role": "user", "content": sample}],
)

print(f"[문의] {sample}\n")

if response.stop_reason == "refusal":
    print("요청이 거절되었습니다:", response.stop_details)
else:
    for block in response.content:
        if block.type == "text":
            print(block.text)
