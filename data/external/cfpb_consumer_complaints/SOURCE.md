# CFPB Consumer Complaint Database (official API + bulk file head)
- URL: https://www.consumerfinance.gov/data-research/consumer-complaints/search/api/v1/ ; bulk https://files.consumerfinance.gov/ccdb/complaints.csv.zip (372 MB, Last-Modified 2026-11-25)
- License: U.S. federal government data (public domain); HF mirror card CFPB/consumer-finance-complaints says cc0-1.0
- Download date: 2026-11-26
- Files: api_page_has_narrative_size100.json (100 newest hits + server aggregations), api_aggs_only.json (size=0, aggregations over 19,427,053 complaints), api_page_narrative_2025.json (100 hits, June 2025), bulk_csv_first1000rows_2026-11-25.jsonl (first 1,000 CSV rows decoded from a 10 MB HTTP range of the zip; the range file itself was deleted)
- IMPORTANT: as of the 2026-11-25 bulk file and the API, there is NO narrative column (CFPB ceased publishing narratives on 2026-08-14). Narratives: see ../cfpb_narratives_hf_bee_spoke.
