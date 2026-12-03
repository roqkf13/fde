# KOLD: Korean Offensive Language Dataset (EMNLP 2022) — v1

- 출처: https://github.com/boychaboy/KOLD (`data/kold_v1.json`은 Git LFS — https://media.githubusercontent.com/media/boychaboy/KOLD/main/data/kold_v1.json 으로 받음). HF 미러: https://huggingface.co/datasets/nayohan/KOLD
- 라이선스: **명시 없음** (GitHub 저장소·HF 미러 모두 license 표기 없음). README는 "공격적 언어를 자동 생성·게시하는 학습 데이터로 쓰지 말 것"을 요구.
- 다운로드 날짜: 2026-11-26
- 파일:
  - `kold_v1_compact.jsonl` — **원본에서 파생**: 40,429행 전부, 필드 guid/source/date/title/comment/OFF/TGT/GRP/OFF_span/TGT_span + `raw_off_votes`(주석자 3명의 offensiveness 투표). 원본 `raw_labels`의 인덱스·target_group 상세는 용량(원본 32.8MB) 때문에 뺐다.
  - `README.md` — 원본 README 사본
- 원본 전체(32.8MB)는 저장하지 않았다. 필요하면 위 media URL에서 다시 받는다.
- ⚠️ 혐오·욕설 원문 포함.
