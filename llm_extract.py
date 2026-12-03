import os
import random

import anthropic
from dotenv import load_dotenv

load_dotenv()

SYSTEM_PROMPT = """당신은 회사 IT 헬프데스크 담당자입니다.
들어온 IT 문의에서 자산번호(asset_id), 운영체제(os), 증상, 이 세 가지 정보를 찾아 정리하세요.
문의에 없는 정보는 추측하지 말고 문의에 나와 있지 않다고 말하세요.
답변은 표, 목록, JSON 같은 형식 없이 자연스러운 문장으로 쓰세요."""

# 정보가 일부 빠진 문의도 섞여 있는 IT 문의 샘플
INQUIRIES = [
    "자산번호 NB-0392 노트북이 오늘 아침부터 부팅 중에 파란 화면이 뜨면서 계속 재시작됩니다. Windows 11 쓰고 있어요.",
    "맥북(자산번호 MB-1147)에서 슬랙 알림이 안 와요. macOS 14 Sonoma입니다.",
    "우분투 22.04 개발 서버 SRV-0058에 SSH 접속이 자꾸 끊겨요.",
    "PC-2210 컴퓨터가 너무 느려졌습니다. 윈도우 10이고 켜는 데만 10분 걸려요.",
    "회사 노트북에서 VPN이 안 붙어요. 윈도우 11이에요.",
    "NB-0821 노트북 화면이 깜빡거립니다. OS는 잘 모르겠어요.",
    "프린터에서 인쇄하면 글자가 다 깨져 나와요.",
    "제 컴퓨터가 이상해요. 확인 좀 부탁드립니다.",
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
