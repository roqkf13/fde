# jeffdoesmath/cs2-anticheat-raw (HF) — per-player aim features

- https://huggingface.co/datasets/jeffdoesmath/cs2-anticheat-raw (created 2026-02-24; no README, no license stated)
- Download date: 2026-11-26
## Files
- `all_player_summaries.parquet` (full, 1.38 MB): 7,944 player rows over 795 demos (317 `cheat_*`, 478 `clean_*` — same split as CS2CD, so very likely derived from it). Columns: demo_file, steamid (Player_N), map ('unknown'), has_cheater_in_match, is_cheater (1,309 True), n_ticks, angular-velocity stats av_mean..av_max/skewness/kurtosis, snap_count_99/999, snap_rate_99, R_bar, mean_gaze_xyz, jerk_mean/std/max, pct_moving, pct_knife.
- Not downloaded: gaze_vectors/ (795 parquet files, ~2,084 MB).
