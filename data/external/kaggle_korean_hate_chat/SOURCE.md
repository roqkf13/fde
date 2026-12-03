# 한국어 채팅 욕설 분류 데이터 (Kaggle tanat05/korean-hate-chat-data) — head sample

- https://www.kaggle.com/datasets/tanat05/korean-hate-chat-data (CC BY-NC-SA 4.0; updated 2026-01-31; non-commercial only)
- Description: 14,879,962 Korean chat sentences from online communities, game chats etc.; label 1 = profanity, 0 = normal; first-pass labels by the korcen library, then manual correction by one person.
- IMPORTANT: the CURRENT version contains only `message.jsonl` (12,732 B) which is actually an EMPTY .docx (kept here as `message.jsonl_actually_empty_docx.zip`, no text runs). The real data is in dataset version 7: `data.tsv` 814,685,916 B (`?datasetVersionNumber=7`).
- Download date: 2026-11-26
## Files
- `data_v7_head_first2MB.tsv` — first 2 MiB of v7 data.tsv (served uncompressed); 39,687 lines; columns message_content, label; head counts 0 = 38,075, 1 = 1,612. Contains Discord-style `<@id>` mentions.
WARNING: Korean profanity/sexual content.
