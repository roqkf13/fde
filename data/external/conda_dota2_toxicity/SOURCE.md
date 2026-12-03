# CONDA — CONtextual Dual-Annotated in-game toxicity dataset (Dota 2)

- Repo: https://github.com/usydnlp/CONDA (last push 2022-11-28; GitHub API reports no license file)
- Paper: Weld et al., Findings of ACL-IJCNLP 2021, https://aclanthology.org/2021.findings-acl.213 / https://arxiv.org/abs/2106.06213
- HF mirror (unofficial): https://huggingface.co/datasets/Matrix430/CONDA (card says afl-3.0 — mirror's claim, not the authors')
- Download date: 2026-11-26 (raw.githubusercontent.com, no auth)

## Files
- `CONDA_train.csv` (26,921 rows), `CONDA_valid.csv` (8,974), `CONDA_test.csv` (8,974, unannotated — labels only via CodaLab https://codalab.lisn.upsaclay.fr/competitions/7827)
- Columns: Id, matchId, conversationId, utterance (consecutive lines of one speaker merged with `[SEPA]`), chatTime (s), playerSlot (0–9), playerId (in-game name), intentClass (E explicit toxicity / I implicit toxicity / A action e.g. report, pause / O other), slotClasses, slotTokens (token labels T toxicity, C character, D dota-specific, S slang, P pronoun, O other, SEPA)
- matchId == match_id of Kaggle devinanzelmo/dota-2-matches (paper: "based on the Dota 2 data dump available at Kaggle"); English-only conversations.

WARNING: explicit toxic content (slurs, sexual insults).
