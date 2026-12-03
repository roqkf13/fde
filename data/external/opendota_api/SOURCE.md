# OpenDota API — live sample matches

- Source: https://api.opendota.com/api (no API key used). Docs: https://docs.opendota.com/
- Download date: 2026-11-26
- License/terms: not verified in-session (OpenDota pages are JS-rendered). The OpenDota-derived Kaggle dump `devinanzelmo/dota-2-matches` is CC BY-SA 4.0.
- Rate limit observed in response headers (no key): `x-rate-limit-remaining-minute: 59` (=60/min) and `x-rate-limit-remaining-day: 2999` (=3000/day).
- Calls made (8 total): /parsedMatches, /matches/<id> x4, /explorer (count), /schema, /publicMatches.

## Files
- `match_9105836793.json`, `match_9105837545.json`, `match_9105840561.json` — parsed matches (od_data.has_parsed=true), picked from `/api/parsedMatches` on 2026-11-26 (start_time ~1795667000 = 2026-11-26 UTC). All Turbo (game_mode 23, lobby_type 0).
  - Top-level keys include `chat`, `objectives`, `teamfights`, `players`, `radiant_gold_adv`, `all_word_counts`, `my_word_counts`, `pauses`, `picks_bans`, `replay_url`.
  - `chat[]` items: `{time, type ('chat'|'chatwheel'), key (text), slot, player_slot}` — no speaker name; join to `players[].personaname` via `player_slot`.
  - `players[]` (≈150 keys): kills/deaths/assists, last_hits, gold_per_min, hero_damage, `leaver_status`, `abandons`, `connection_log`, `kills_log`, `purchase_log`, `actions`, `actions_per_min`, `lane_pos`, `life_state`, `hero_hits`, `ability_uses`, `rank_tier`, `computed_mmr`, `personaname`, `account_id`.
- `match_9105847102_unparsed.json` — a match from `/api/publicMatches` that was NOT parsed: `chat`=null, `objectives`=null, but `players[].leaver_status` present (63 player keys).

Contains real public in-game persona names (personaname) and Steam account_ids. Do not republish as-is.
