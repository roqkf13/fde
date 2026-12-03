# CS2CD — Counter-Strike 2 Cheat Detection (HF CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection)

- https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection (CC-BY-4.0; created 2025-04-09, modified 2025-05-19; not gated)
- Data collection report: https://github.com/Pinkvinus/CS2-demo-scraper (Loo & Lužkov)
- Download date: 2026-11-26
- Full: 478 no_cheater_present + 317 with_cheater_present matches; each = events `.json` + ticks `.parquet` (README says `.csv.gz`, repo has `.parquet`). Sizes: json 1,233 MB + 582 MB; parquet 35,014 MB + 15,730 MB.
## Files (events JSON only)
- `with_cheater_present_287.json` (de_dust2, Silver IV, 4 labelled cheaters), `with_cheater_present_177.json` (de_mirage, 2 cheaters), `no_cheater_present_63.json`.
- Keys: `cheaters` [{steamid}], `CSstats_info` (map, server, avg_rank, match_making_type), event lists weapon_fire, player_hurt, player_death (headshot, distance, thrusmoke, attackerblind...), bullet_damage, player_disconnect (reason), rank_update, etc. Player ids anonymised (Player_1..10). chat_message removed by the authors.
