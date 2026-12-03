# League of Legends Tribunal Chatlogs (Kaggle simshengxue/league-of-legends-tribunal-chatlogs) — head sample

- Page: https://www.kaggle.com/datasets/simshengxue/league-of-legends-tribunal-chatlogs (owner Sim Sheng Xue; updated 2020-09-26). License: "Unknown".
- Description: scraped from LoL Tribunal cases "before it was taken down"; ~10,000 cases; 1M+ chat messages.
- Full listing (Kaggle API, 2026-11-26): 9,370 `cases/N.txt` files (443 MB), `chatlogs.csv` 121,821,125 bytes, `input-data.json` 169,833,438 bytes. Total 735 MB.
- Download date: 2026-11-26 (anonymous Kaggle download endpoint + HTTP Range).

## Files
- `chatlogs_head.csv.gz` — first ~24.9 MB of chatlogs.csv (first 5 MiB of compressed download, raw-deflate decoded). 349,239 data lines = 2,059 complete chatlogs (drop the last, partial one). Columns: (index), message, association_to_offender (offender/ally/enemy), time (hh:mm:ss), case_total_reports, allied_report_count, enemy_report_count, most_common_report_reason, chatlog_id, champion_name.
- `input-data_head_partial.json.txt.gz` — first ~10.4 MB of input-data.json (truncated JSON; not parseable as a whole). Structure: {"Messages":[{IsToxic, IsAllChat, IsAlly, Content, ReferredChampions}, ...]}. Provenance of IsToxic unknown.
- No Tribunal verdict (punish/pardon) or match stats (KDA etc.) were observed in either file.
- Note: per-file download of `cases/N.txt` without URL-encoding the slash returned a Kaggle HTML page (deleted); `cases%2FN.txt` was not retried.
WARNING: real toxic chat incl. slurs; multilingual (EN plus DE/ES/etc.).
