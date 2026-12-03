# FEVER (gold-evidence variant, copenlu)
- URL: https://huggingface.co/datasets/copenlu/fever_gold_evidence (original FEVER: https://fever.ai/dataset/fever.html)
- License (HF card): cc-by-sa-3.0, gpl-3.0 (Wikipedia-derived)
- Download date: 2026-11-26
- Files: validation.parquet (HF auto-converted parquet, refs/convert/parquet, 15,935 rows)
- Fields: claim, label (SUPPORTS/REFUTES/NOT ENOUGH INFO), evidence [[page, sent_id, sentence]], verifiable, id, original_id
- Note: NEI rows carry retrieved (not gold) evidence sentences. Claims are crowd-written mutations of Wikipedia sentences (not real-world claims).
