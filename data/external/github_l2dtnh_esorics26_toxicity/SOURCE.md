# L2DTnH — expert-labelled LoL chat (ESORICS 2026 "bot lane noob")

- Repo: https://github.com/irdin-pekaric/esorics26_toxicity (MIT; created 2026-03-15, pushed 2026-05-18). Files fetched at commit 66929d13e455d529f99feee2819374a60ecd6ad9 (the commit pinned by Juchen/league-toxicity-chat).
- Paper: Ave, Pekaric, Frohner, Apruzzese, ESORICS 2026, https://arxiv.org/abs/2604.10175
- Download date: 2026-11-26 (raw.githubusercontent.com)

## Files (semicolon-delimited, UTF-8 with BOM)
- `1_16000_chatlogs_original.csv` — 15,999 rows, 168 chatlogs; columns = Kaggle Tribunal chatlogs columns + `label` (0 = 13,773, 1 = 1,398 toxic, 2 = 828 [= rows dropped from the English-only file]).
- `2_16000_chatlogs_english_only_{train,test}_split.csv` — 12,136 / 3,035 rows.
- `3_16000_chatlogs_grouped_match_level.csv` — messages grouped per (chatlog, champion, association).
- `LICENSE` (MIT), `README.md`.
Rows are a subset of Kaggle simshengxue Tribunal chatlogs (same first rows, same chatlog_id 1).
WARNING: toxic content.
