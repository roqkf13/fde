# Kaggle "Dota 2 Matches" (devinanzelmo/dota-2-matches) — partial sample

- Page: https://www.kaggle.com/datasets/devinanzelmo/dota-2-matches  (owner Devin Anzelmo; last updated 2019-11-14, version 2)
- License: CC BY-SA 4.0 (Kaggle metadata `licenseName`)
- Download date: 2026-11-26. No Kaggle login: `https://www.kaggle.com/api/v1/datasets/download/devinanzelmo/dota-2-matches/<file>` returned 302 to an anonymous signed storage URL.
- Full dataset: 19 files, 1,411,281,355 bytes uncompressed (Kaggle metadata). 50,000 ranked matches from the OpenDota data dump, Nov 2015.

## Files here
- `chat.csv.zip` (19.3 MB; full file, chat.csv 52.7 MB uncompressed). Columns: match_id, key (text), slot (0–9; 0–4 Radiant, 5–9 Dire), time (s), unit (speaker in-game name). 1,439,488 rows over 49,772 matches.
- `match.csv.zip` (0.7 MB; full). 50,000 rows: match_id, start_time (2015-11-05..2015-11-18 UTC), duration, tower/barracks status, first_blood_time, game_mode (22 = 48,670; 2 = 1,330), radiant_win, negative_votes, positive_votes, cluster.
- `players_head.csv.gz` — FIRST PART ONLY of players.csv (129.9 MB full). Obtained by an HTTP Range request for the first 6 MiB of the compressed players.csv zip and raw-deflate stream decoding (no code from the file executed). 64,590 data lines = matches 0..6458 (last match incomplete — drop it). Columns include hero_id, player_slot, kills/deaths/assists, last_hits, gold_per_min, hero_damage, **leaver_status**, gold_abandon, unit_order_* action counts.
- `hero_names.csv` (full) — hero_id -> localized_name.

CONDA (usydnlp/CONDA) is a labelled subset of THIS dataset: CONDA matchId == match_id here (verified 1,454/1,457 sampled lines match on match_id+time+text).

WARNING: chat contains heavy profanity, slurs (racist/homophobic) — NSFW.
