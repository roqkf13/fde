import os

import anthropic
from dotenv import load_dotenv

load_dotenv()

client = anthropic.Anthropic(api_key=os.environ["CLAUDE_API_KEY"])

response = client.messages.create(
    model="claude-haiku-5-5",
    max_tokens=16000,
    messages=[{"role": "user", "content": "안녕하세요"}],
)

if response.stop_reason == "refusal":
    print("요청이 거절되었습니다:", response.stop_details)
else:
    for block in response.content:
        if block.type == "text":
            print(block.text)
