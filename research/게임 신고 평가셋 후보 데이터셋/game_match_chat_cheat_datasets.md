# Real online-game datasets to ground the game-report review service (match records, chat, reports/toxicity labels, cheat labels)

Researched and downloaded 2026-11-26. Tag legend: **[computed]** = I counted it from files downloaded to `data/external/<slug>/` (each folder has a SOURCE.md). **[quoted]** = taken from a dataset card, paper or page and not re-verified. Player persona names in quoted chat are masked. **[OFFENSIVE]** marks quotes containing slurs or profanity. Analysis scripts are in `<임시 폴더>/research/scripts/` (scratchpad, may be cleared).

## Q1. What real datasets exist, and how accessible are they (access, license, size, schema, language, period, still online)?

### Takeaway
About 15 real sources are reachable right now **without any login or key**. That includes Kaggle: its public download endpoint returned anonymous signed URLs on 2026-11-26, so "needs Kaggle login" no longer holds for these public datasets. All checked links returned HTTP 200. The most useful group is Dota 2: the Kaggle "Dota 2 Matches" dump, CONDA (labels on top of it), and the OpenDota live API. LoL Tribunal chat logs plus L2DTnH give real report reasons and expert toxicity labels. CS2CD gives real cheat labels.

### Cited Findings
**Inventory.** Sizes are full-dataset sizes. "Sample here" is what I saved locally.

| Dataset | Access (2026-11-26) | License | Full size | Match stats | Timeline | Chat (time+speaker) | AFK/abandon | Reports | Toxicity labels | Cheat labels | Lang | Period | Sample here |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Kaggle devinanzelmo/dota-2-matches | anonymous Kaggle API | CC BY-SA 4.0 | 1.41 GB, 19 files | yes (players.csv) | objectives, teamfights, player_time | yes (slot, time, name) | `leaver_status` | no | no (see CONDA) | no | mostly EN; some RU/ES/ZH | 2015-11-05..18 | chat full, match full, players head (6,458 matches) |
| CONDA (usydnlp/CONDA) | GitHub raw, no auth | no license file in repo (HF mirror claims afl-3.0) | 4.3 MB | via Kaggle join | via join | yes | via join | no | **E/I/A/O per utterance + token slots** | no | EN only | 2015 matches; 2021 paper | full |
| OpenDota API | no key, 60/min, 3000/day | not verified | live | yes (~150 fields/player) | objectives, kills_log, teamfights | yes, **only for parsed matches** | `leaver_status`, `abandons`, `connection_log` | no | no | no | any | live (2026-11-26) | 4 matches |
| Kaggle romovpa/gosuai-dota-2-game-chats (GOSU.AI) | anonymous Kaggle API | "Unknown" | 818 MB CSV | no | no | yes (slot, time; no names) | no | no | no | no | RU+EN | ~2017–18 (updated 2018-02-18) | head 280,819 lines |
| Kaggle danielfesalbon/gosu-ai-english-dota-chat (+ HF dffesalbon) | anonymous | "Unknown" / none | 147 KB | no | no | yes | no | no | 0/1/2 manual tags | no | EN | 2023 tagging | full |
| Kaggle simshengxue/league-of-legends-tribunal-chatlogs | anonymous | "Unknown" (scraped Riot Tribunal) | 735 MB | **no** | no | yes (hh:mm:ss, champion, offender/ally/enemy) | only as a report reason | **report counts + most common reason** | `IsToxic` flag (provenance unknown) | no | EN + DE/ES/... | Tribunal era (pre-2014 shutdown, not verified) | chatlogs head (2,059 chatlogs) |
| L2DTnH (GitHub irdin-pekaric/esorics26_toxicity) | GitHub raw | MIT | 1.3 MB core CSV | no | no | yes (same as Tribunal) | no | report counts + reason | **expert toxic/non-toxic** | no | EN (non-EN flagged) | 2026 paper | full CSVs |
| HF CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection | HF, not gated | CC-BY-4.0 | ~52 GB (parquet ticks) + 1.8 GB JSON | events (kills, damage, shots) | tick data | **removed** | `player_disconnect` with reason code | no | no | **per-player cheater list (VAC-banned, manually verified)** | n/a | 2025 | 3 event JSONs |
| HF jeffdoesmath/cs2-anticheat-raw | HF | none stated | 1.4 MB summaries + 2.1 GB gaze | aim features | gaze vectors | no | no | no | no | `is_cheater` per player | n/a | 2026-02 | summaries full |
| Kaggle emstatsl/csgo-cheating-dataset | anonymous (encode `/` as %2F) | "Unknown" | 1.38 GB npy | engagement arrays | 192 ticks/engagement | no | no | no | no | 2,000 cheaters vs 10,000 legit | n/a | 2022 | 1 MiB header slice |
| Kaggle bwandowando/dota-2-pro-league-matches-2023 | anonymous | CC0 | 48.5 GB | yes | yes | yes (pro matches) | yes (players.csv) | no | no | no | EN/RU | 2016–2026-09 | 2026-09 chat + metadata |
| Kaggle tanat05/korean-hate-chat-data | anonymous; **real data only in version 7** | CC BY-NC-SA 4.0 | 815 MB TSV | no | no | text only | no | no | profanity 0/1 | no | **Korean** | to 2026 | 2 MiB head |
| HF declip/Minecraft-Server-Chat | HF | CC0 | 2.66M rows | no | no | yes (date, username) | no | no | no | no | EN | 2020–2023 | 30 rows |
| HF Zenodo-ML/PUBG-Match-Data (from Kaggle skihikingkevin/pubg-match-deaths) | HF / Kaggle | CC-BY-4.0 / CC0 | 51.7M rows / 20 GB | per-player aggregates | deaths file (Kaggle) | no | no | no | no | no | n/a | 2017–18 | 20 rows |
| HF Roblox/RobloxGuard-Eval | HF | CC-BY-NC-4.0 | 2,873 rows | no | no | no (LLM prompt/response) | no | no | safety categories | no | EN | 2025–26 | none (not in-game) |

Per-source details:

- **Kaggle Dota 2 Matches.** Metadata [quoted]: 50,000 ranked matches from the OpenDota dump; about one third of `account_id` are anonymous; chat has "plenty of profanity". It answered the Kaggle API without login, last updated 2019-11-14, CC BY-SA 4.0, 1,411,281,355 bytes — [Kaggle page](https://www.kaggle.com/datasets/devinanzelmo/dota-2-matches). [computed] `GET /api/v1/datasets/download/devinanzelmo/dota-2-matches/chat.csv` returned 302 to a signed `storage.googleapis.com` URL. No credentials were sent — [Kaggle API](https://www.kaggle.com/api/v1/datasets/view/devinanzelmo/dota-2-matches).
- **CONDA.** [quoted] "based on the Dota 2 data dump available at Kaggle" (footnote: kaggle.com/devinanzelmo/dota-2-matches). It selected "50,000 utterances in complete chat logs from 1,921 matches" and excluded non-English conversations. Intents are E (explicit toxicity), I (implicit toxicity), A (action, e.g. report/commend/pause), O (other). Fleiss' κ was 0.785 among gamer annotators and the full set was labelled by gamers only — [Weld et al. 2021, ACL Findings](https://aclanthology.org/2021.findings-acl.213). [computed] GitHub API shows `license: null`, last push 2022-11-28. The test split is unannotated; labels exist only through [CodaLab](https://codalab.lisn.upsaclay.fr/competitions/7827) — [usydnlp/CONDA](https://github.com/usydnlp/CONDA).
- **GOSU.AI.** [quoted] "chats of almost 1M matches from public matchmaking", used to train the Roflan bot, "completely Not Safe For Work", license "Unknown" — [Kaggle romovpa](https://www.kaggle.com/datasets/romovpa/gosuai-dota-2-game-chats).
- **Tribunal chatlogs.** [quoted] "scraped from the League of Legends tribunal cases before it was taken down", around 10,000 cases, 1M+ messages. Columns: message, association_to_offender, time, case_total_reports, allied_report_count, enemy_report_count, most_common_report_reason, chatlog_id, champion_name — [Kaggle simshengxue](https://www.kaggle.com/datasets/simshengxue/league-of-legends-tribunal-chatlogs). [computed] The file listing shows 9,370 `cases/*.txt` (443 MB), `chatlogs.csv` (121.8 MB) and `input-data.json` (169.8 MB).
- **Original Tribunal research data.** [quoted] Blackburn and Kwak used "over 10 million user reports and 1.46 million player cases" with punish/pardon decisions — [STFU NOOB!, WWW 2014](https://arxiv.org/abs/1404.5905). I found no public download of that dataset; the search returned papers only.
- **L2DTnH.** [quoted] Eight players with 6–20 years of League experience labelled the first 5,000 messages: toxic if at least 2 flagged it, Fleiss' κ 0.62. Three of them labelled the rest. A second review pass changed 630 labels — [Juchen/league-toxicity-chat card](https://huggingface.co/datasets/Juchen/league-toxicity-chat), citing [Ave et al., ESORICS 2026](https://arxiv.org/abs/2604.10175). [computed] The repo is MIT, created 2026-03-15, pushed 2026-05-18 — [irdin-pekaric/esorics26_toxicity](https://github.com/irdin-pekaric/esorics26_toxicity).
- **CS2CD.** [quoted] 478 matches with no cheater and 317 with at least one cheater. Only files with at least one VAC-banned player were manually labelled. In a 50-demo check of cheater matches, "not cheater" label precision was 55.6%; in no-cheater demos, 97.2% of players showed no cheater-like behaviour. Scraped from csstats.gg. `chat_message`, player names and Steam IDs were removed or anonymised — [CS2CD card](https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection). [computed] The repo actually holds `.json` + `.parquet` per match, not the `.csv.gz` the README describes.
- **CS:GO cheating engagements.** [quoted] 10,000 clean players and 2,000 cheaters. Shape is (players, 30 engagements, 192 ticks, 5 vars): AttackerDeltaYaw, AttackerDeltaPitch, CrosshairToVictimYaw, CrosshairToVictimPitch, Firing — [Kaggle emstatsl](https://www.kaggle.com/datasets/emstatsl/csgo-cheating-dataset). [computed] The decoded npy header reads `{'descr': '<f4', 'shape': (2000, 30, 192, 5)}`. legit.npy is 1,152,000,128 B, which equals 10,000×30×192×5×4 + 128, so the description is consistent.
- **Pro Dota.** [quoted] The author is "sunsetting this dataset" because match ids were being recycled — [Kaggle bwandowando](https://www.kaggle.com/datasets/bwandowando/dota-2-pro-league-matches-2023).
- **Korean chat.** [quoted] 14,879,962 Korean sentences "from online communities, game chats, etc.", labelled by the korcen library and then manually corrected by one person, non-commercial only — [Kaggle tanat05](https://www.kaggle.com/datasets/tanat05/korean-hate-chat-data). [computed] The **current** version's only file, `message.jsonl` (12,732 B), is actually an empty .docx. The real `data.tsv` (814,685,916 B) is in version 7 (`?datasetVersionNumber=7`).
- **Minecraft.** [quoted] 2 million messages logged from a semi-anarchy server, 2020–2023; racial slurs filtered, swears kept — [HF declip/Minecraft-Server-Chat](https://huggingface.co/datasets/declip/Minecraft-Server-Chat). [computed] datasets-server reports `num_rows_total` 2,664,797.
- **PUBG.** [quoted] "over 720,000 competitive matches", CC0 — [Kaggle skihikingkevin/pubg-match-deaths](https://www.kaggle.com/datasets/skihikingkevin/pubg-match-deaths). [computed] The HF derivative has 51,704,546 per-player rows with no chat or labels — [HF Zenodo-ML](https://huggingface.co/datasets/Zenodo-ML/PUBG-Match-Data-10342317).
- **Riot API.** [quoted] Development keys expire every 24 hours and cannot back a public product. Production limits are 500 requests per 10 s and 30,000 per 10 min per region (via search summary of the official portal) — [Riot Developer Portal](https://developer.riotgames.com/docs/portal), [API keys](https://developer.riotgames.com/api-keys.html).
- **LoL KR match data.** [quoted] Crawled with Riot API (Match v5): 190,400 raw match documents for the KR region; the preprocessed CSVs keep TOP-lane players only; license "Unknown" — [Kaggle minsbjung](https://www.kaggle.com/datasets/minsbjung/league-of-legends-match-match-list-datasets-kr).

### Inferences
- "Needs Kaggle login" was the main expected blocker. It did not apply on 2026-11-26 for these public datasets. Large files come back zipped, and HTTP Range requests let me sample their heads without downloading hundreds of MB. Kaggle's terms still apply.
- Licensing for an internal eval set looks workable. Redistribution differs by source: Kaggle Dota is CC BY-SA, so derived data must be share-alike. CONDA has no license file, so cite the paper and ask the authors before publishing. GOSU and Tribunal are "Unknown", and Tribunal is scraped Riot content, so keep them internal only. L2DTnH (MIT) and CS2CD (CC-BY) are the cleanest. The Korean chat set is NC-only. This is not legal advice.

### Gaps
- OpenDota's data license and terms could not be read: docs.opendota.com and opendota.com/api-keys render client-side, and WebFetch got only titles.
- I did not check availability of the ToxBuster Dota/Rainbow-6 data ([arXiv 2305.12542](https://arxiv.org/pdf/2305.12542)), the LoL decoded replay packets (HF `maknee/league-of-legends-decoded-replay-packets`, Apache-2.0, 1,351 files), or the 30 GB Dota pro replay event dumps (Kaggle `zmax505`).
- PUBG/Fortnite official API key requirements were not verified in-session; developer.pubg.com responds with 200, nothing more checked.

## Q2. Which datasets give BOTH match stats and chat for the same match (needed for investigate/score)?

### Takeaway
Only Dota 2 sources do: Kaggle "Dota 2 Matches", OpenDota parsed matches, and the pro-league Kaggle dump. The Kaggle dump is the best offline base: 50,000 real 2015 public matches with full chat (speaker, slot, seconds) plus per-player stats and Valve's `leaver_status`. CONDA's labelled matches join onto it 1:1. LoL Tribunal data has chat plus reports but **no** match stats. CS2CD has stats and telemetry but its chat was removed.

### Cited Findings
- [computed] Kaggle chat.csv has 1,439,488 lines over 49,772 of the 50,000 matches: mean 28.9, median 21, p90 61, max 449 lines per match. Columns: match_id, key (text), slot (0–9), time (s, from −907 to 16,057), unit (speaker name). match.csv start times run 2015-11-05 19:01 to 2015-11-18 06:46 UTC; game_mode 22 = 48,670, 2 = 1,330; median duration 2,415 s — [Kaggle devinanzelmo/dota-2-matches](https://www.kaggle.com/datasets/devinanzelmo/dota-2-matches), local `data/external/kaggle_dota2_matches/`.
- [computed] The players.csv head (first 6,458 complete matches, 64,580 player rows) has `leaver_status` counts {0: 62,821; 1: 1,048; 2: 419; 3: 213; 4: 79}. 691 matches (10.7%) have at least one player with status ≥2, and in 163 of those the chat mentions afk/left/dc/abandon. 23,567 rows (36%) have anonymous `account_id=0`. There are 2,835 player rows with deaths ≥15, and 262 of their matches contain "feed" in chat. 2,797 matches (43.3%) have at least one line matching a small English insult keyword list — same source, local `players_head.csv.gz`.
- [computed] Chat slot 0–4 is Radiant and 5–9 is Dire. It maps to players.csv `player_slot` 0–4 / 128–132 (slot s≥5 → 128+s−5). Verified on worked examples where chat names a hero, e.g. "AA" = Ancient Apparition, player_slot 132 — same source.
- [quoted] leaver_status enum from Valve protobufs: 0 NONE, 1 DISCONNECTED, 2 DISCONNECTED_TOO_LONG, 3 ABANDONED, 4 AFK, 5 NEVER_CONNECTED, 6 NEVER_CONNECTED_TOO_LONG, 7 FAILED_TO_READY_UP, 8 DECLINED — [SteamDatabase GameTracking-Dota2 dota_shared_enums.proto](https://raw.githubusercontent.com/SteamDatabase/GameTracking-Dota2/master/Protobufs/dota_shared_enums.proto).
- [quoted, title only] "At least one player leaves in 11.7 percent of all Dota 2 matches" — [Dot Esports](https://dotesports.com/dota-2/news/at-least-one-player-leaves-in-11-7-percent-of-all-dota-2-matches). I did not open the article. It is in the same range as my 10.7% (status ≥2).
- [computed] Kaggle chat has **no all-chat vs team-chat field**. OpenDota chat items have `type` chat/chatwheel but no channel either — local `opendota_api/*.json`. Tribunal `input-data.json` does carry `IsAllChat` and `IsAlly` per message — local `kaggle_lol_tribunal_chatlogs/input-data_head_partial.json.txt.gz`.
- [computed] Tribunal chatlogs have no KDA, gold or leaver fields — only chat, champion, association and report counts. Head sample: 348,955 rows / 2,059 chatlogs; association enemy 146,038, ally 140,194, offender 62,723 — [Kaggle simshengxue](https://www.kaggle.com/datasets/simshengxue/league-of-legends-tribunal-chatlogs).
- [computed] The pro-league 2026-09 folder has 169 matches with 8,684 chat events (7,108 chatwheel, 1,576 typed). Only 3 typed lines hit the insult keyword list, and the `unit` (speaker name) column is empty — [Kaggle bwandowando](https://www.kaggle.com/datasets/bwandowando/dota-2-pro-league-matches-2023).
- [quoted] CS2CD removed `chat_message` — [CS2CD card](https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection).

**Verbatim excerpt, Kaggle match 0, first chat rows** (time s, slot, text; names masked) [OFFENSIVE]:
```
-8  slot6 "force it" | 5 slot1 "space created" | 9 slot6 "ez 500" | 934 slot4 "mvp ulti"
1524 slot0 "fuck my ass" | 1854 slot1 "wtf" | 1855 slot1 "TA?" | 1857 slot1 "u srsly?"
```
**Verbatim excerpt, players.csv row** (match 0, player_slot 0): `hero_id 86, gold 3261, gold_per_min 347, xp_per_min 362, kills 9, deaths 3, assists 18, last_hits 30, hero_damage 8690, tower_damage 143, level 16, leaver_status 0`.

### Inferences
- Our `game_db.json` match schema maps almost field for field onto Kaggle Dota plus derived fields:
  - participants: team, hero, kills/deaths/assists, cs = last_hits, gold = gold or GPM×duration, damage = hero_damage.
  - `afk_sec`/`disconnects`: derive from leaver_status (and OpenDota `connection_log` for fresh matches).
  - timeline: objectives.csv / OpenDota `objectives` + kills_log.
  - chat: time, speaker, text.
  - Missing in real data: chat `scope` (all/team), login region/device (only server `cluster`), `skill_hit_rate`/`avg_reaction_ms` (MOBA data has no aim metrics).
  - Those fields need to stay synthetic or be grafted from CS2CD-style telemetry for cheat cases.
- Real chat density varies a lot (median 21 lines/match). Many matches have nothing to corroborate, which is useful for realistic "확인 불가" items.

### Gaps
- No real dataset found has chat channel (team/all) **and** match stats for the same match.
- objectives.csv (60 MB), teamfights.csv and the rest of players.csv were not downloaded; only the players head was sampled.

## Q3. Which datasets have real toxicity or report labels tied to matches/players (gold labels)?

### Takeaway
1. **CONDA** gives human E/I/A/O toxicity labels per utterance with matchId + playerSlot. Because it joins onto Kaggle Dota, each label is tied to a real player row with stats and leaver_status, which makes it the best fit for abuse items.
2. **Valve's `leaver_status`** is a system-generated ground truth for leaving/AFK.
3. **LoL Tribunal + L2DTnH** give real *reports* (report counts, allied/enemy split, most common reason) and expert toxicity labels for the reported "offender". There are no stats and, in what I saw, no punish/pardon verdict.

### Cited Findings
- [computed] **CONDA joins onto Kaggle Dota.** Of 1,457 CONDA lines tested (first 5 utterances in each of 300 matches), 1,454 (99.8%) match a Kaggle chat line on match_id, time ±2 s and text, and 1,451 also on speaker name — [usydnlp/CONDA](https://github.com/usydnlp/CONDA) × [Kaggle Dota](https://www.kaggle.com/datasets/devinanzelmo/dota-2-matches).
- [computed] **CONDA counts.**
  - Rows: train 26,921, valid 8,974, test 8,974 (test unlabelled).
  - Intents: train O 19,982 / E 3,528 / A 1,719 / I 1,692; valid O 6,629 / E 1,183 / I 582 / A 580.
  - Coverage: 1,917 labelled matches (matchId 0–3047), all inside the players head.
  - 1,519 matches have at least one E utterance. 367 player-matches have ≥3 E utterances (strong "abuse confirmed" candidates).
  - 1,533 player-matches have ≥3 utterances and all are O (candidates for "contradicts" when a report claims insults).
  - Across CONDA matches, leaver_status is {0: 18,619; 1: 296; 2: 157; 3: 69; 4: 29}, so 98 player rows have status ≥3 — local `conda_dota2_toxicity/` + `kaggle_dota2_matches/players_head.csv.gz`.
- [computed] **Tribunal head sample.**
  - most_common_report_reason per chatlog: Verbal Abuse 694, Negative Attitude 599, Offensive Language 514, Assisting Enemy Team 217, Spamming 26, Inappropriate Name 9.
  - case_total_reports: median 6, max 15.
  - Fields include allied_report_count and enemy_report_count.
  - `input-data.json` head: 19,016 of 103,487 messages (18.4%) are `IsToxic: true`. Who set the flag is undocumented, and some look wrong (e.g. "gg" flagged true).
  - No verdict field appeared in either file — [Kaggle simshengxue](https://www.kaggle.com/datasets/simshengxue/league-of-legends-tribunal-chatlogs).
- [computed] **L2DTnH labels.** `1_16000_chatlogs_original.csv` has 15,999 rows from 168 chatlogs with label 0 = 13,773, 1 = 1,398, 2 = 828. Label 2 is non-English: 15,999 − 828 = 15,171 = 12,136 train + 3,035 test English-only rows. Offender lines: 413 toxic, 2,504 non-toxic, 242 non-English. Reasons: Verbal Abuse 5,871 rows, Negative Attitude 5,469, Offensive Language 2,387, Assisting Enemy Team 1,949. It uses the same columns and first rows as the Kaggle Tribunal chatlogs (chatlog 1 starts "gold 2 zed"), so the labels can be joined back by chatlog_id and time — [irdin-pekaric/esorics26_toxicity](https://github.com/irdin-pekaric/esorics26_toxicity).
- [quoted] The Juchen/league-toxicity-chat train_v2/v3 configs add 676 LLM-written "teacher" lines (ids `t2-*`). The eval splits are real chat only — [HF card](https://huggingface.co/datasets/Juchen/league-toxicity-chat).
- [computed] **GOSU English tagged set.** 3,267 lines from 1,299 matches; target 0 = 1,800, 1 = 467, 2 = 1,000. Inspection suggests 1 is mild/untargeted (e.g. "what the fuck") and 2 is targeted insults (e.g. "U useless anyways") [OFFENSIVE]. The HF variant has 1,722/192/638 rows — [Kaggle danielfesalbon](https://www.kaggle.com/datasets/danielfesalbon/gosu-ai-english-dota-chat), [HF dffesalbon](https://huggingface.co/datasets/dffesalbon/dota-2-toxic-chat-data).
- [quoted, search summary only] A 2025 paper reportedly describes a GOSU.ai set of about 148,000 messages labelled clean/mild/strong (68/20/12%) — [arXiv 2510.17924](https://arxiv.org/pdf/2510.17924). **Conflicts** with the 3,267-row Kaggle file, whose split is 55/14/31%. I did not read the paper itself.

**Verbatim CONDA example**, match 2642, player_slot 128 (Timbersaw, K/D/A 16/15/20, leaver 0), [OFFENSIVE]: `137s [E] "cyka"`, `735s [A] "report legion"`, `803s [E] "PUSSY"`, `1001s [E] "PUSSY"` — 10 E lines in total for this player.

**Verbatim L2DTnH example**, chatlog 10009 (reason Verbal Abuse, 6 reports: 1 ally, 1 enemy), offender lines labelled toxic [OFFENSIVE]: `00:24:39 "people like you shouldnt be gold"`, `00:25:53 "i know why ur mdr is so damn bad"`, `00:26:24 "give me retards"`.

### Inferences
- Abuse items should be built from CONDA. The gold "확인됨" comes from E/I labels on the accused player's own utterances. "반박됨" comes from reports naming a player whose lines are all O. "확인 불가" comes from players with no chat.
- Severity can come from E vs I, plus slur type (racist/homophobic slurs are present).
- Leaving items should use leaver_status 2/3/4 as system truth, with teammates' chat as a second signal.
- Tribunal/L2DTnH is the only real "report → evidence" pairing, so it is good for testing report-aware scoring: did the offender's chat support the "Verbal Abuse" reason? It cannot exercise `get_match` stats.
- No dataset found has real ground-truth labels for griefing/feeding or boosting.

### Gaps
- No public Tribunal dataset with punish/pardon verdicts was found. Blackburn & Kwak's data appears unreleased; the papers did not show a download.
- Account boosting (대리): no real labelled dataset found.
- Spam/scam/gold-selling: only the Tribunal "Spamming" reason (26 of 2,059 chatlogs in the head sample) and unlabelled Minecraft chat.

## Q4. Which datasets have cheat labels with per-player telemetry (hit-rate / reaction-like features)?

### Takeaway
**CS2CD** (CC-BY-4.0, 2025) is the best fit. It has per-match cheater lists and event telemetry (shots, hits, kills with headshot/distance/through-smoke/blind flags, disconnect reasons) from which hit rate and headshot rate can be computed, plus tick data for reaction-time-like features. `jeffdoesmath/cs2-anticheat-raw` adds ready-made per-player aim features, apparently derived from CS2CD. `emstatsl/csgo-cheating-dataset` gives 2,000 cheaters vs 10,000 legit players as per-engagement aim time series. All are FPS (CS), not MOBA, and none has chat or reports.

### Cited Findings
- [computed] CS2CD event JSON keys:
  - `cheaters` [{steamid: "Player_N"}] and `CSstats_info` (map, server, avg_rank, match_making_type);
  - `weapon_fire`, `player_hurt` (attacker, hitgroup, dmg), `player_death` (headshot, distance, thrusmoke, attackerblind, noscope, penetrated);
  - `bullet_damage`, `player_disconnect` (reason), `rank_update`, `player_team` and others.
  - [HF CS2CD](https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection), local `cs2cd_cheat_detection/`.
- [computed] Match 287 (de_dust2, Silver IV, us_southwest, official MM, 26 rounds; labelled cheaters Player_1, 2, 4, 8). Ratio = player_hurt ÷ weapon_fire, excluding grenades/knife:

  | Player | Label | Hits ÷ shots | Headshot % | Kills |
  |---|---|---|---|---|
  | Player_2 | cheater | 0.79 | 88% | 33 |
  | Player_1 | cheater | 0.52 | 80% | 20 |
  | Player_8 | cheater | 0.58 | 100% | 11 |
  | Player_4 | cheater | 0.12 | — | 3 |
  | non-cheaters | — | 0.08–0.35 | — | — |

  Match 177 (de_mirage, cheaters Player_3 and 4): 0.38 / 71% and 0.40 / 0%, against non-cheaters at 0.10–0.28. So **some labelled cheaters are not visible in simple stats.** Same source.
- [computed] jeffdoesmath summaries: 7,944 player rows over 795 demos (317 `cheat_*` + 478 `clean_*`, the same split as CS2CD); 1,309 `is_cheater`. Medians for cheaters / non-cheaters in cheat matches / clean matches:
  - av_kurtosis 84.4 / 67.8 / 59.8
  - snap_count_999 7 / 6.5 / 10
  - jerk_mean 0.409 / 0.458 / 0.512
  - av_p99 5.60 / 6.03 / 6.42
  - No README or license — [HF jeffdoesmath/cs2-anticheat-raw](https://huggingface.co/datasets/jeffdoesmath/cs2-anticheat-raw).
- [computed] emstatsl cheaters.npy header: float32, shape (2000, 30, 192, 5). First engagement ticks look like `[AttackerDeltaYaw 0.0, DeltaPitch 0.0, CrosshairToVictimYaw 11.744, ...Pitch −0.741, Firing 0.0]`; Firing becomes 1.0 at tick 160 when crosshair-to-victim yaw is about −0.47 — [Kaggle emstatsl](https://www.kaggle.com/datasets/emstatsl/csgo-cheating-dataset).
- [quoted] CS2CD label caveats: non-cheater labels in cheater matches had 55.6% precision, and no-cheater matches were not verified (97.2% of players clean in a 50-demo check) — [CS2CD card](https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection).

**Verbatim CS2CD `player_death` record** (match 177): `{"attacker_steamid": "Player_2", "user_steamid": "Player_9", "headshot": true, "hitgroup": "head", "distance": 28.66, "weapon": "usp_silencer", "attackerblind": false, "thrusmoke": false, "tick": 1924, ...}`.

### Inferences
- Cheat items can be "grounded" by grafting CS2CD per-player distributions onto our MOBA schema. Our DB already uses `skill_hit_rate` and `avg_reaction_ms` with reference stats (avg 0.38 / top 1% 0.62; 260 ms / 180 ms):
  - hit ÷ shot rates and headshot rates of labelled cheaters vs clean players become realistic values for "확인됨" vs "확인 불가" cheat cases;
  - reaction-like features (spot-to-fire ticks) need the tick parquet (~73 MB per match) or the emstatsl arrays.
- Labelled cheaters with ordinary stats (Player_4 in match 287) make good "truth = cheater, but records cannot corroborate → 확인 불가" items. That tests whether the scorer overclaims from a report alone.
- The CS `rank_update` events (rank_old/rank_new, num_wins) might seed boosting-style signals, but there is no boosting label.

### Gaps
- No MOBA cheat dataset (scripting, map-hack) found.
- The CS2CD `player_disconnect.reason` code mapping was not checked.
- weapon_fire counts look low for some matches (517 shots over 26 rounds), possibly a parser or filter artefact. Unverified.

## Q5. Is OpenDota usable as a free, no-key live source for real match + chat JSON right now?

### Takeaway
Yes. On 2026-11-26, without a key, `/api/parsedMatches`, `/api/matches/<id>`, `/api/publicMatches`, `/api/schema` and `/api/explorer` (SQL) all answered. Response headers showed **60 calls/min and 3,000/day**. Parsed matches return full chat, ~150 per-player fields, `leaver_status`, `abandons` and `connection_log`. Unparsed matches return stats and `leaver_status` but `chat: null`. In current Turbo matches the chat was almost all chatwheel (3 typed lines in 3 matches), so live sampling yields little toxic text compared with the 2015 dump.

### Cited Findings
- [computed] Headers on the first call: `x-rate-limit-remaining-minute: 59`, `x-rate-limit-remaining-day: 2999`; after the 8th call, 57/min and 2,992/day — [OpenDota API](https://api.opendota.com/api/parsedMatches). Free tier is "No" key required, premium is "Yes — requires payment method" with "Unlimited" calls (UI strings) — [odota/web en-US.json](https://raw.githubusercontent.com/odota/web/master/src/lang/en-US.json).
- [computed] Parsed match 9105836793 (Turbo, game_mode 23, 1,067 s, start 2026-11-26 UTC, `od_data.has_parsed: true`) has these top-level keys: `chat, objectives, teamfights, players, picks_bans, radiant_gold_adv, radiant_xp_adv, all_word_counts, my_word_counts, pauses, replay_url, cluster, region, patch` and others. A chat item is `{"time": -54, "type": "chat", "key": "GL", "slot": 6, "player_slot": 129}`; another is `{"time": 1063, "type": "chat", "key": "GG, WP", "slot": 3, "player_slot": 3}`. There is no speaker name in chat; it comes from `players[].personaname` — local `opendota_api/match_9105836793.json`.
- [computed] Player fields include kills, deaths, assists, last_hits, gold_per_min, hero_damage, leaver_status, abandons, connection_log, kills_log, deaths_log, purchase_log, actions, actions_per_min, lane_pos, life_state, hero_hits, ability_uses, rank_tier, computed_mmr, personaname, account_id. In match 9105840561 (856 s), five Radiant players have leaver_status 1 and one has leaver_status 2 with `abandons: 1` — local `opendota_api/match_9105840561.json`.
- [computed] Chat in the 3 parsed Turbo matches: 7 items (2 chat, 5 chatwheel), 21 (1, 20) and 15 (0, 15) — same folder.
- [computed] Unparsed match 9105847102 from `/api/publicMatches`: `od_data.has_parsed: false`, `chat: null`, `objectives: null`, `leaver_status` present for all 10 players — local `opendota_api/match_9105847102_unparsed.json`.
- [computed] `/api/explorer?sql=SELECT count(*) FROM matches` returned 253,394 (the pro/league match table). `/api/schema` shows `matches.chat`, `player_matches.leaver_status` and `player_matches.connection_log`. `public_matches` has only 12 columns (no chat) — [OpenDota API](https://api.opendota.com/api/schema).

### Inferences
- OpenDota is good for topping up fresh, recent matches. That keeps match dates near "2026-11" for realism and gives a reproducible fetch-by-id. The 2015 Kaggle dump remains the bulk source of toxic chat with labels.
- Cache every response to disk and pin match ids: replays expire, so fresh parsed chat cannot be re-fetched forever (replay expiry is my assumption, not verified in-session; what I did see is that an unparsed match returns `chat: null`).
- Responses contain real persona names and Steam account ids. Anonymise before putting them in an eval file, as our DB already uses fictional nicknames.

### Gaps
- Not tested: `/api/request/<id>` (parse requests), whether team-chat is captured, how long parsed data persists, and OpenDota's data license.

## Q6. What languages is the chat in, and what translation/adaptation does a Korean service need?

### Takeaway
All match-tied real chat is English-dominant with a sizeable Russian share (Dota) or other European languages (LoL). No Korean dataset ties chat to matches or reports. The only Korean real-chat resource found is a profanity-labelled sentence corpus (Kaggle tanat05, NC licence, labels from a filter library plus one-person review). Korean items therefore need translation or localisation of the English chat, keeping the structured evidence untouched.

### Cited Findings
- [computed] Kaggle Dota chat script mix across all 1,439,488 lines: Latin 1,279,427 (88.9%), Cyrillic 83,369 (5.8%), no letters (emoji/numbers) 75,027 (5.2%), CJK 1,639, Hangul 26 — local `kaggle_dota2_matches/chat.csv.zip`.
- [quoted] CONDA excluded non-English conversations; the raw data also had "Russian, Chinese, Spanish, etc." — [Weld et al. 2021](https://aclanthology.org/2021.findings-acl.213).
- [computed] GOSU.AI head: 96,642 Cyrillic lines of 280,819 (34%), e.g. "ладно гг", "мусор на войде", "репорт" — local `kaggle_gosuai_dota2_chat/`.
- [computed] L2DTnH: 828 of 15,999 rows (5.2%) are non-English. The Tribunal head shows German ("mutter stresst") and Spanish (offender in chatlog 100) — local `github_l2dtnh_esorics26_toxicity/`, `kaggle_lol_tribunal_chatlogs/`.
- [computed] Korean chat set (v7 head, 39,687 lines): label 1 = 1,612 (4.1%). Examples: `ㅂㅅ댐 → 1`, `느그 엄마 인적사항을 적어야 → 1`, but `너구리 멍청이 → 0` (looks like label noise). Discord-style `<@id>` mentions suggest the source — [Kaggle tanat05](https://www.kaggle.com/datasets/tanat05/korean-hate-chat-data) [OFFENSIVE].
- [quoted] Other Korean toxicity sets are mostly news or community comments, not game chat: UnSmile 18,742 sentences (listed CC BY-NC-ND 4.0), K-MHaS 109,692 (CC BY-SA 4.0), KOLD 40,429, BEEP 9,381, plus a "LoL 필터링 리스트 2020" of 3,272 entries — [Tanat05/korean-profanity-resources](https://github.com/Tanat05/korean-profanity-resources). [computed] The UnSmile GitHub repo has no LICENSE detected by the GitHub API — [smilegate-ai/korean_unsmile_dataset](https://github.com/smilegate-ai/korean_unsmile_dataset). Licence sources conflict.
- [quoted] A 2019 Korean paper built a profanity detector from ArcheAge game chat (87% accuracy with jamo separation); data availability unknown. Smilegate's 2022 release targets hate comments, not in-game chat — search results: [koreascience CFKO201920461757870](https://koreascience.kr/article/CFKO201920461757870.pdf), [Smilegate newsroom](https://newsroom.smilegate.com/eng/Smilegate_AI_Center).

### Inferences
- **Translate the chat, keep the evidence.** Translate chat lines into natural Korean game chat (초성 ㅅㅂ/ㅂㅅ, 패드립, 롤/도타 slang) using the project's Haiku model. Keep the original line in a provenance field. Keep times, K/D/A, leaver_status and slot/team verbatim, and map hero names to our heroes.
- **Which gold labels survive translation.** Labels from structured fields (leaver_status, stats, the cheater list) are translation-invariant. Toxicity and severity labels can drift in translation (a slur may soften or harden), so items whose gold depends on wording need a Korean human re-check of severity.
- **Use the Korean profanity corpus as a lexicon and style reference** for realistic Korean insults, or as a sanity check of translated severity. It is not a gold source for match-grounded items.

### Gaps
- No public Korean in-game chat dataset linked to matches or reports was found (Nexon, NCSOFT, Smilegate, Krafton). AI Hub was not searchable in-session for a "게임 채팅" dataset; the only search hint is a general AI Hub release article.
- No Korean chat channel/report data from a Korean game was found.

## Q7. How could we rebuild our match DB and build report→verdict eval items from real data?

### Takeaway
Use Kaggle Dota 2015 matches that are also in CONDA (1,917 matches) as the core of a real `game_db.json`. Map participants, timeline and chat. Take AFK/abandon truth from leaver_status and abuse truth from CONDA labels. Write Korean reports *about* those matches with gold corroboration derived from the records. Graft CS2CD-based aim stats only for cheat cases. Optionally top up with a few OpenDota 2026 matches for recency. Tribunal/L2DTnH can supply a separate report-reason-vs-chat track without stats.

### Cited Findings
**Worked example A — leaving/AFK, gold 확인됨.** Kaggle match 182 (41:22, Radiant won, ranked AP) [OFFENSIVE in chat] — [Kaggle Dota](https://www.kaggle.com/datasets/devinanzelmo/dota-2-matches) + [CONDA](https://github.com/usydnlp/CONDA) [computed]:
```
Dire slot132 Ancient Apparition K/D/A 1/4/4  LH 7  GPM 124  leaver_status 4 (AFK)
(all 9 other players leaver_status 0; e.g. Dire slot131 Doom 8/8/15 LH 117 GPM 436)
chat 15:36 Dire slot7 [CONDA A] "can we pause now"
chat 15:40 Dire slot7            "AA is having trouble"
chat 18:42 Dire slot7            "AA Is still afk"
chat 18:45 Dire slot6 [CONDA E]  "fuck off, aa is sitting there"
chat 16:04 Dire slot8 [CONDA E]  "ching chang chongs"   <- racist slur, also usable for an abuse item
```
→ Draft report (from Dire slot7's view): "G-000182 우리 팀 서포터(AA)가 15분쯤부터 잠수 탔어요. 끝까지 안 움직였어요." Gold: 탈주·잠수 / 확인됨 (leaver_status=4, LH 7, GPM 124, teammates' chat at 15:40 and 18:42).

**Worked example B — contradicts.** Same table, match 2642 [computed]: Radiant slot4 Axe, K/D/A 11/13/17, LH 142, leaver_status 1 (DISCONNECTED, not "too long" / abandoned). A report "Axe left in the first minutes and never came back" should be gold 반박됨 or 부분 확인. Dire slot132 Lion has leaver_status 2 (DISCONNECTED_TOO_LONG), which suits a "확인됨" disconnect report. Dire slot128 Timbersaw has 10 CONDA-E lines ("cyka", "PUSSY" ×2) [OFFENSIVE], which suits a 욕설 / 확인됨 report.

**Worked example C — cheat.** CS2CD match 287 [computed]: Player_2 has 0.79 hits per shot, 88% headshots over 33 kills, and is in the cheater list → 핵 / 확인됨 when grafted into our `skill_hit_rate` field. Player_4 has 0.12 and is also in the cheater list → records cannot corroborate → 확인 불가 — [CS2CD](https://huggingface.co/datasets/CS2CD/CS2CD.Counter-Strike_2_Cheat_Detection).

**Pool sizes for sampling** [computed]: 367 strong-abuse player-matches (≥3 E); 1,533 all-O player-matches with ≥3 lines (contradict pool); 98 player rows with leaver_status ≥3 in CONDA matches (691 matches with status ≥2 in the 6,458-match head); 2,835 high-death rows (≥15) as feeding candidates — local data as above.

**Existing eval format to target**: `score.jsonl` items carry report, reporter_account, upstream {category, extraction, resolution}, gold {specificity, corroboration 확인됨/…, severity}, difficulty, tags, rationale — local `evals/game/data/score.jsonl`.

### Inferences
**Pipeline:**
1. Select CONDA ∩ Kaggle matches.
2. Anonymise names to Korean nicknames, and map heroes and teams (Radiant/Dire → 블루/레드).
3. Build `participants`: K/D/A, last_hits → cs, GPM×duration → gold, hero_damage → damage, leaver_status → afk_sec/disconnects. For example, status 4 → AFK from a time inferred from chat or `player_time` flatlines, which needs player_time.csv.
4. Build `timeline` from objectives.csv.
5. Build `chat` from chat.csv, with scope unknown (default "전체" or mark as unknown).
6. Write 1–3 Korean reports per selected evidence pattern.
7. Derive gold corroboration mechanically from records, i.e. a rule over leaver_status, CONDA labels and stats, then have a human check severity.
8. Record provenance (dataset, original match_id, line ids) in each item so gold is auditable and reproducible.

**What stays synthetic:**
- account history (reports_received, sanctions), login region/device, chat scope;
- boosting (대리) and scam/gold-selling cases;
- MOBA aim metrics, which can be grafted from CS2CD distributions.

Say this explicitly in the eval docs, so "real-based" is not overstated.

**Report authenticity:** real report text exists only in aggregate form (Tribunal reason and counts), so the Korean report sentences will still be written by us. The real part is the match and chat evidence plus labels. Framing: "real matches, real chat, human/system labels; reports written to be about them."

### Gaps
- player_time.csv (to locate AFK onset) and objectives.csv were not downloaded or tested.
- No real dataset provides the reporter's free-text report about a specific match; Tribunal report text (if any existed) is not in the Kaggle scrape.
- The licence/permission status for publishing a derived Korean eval set built from CONDA (no licence file) and Tribunal (Unknown) is unresolved.
