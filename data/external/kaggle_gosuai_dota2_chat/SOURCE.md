# GOSU.AI Dota 2 Game Chats (Kaggle romovpa/gosuai-dota-2-game-chats) — head sample

- Page: https://www.kaggle.com/datasets/romovpa/gosuai-dota-2-game-chats (owner Peter Romov; updated 2018-02-18)
- License: "Unknown" on Kaggle (no explicit license)
- Download date: 2026-11-26 (anonymous Kaggle download endpoint)
- Full file: dota2_chat_messages.csv 818,389,912 bytes; description: chats of almost 1M public matchmaking matches, used to train the "Roflan bot"; "completely Not Safe For Work".

## Files
- `sample_messages.txt` (full; 1.9 KB)
- `dota2_chat_messages_head.csv.gz` — first ~10 MB of dota2_chat_messages.csv (HTTP Range on the first 4 MiB of the compressed download + raw-deflate decode). 280,819 rows, 12,587 matches. Columns: match (re-indexed id, not a Valve match id), time (s), slot (0–9), text. No player stats.
WARNING: NSFW; Russian (Cyrillic ~34% of sampled lines) and English mixed.
