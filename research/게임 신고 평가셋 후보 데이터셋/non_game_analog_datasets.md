# Non-game real(-ish) datasets that structurally match "report → classify → extract → look up records → verify claim against records"

Scope: datasets outside the game genre that could replace the synthetic `evals/game/data/` sets (cls 80 rows / ext 50 / inv 15 / score 36). For reference, the current synthetic label mixes (computed from those files): cls = 욕설·비하 14, 고의 트롤 13, 탈주·잠수 12, 불법 프로그램 11, 기타 11, 대리 게임 10, 판단 불가 9; score.corroboration = 확인됨 13, 일부 확인 9, 확인 불가 8, 기록과 다름 6.

Conventions used below:
- "(computed)" = numbers I worked out myself from files I downloaded on 2026-11-26 (scripts in `<임시 폴더>/research/`, run with `.venv/bin/python -I`).
- "(quoted)" = figures I took from a dataset card, the HF datasets-server `/info` or `/statistics` endpoints, an API aggregation, or a web page.
- Local samples sit in `data/external/<slug>/`, and each folder has a `SOURCE.md`.
- Sample rows are verbatim. Where I cut them short, the cut is marked with "…".

## Q1. Which datasets can be downloaded right now without logging in, and which need approval?

### Takeaway
Every English verification set and every English ticket/complaint set I looked at can be fetched with no login through the HF datasets-server parquet/rows API or GitHub raw files. The same holds for the Korean sets 청와대 국민청원, KLUE, KOLD and KorFactScore. The Korean real-world 민원/콜센터 corpora on AI Hub all need a login plus an application. Some of them are "안심존" data, which can only be used inside a closed environment. CFPB still publishes its API and bulk file without auth, but it stopped publishing complaint narratives on 2026-08-14, so narratives now have to come from older mirrors.

### Cited Findings
- **No-login downloads I actually did on 2026-11-26.** Each was fetched with curl from `huggingface.co/.../resolve/refs%2Fconvert%2Fparquet/...` or `datasets-server.huggingface.co/rows`. The list: FEVER gold-evidence ([HF](https://huggingface.co/datasets/copenlu/fever_gold_evidence)), FEVEROUS ([HF](https://huggingface.co/datasets/KingTechnician/feverous-label-evidence), [HF](https://huggingface.co/datasets/Dzeniks/feverous_3way)), TabFact ([HF](https://huggingface.co/datasets/table-benchmark/tabfact)), SciFact ([HF](https://huggingface.co/datasets/bigbio/scifact)), AVeriTeC ([GitHub](https://github.com/MichSchli/AVeriTeC)), Climate-FEVER ([HF](https://huggingface.co/datasets/tdiggelm/climate_fever)), KorFactScore ([GitHub](https://github.com/ETRI-XAINLP/KorFactScore)), KLUE NER/RE ([HF](https://huggingface.co/datasets/klue/klue)), KOLD ([HF](https://huggingface.co/datasets/nayohan/KOLD)), BANKING77 ([HF](https://huggingface.co/datasets/PolyAI/banking77)), Bitext ([HF](https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset)), Tobi-Bueck tickets ([HF](https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets)), 국민청원 ([HF](https://huggingface.co/datasets/heegyu/korean-petitions)), CFPB narratives mirror ([HF](https://huggingface.co/datasets/BEE-spoke-data/consumer-finance-complaints)) and tau2-bench ([HF](https://huggingface.co/datasets/HuggingFaceH4/tau2-bench-data)).
- **HF viewer limits.** The original HF repos `fever/fever`, `wenhu/tab_fact`, `fever/feverous`, `allenai/scifact` and `CFPB/consumer-finance-complaints` are script-based. For each, the datasets-server answers "doesn't support this dataset because it runs arbitrary Python code", so I used the parquet re-uploads listed above instead (computed: API responses on 2026-11-26) — [HF datasets-server](https://datasets-server.huggingface.co/splits?dataset=fever/fever).
- **CFPB API and bulk file.** The CFPB search API answered with no key and reported `hits.total = 19,427,053` complaints (quoted, API response 2026-11-26) — [CFPB API](https://www.consumerfinance.gov/data-research/consumer-complaints/search/api/v1/?size=0). The bulk `complaints.csv.zip` is 371,821,263 bytes with Last-Modified 2026-11-25 (quoted, HTTP headers) — [CFPB bulk](https://files.consumerfinance.gov/ccdb/complaints.csv.zip). The consumerfinance.gov HTML pages returned HTTP 403 to curl; the API host did not.
- **CFPB stopped publishing narratives.** On 2026-08-14 CFPB announced that it "will cease its discretionary publication of consumers' complaint narratives and visualizations in the Database". It calls narratives "unverified" and says previously published narratives go to its FOIA Reading Room (quoted) — [CFPB newsroom](https://www.consumerfinance.gov/about-us/newsroom/the-cfpb-to-cease-discretionary-publication-of-complaint-narratives-and-visualizations/). Also reported by [ABA Banking Journal](https://bankingjournal.aba.com/2026/08/cfpb-ends-publication-of-consumer-complaint-narratives/) and [American Banker](https://americanbanker.com/news/cfpb-will-no-longer-publish-consumer-complaint-narratives).
- **No narratives in the current bulk file or API (computed).** I decoded the first 594,043 rows of the 2026-11-25 bulk CSV, using an HTTP range read of the first 10 MB of the zip. It has 15 columns, and none of them is `Consumer complaint narrative`, `Consumer consent provided?` or `Consumer disputed?`. The API hits likewise carry no `complaint_what_happened` field — [CFPB bulk](https://files.consumerfinance.gov/ccdb/complaints.csv.zip).
- **Narratives are still available in an HF mirror.** `BEE-spoke-data/consumer-finance-complaints` has a `has-text` config with 1,689,573 rows that include narratives, plus a `default` config of 4,707,579 rows. Its card says cc0-1.0 and it was last modified 2025-12-29 (quoted, HF `/info` and hub API) — [HF](https://huggingface.co/datasets/BEE-spoke-data/consumer-finance-complaints). `davidheineman/consumer-finance-complaints-large` has 7,179,332 rows, apache-2.0 (quoted) — [HF](https://huggingface.co/datasets/davidheineman/consumer-finance-complaints-large).
- **AI Hub needs login and approval.** On the dataset list page the download buttons call `fnLoginLink()`. "민간분야 고객 상담 데이터" and "공공분야 고객응대 데이터" are marked "안심존(非보건)(온라인)" with a "신청하기" button (quoted, page HTML fetched 2026-11-26) — [AI Hub list](https://www.aihub.or.kr/aihubdata/data/list.do?currMenu=115&topMenu=100&searchKeyword=%EB%AF%BC%EC%9B%90). AI Hub's procedure is: request the data on its page, get approval, then download through a dedicated program. The application form requires agreeing to the terms of use — [AI Hub 사용신청서](https://aihub.or.kr/web-nas/aihub21/files/public/FAQ%20%EC%8B%A0%EA%B7%9C%EB%93%B1%EB%A1%9D/%EC%9D%B8%EA%B3%B5%EC%A7%80%EB%8A%A5%20%ED%95%99%EC%8A%B5%EC%9A%A9%20%EB%8D%B0%EC%9D%B4%ED%84%B0%20%EC%82%AC%EC%9A%A9%EC%8B%A0%EC%B2%AD%EC%84%9C.docx). Safe-zone data is used in a closed environment, and only trained models are taken out after NIA review — [AI Hub 안심존 IRB guide](https://aihub.or.kr/web-nas/aihub21/files/docs/safezone/안심존_공용_기관생명윤리위원회(IRB)_심의신청_가이드라인_v3.2.pdf).
- **The 국민권익위원회 민원 빅데이터 Open API is not complaint text.** It needs data.go.kr sign-up, an application and a service key, and it returns aggregate counts and keywords (by region, gender, age, field; trending keywords), not individual complaint texts (quoted) — [data.go.kr 15114773](https://www.data.go.kr/data/15114773/openapi.do).
- **콘텐츠분쟁조정위원회 자동상담정보.** This one is a CSV that downloads with no login ("파일데이터는 로그인 없이 다운로드"), but it holds decision-tree consultation questions and choices, not user reports. It is dated 2013-01-14 (quoted) — [data.go.kr 15163074](https://www.data.go.kr/data/15163074/fileData.do).

### Inferences
- If "download now, no approval" is a hard requirement, the only Korean real free text available is 국민청원 (citizen-written petitions) and KOLD (news/YouTube comments). Korean real call-center or 민원 counseling text means going through the AI Hub approval process.
- For CFPB narratives, use the HF mirror snapshot. Nothing newer than mid-2026 can be obtained. In my sample the latest narrative date was 2024-01-10.

### Gaps
- I did not log in to AI Hub, so I could not check whether sample files can be downloaded before approval, or what the actual JSON schemas look like.
- I could not confirm whether AI Hub restricts foreign applicants or export overseas. Search turned up no clear policy text.

## Q2. What are the licenses: research vs commercial, and can the data be redistributed?

### Takeaway
Licenses split into three groups. Permissive ones allow commercial use: CFPB, BANKING77, KLUE, tau2-bench, TabFact, FEVER/FEVEROUS (share-alike). Non-commercial ones: AVeriTeC, SciFact, KorFactScore, UnSmile, Tobi-Bueck. Unclear ones: KOLD, Climate-FEVER, some HF re-uploads. For an internal eval set, all three groups are usable. For publishing derived eval sets, keep to the permissive group and carry the share-alike terms where they apply.

### Cited Findings
- FEVER: card license `cc-by-sa-3.0`, `gpl-3.0` — [HF copenlu](https://huggingface.co/datasets/copenlu/fever_gold_evidence); [HF fever/fever](https://huggingface.co/datasets/fever/fever).
- FEVEROUS: the code repo is Apache-2.0 (GitHub API) — [GitHub Raldir/FEVEROUS](https://github.com/Raldir/FEVEROUS). The `KingTechnician` re-upload has no license on its card. `Dzeniks/feverous_3way` says `mit` — [HF](https://huggingface.co/datasets/Dzeniks/feverous_3way).
- TabFact: the original repo is MIT (GitHub API) — [GitHub](https://github.com/wenhuchen/Table-Fact-Checking). The HF `wenhu/tab_fact` card says `cc-by-4.0` — [HF](https://huggingface.co/datasets/wenhu/tab_fact). The `table-benchmark/tabfact` re-upload has no license on its card.
- SciFact: `cc-by-nc-2.0` — [HF bigbio/scifact](https://huggingface.co/datasets/bigbio/scifact).
- AVeriTeC: "licensed under a Creative Commons Attribution-NonCommercial 4.0 International License" (README) — [GitHub](https://github.com/MichSchli/AVeriTeC).
- Climate-FEVER: card license `unknown` — [HF](https://huggingface.co/datasets/tdiggelm/climate_fever).
- KorFactScore: "CC BY-NC 4.0 License … ONLY WHEN YOU ARE USING THIS CODE FOR NON-COMMERCIAL PURPOSE" (LICENSE file) — [GitHub](https://github.com/ETRI-XAINLP/KorFactScore). Its data.go.kr registry entry says "이용허락범위 제한 없음" — [data.go.kr 15149192](https://www.data.go.kr/data/15149192/fileData.do). These two conflict; the repo LICENSE is the more specific one.
- KLUE: `cc-by-sa-4.0` — [HF](https://huggingface.co/datasets/klue/klue).
- KOLD: the GitHub API reports no license — [GitHub boychaboy/KOLD](https://github.com/boychaboy/KOLD). The `nayohan/KOLD` card has none either — [HF](https://huggingface.co/datasets/nayohan/KOLD).
- UnSmile: the dataset is "CC-BY-NC-ND 4.0", and commercial use requires contacting Smilegate — [GitHub](https://github.com/smilegate-ai/korean_unsmile_dataset).
- BANKING77: `cc-by-4.0` — [HF](https://huggingface.co/datasets/PolyAI/banking77).
- Bitext: `cdla-sharing-1.0` — [HF](https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset).
- Tobi-Bueck tickets: `cc-by-nc-4.0` — [HF](https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets).
- CFPB: the HF card for the official mirror says `cc0-1.0` — [HF CFPB](https://huggingface.co/datasets/CFPB/consumer-finance-complaints). CFPB source code is "in the public domain by default within the United States" — [cfpb.github.io](https://cfpb.github.io/api/ccdb/api.html).
- 국민청원: `heegyu/korean-petitions` says `mit` and sources the data from `lovit/petitions_archive` — [HF](https://huggingface.co/datasets/heegyu/korean-petitions). `dev7halo/bluehouse-national-petition` says `apache-2.0` — [HF](https://huggingface.co/datasets/dev7halo/bluehouse-national-petition). `akngs/petitions` is MIT (GitHub API) — [GitHub](https://github.com/akngs/petitions).
- tau2-bench: MIT, both on the card and on GitHub — [HF](https://huggingface.co/datasets/HuggingFaceH4/tau2-bench-data); [GitHub](https://github.com/sierra-research/tau2-bench). tau-bench v1 is also MIT — [GitHub](https://github.com/sierra-research/tau-bench).

### Inferences
- The petition mirrors carry MIT/Apache licenses chosen by whoever uploaded them. The texts themselves were written by citizens on a government site. Treat redistribution as uncertain, and keep derived eval sets internal unless the original terms are checked.
- If the eval sets are only used internally to measure the pipeline, NC licenses (AVeriTeC, SciFact) are generally compatible with that. Confirm this against the actual use, for example whether the work is commissioned.

### Gaps
- I did not check the original FEVEROUS data license page or the license of the 국민청원 site texts.
- KOLD and Climate-FEVER have no clear license.

## Q3. What label sets and counts did I compute, what language are the texts, and how long are they? (with sample rows)

### Takeaway
The closest real data for stage 4 is AVeriTeC, whose 4-way verdicts map almost one-to-one onto ours. The closest structural match for stage 3 is tau2-bench retail, a synthetic DB plus tasks where the ID is usually missing. For stage 1 Korean real text, 국민청원 (17 categories) is the option; in English, CFPB (product/issue labels plus narratives) and BANKING77. For stage 2, KOLD gives Korean targets that can be empty. None of the candidates is Korean, real, and labelled for verification at the same time. KorFactScore comes nearest, but it is tiny: 1,093 atoms.

### Cited Findings

**Claim verification (stage 4 analogs)**
- **AVeriTeC dev, English, real-world claims checked by fact-checkers.**
  - (computed) 500 claims: Refuted 305, Supported 122, Conflicting Evidence/Cherrypicking 38, Not Enough Evidence 35. Claim types: Event/Property 307, Numerical 119, Quote Verification 69, Causal 54, Position Statement 29. Median 2 QA evidence pairs per claim.
  - (quoted, HF `/info`) train split has 3,068 claims — [GitHub](https://github.com/MichSchli/AVeriTeC); [HF pminervini/averitec](https://huggingface.co/datasets/pminervini/averitec).
  - Samples (verbatim; label, then the first QA pair):
    - `{"claim": "Ruth Bader Ginsburg waged an \"active campaign\" to repeal the Mann Act and to lower the age of consent for sex", "label": "Refuted", "justification": "Ruth Bader Ginsburg did criticise the report but not to change the age of consent for sex. …", "q1": "Has Ruth Baden Ginsberg criticised the Mann Act?", "a1": "In \"Sex Bias in the U.S. Code\", Ginsburg criticized the Mann Act for vague wording and bias against women."}`
    - `{"claim": "US President Trump canceled Bill Gates’ project known as ID2020", "label": "Refuted", "justification": "The project has not been cancelled by US President Trump - the project was launched by Dakota Gruener.", …}`
    - `{"claim": "Joe Biden said 'If Your 8-Year-Old Child Says They Want To Be Transgender, They Have A Right To Transition'.", "label": "Not Enough Evidence", "justification": "There is not enough evidence to support or refute the claim ", …}`
- **Climate-FEVER test, English, real claims against Wikipedia sentences.**
  - (computed) 1,535 claims: SUPPORTS 654, NOT_ENOUGH_INFO 474, REFUTES 253, DISPUTED 154. Every claim comes with 5 evidence sentences, each carrying its own label — [HF](https://huggingface.co/datasets/tdiggelm/climate_fever).
  - Sample (verbatim): `{"claim": "[T]he raw data, the actual thermometer data[...] shows that the US has been cooling for 80 to 90 years.", "label": "DISPUTED", "ev": [["NOT_ENOUGH_INFO", "It said that \"by 1300 it began to cool, …"], ["REFUTES", "The reconstruction found significant variability around a long-term cooling trend …"], ["SUPPORTS", "He said there had probably been no global warming since the 1940s, …"]]}`
- **FEVER (copenlu gold-evidence) validation, English, crowd-written claims.**
  - (computed) 15,935 rows: NOT ENOUGH INFO 6,410, REFUTES 4,887, SUPPORTS 4,638. Claim length median 43 chars, mean 46, max 219.
  - (quoted) splits are 228,277 / 15,935 / 16,039 — [HF](https://huggingface.co/datasets/copenlu/fever_gold_evidence).
  - Samples (verbatim):
    - `{"claim": "Marcus Bentley is a British-American actor.", "label": "NOT ENOUGH INFO", "evidence": [["Bentley_-LRB-surname-RRB-", "52", "Marcus Bentley , British actor , broadcaster and voice-over artist"]]}`
    - `{"claim": "The State of Palestine claims a territory in Western Asia.", "label": "REFUTES", …}`
    - `{"claim": "Terry Crews was a chef.", "label": "NOT ENOUGH INFO", …}`
- **FEVEROUS (KingTechnician "test", which is the 7,890-claim dev set), English, evidence in Wikipedia text and tables.**
  - (computed) SUPPORTS 3,908, REFUTES 3,481, NOT ENOUGH INFO 501. Challenge tags: Other 4,369, Multi-hop Reasoning 1,281, Combining Tables and Text 1,035, Numerical Reasoning 873, Entity Disambiguation 201, Search terms not in claim 131. Claim median 140 chars, max 656 — [HF](https://huggingface.co/datasets/KingTechnician/feverous-label-evidence).
  - The Dzeniks validation split has 7,775 rows: 0 = 3,892, 1 = 3,382, 2 = 501 (computed) — [HF](https://huggingface.co/datasets/Dzeniks/feverous_3way).
  - Samples (verbatim):
    - `{"claim": "Allmusic, Pitchfork Media, and Resident Advisor did not give any rating to Fabric 13.", "label": 0 (SUPPORTS), "evidence": "Review scores [ROW] Source | Rating [ROW] [[Allmusic|Allmusic]] |  [ROW] [[Pitchfork_Media|Pitchfork Media]] |  …", "challenge": "Other"}`
    - `{"claim": "Jerome Kersey's regular season career statistics include a career total of 1,153 games player, most of them on the Lakers in 1986-1987 and 1989-1990, with 82 each of those sesaons.", "label": 1 (REFUTES), "evidence": "Personal information [ROW] Born | (1962-06-26)June 26, 1962 …"}`
    - `{"claim": "Don Rendell, a Jehovah’s Witness convert who died due to a short illness, was a jazz musician who does not play any instruments aside from the flute.", "label": 1 (REFUTES), "evidence": "Mainly active as a tenor saxophonist, he also played soprano saxophone, [[Flute|flute]], and [[Clarinet|clarinet]]."}`
- **TabFact (table-benchmark) validation, English, claims against tables.**
  - (computed) 12,792 claims: Entailed 6,478, Refuted 6,314. 1,696 distinct tables, median 13 rows, max 50. Claim median 66 chars.
  - (quoted) splits are 92,283 / 12,792 / 12,779 — [HF](https://huggingface.co/datasets/table-benchmark/tabfact).
  - Samples (verbatim):
    - `{"title": "2008 german motorcycle grand prix", "table_head": "rider#manufacturer#laps#time#grid\ncasey stoner#ducati#30#47:30.057#1\nvalentino rossi#yamaha#30#+ 3.708#7 …", "claim": "casey stoner be the winner of the 2008 german motorcycle grand prix , while valentino rossi be only + 3.708 behind", "label": "Entailed"}`
    - `{… same table …, "claim": "casey stoner , valentino rossi , alex de angelis and loris capirossi all have accident in the 2008 german motorcycle grand prix", "label": "Refuted"}`
    - `{"title": "turkish cup", "claim": "during the third round of the turkish cup , there be no new entry during that stage", "label": "Entailed"}`
- **SciFact (bigbio), English, biomedical claims against abstracts.**
  - (computed) train 809 claims: SUPPORT 332, NEI 304 (no evidence), CONTRADICT 173. Validation 300: SUPPORT 124, NEI 112, CONTRADICT 64. Corpus of 5,183 abstracts. Claim median 82 chars — [HF](https://huggingface.co/datasets/bigbio/scifact).
  - Samples (verbatim):
    - `{"claim": "In patients with congenital heart defects, β-blockers significantly improve clinical heart failure outcomes.", "evidences": [{"doc_id": 34139429, "sentence_ids": [13], "label": "CONTRADICT"}]}`
    - `{"claim": "Metastatic colorectal cancer treated with a single agent fluoropyrimidines resulted in reduced efficacy and lower quality of life when compared with oxaliplatin-based chemotherapy in elderly patients.", "evidences": [{… "label": "SUPPORT"}]}`
- **KorFactScore, Korean, GPT-4-generated biographies split into atomic facts.**
  - (computed) The gold file has 43 documents and 1,093 atoms with `human.verdict-all`: true 494, false 420, null 179. The labeled file has 64 documents and 954 model atomic facts, with no per-fact label in that file. The Korean Wikipedia evidence DB is a git-LFS pointer and was not downloaded — [GitHub](https://github.com/ETRI-XAINLP/KorFactScore).
  - Samples (verbatim):
    - `{"atom": "장기하는 뮤지션입니다.", "human.verdict-all": true}`
    - `{"atom": "장기하는 '프로젝트 밴드 헬로루키' 대회에서 최종 우승했습니다.", "human.verdict-all": false}`
    - `{"atom": "'프로젝트 밴드 헬로루키' 대회는 예술의 전당 한가람디자인미술관에서 개최되었습니다.", "human.verdict-all": false}`
- **CFPB `company_public_response`: real stance labels, but they are the company's own statement (quoted, API aggregation over all 19.4M complaints, 2026-11-26).**
  - "Company has responded … chooses not to provide a public response" 10,385,296; "Company believes it acted appropriately as authorized by contract or law" 247,586; "Company chooses not to provide a public response" 52,473; "Company disputes the facts presented in the complaint" 17,539; "Company believes the complaint is the result of a misunderstanding" 14,595; "…third party…" 9,317; "…opportunity to answer consumer's questions" 8,948; "Company can't verify or dispute the facts in the complaint" 8,201; "…isolated error" 7,278; "…opportunity for improvement…" 6,013 — [CFPB API](https://www.consumerfinance.gov/data-research/consumer-complaints/search/api/v1/?size=0).

**Complaint / ticket classification (stage 1 analogs)**
- **청와대 국민청원 (heegyu), Korean, real citizen petitions from 2017 to 2019.**
  - (quoted, HF `/statistics`) 436,660 rows across 17 categories: 정치개혁 70,536; 기타 54,465; 인권/성평등 39,034; 안전/환경 35,468; 교통/건축/국토 30,301; 외교/통일/국방 29,002; 육아/교육 27,426; 보건복지 27,139; 일자리 25,016; 행정 22,151; 미래 20,265; 문화/예술/체육/언론 19,777; 경제민주화 17,653; 성장동력 7,798; 반려동물 4,507; 저출산/고령화대책 4,001; 농산어촌 2,121. Content median 268 chars. Status: 청원종료 436,550, 브리핑 110.
  - (computed, random sample of 2,000) begin dates run 2017-09-04 to 2019-03-12, and 155 of 2,000 have content under 30 chars — [HF](https://huggingface.co/datasets/heegyu/korean-petitions).
  - The `dev7halo` mirror has 451,513 rows and adds 답변원고 (the official reply) (quoted) — [HF](https://huggingface.co/datasets/dev7halo/bluehouse-national-petition).
  - Samples (verbatim):
    - `{"category": "성장동력", "title": "가상화폐 거래소 폐쇄을 반대합니다.", "content": "주식공매도 부동산도 하루가 다르게 오르고 ....그렇게 따지면 모든게 투기고 도박입니다. 제도화해서 안전하게 거래하게 해주세요. 가상화폐하고 있는 사람도 국민입니다."}`
    - `{"category": "정치개혁", "title": "기업후원금 1조1000억 조사하여 주세요", "content": "기업이 1조1000억을 후원 하였다면 첫째: 압력에 의한 후원 둘째: 대가성 후원 세째: 주주배당을 횡령한 후원 …"}`
    - `{"category": "안전/환경", "title": "특허침해시 과징금 최소 백배로 해주세요", "content": "기술이 보호되어야 경제가삽니다"}`. The content is short and arguably mis-categorized, which illustrates self-label noise.
    - `{"category": "미래", "title": "음주운전.성범죄 전과자는 선거출마 자체 박탈해주세요", "content": "음주운전.성범죄 전과자는 선거출마 자체 박탈해주세요"}`
- **CFPB complaints with narratives (BEE-spoke `has-text`), English, real, consumer-chosen product/issue.**
  - (computed, random sample of 1,500) 19 product values. Company response: Closed with explanation 1,093, non-monetary relief 335, monetary relief 61, Closed 6, Untimely 5. Consumer disputed: null 1,216, No 227, Yes 57. Narrative length median 672 chars, mean 1,013, max 18,427. 1,188 of 1,500 contain "XXXX" redactions. Dates run 2015-03-25 to 2024-01-10 — [HF](https://huggingface.co/datasets/BEE-spoke-data/consumer-finance-complaints).
  - (quoted, all complaints in the official API) the top issues are "Incorrect information on your report" 8,952,304, "Improper use of your report" 3,696,478, "Attempts to collect debt not owed" 509,127; the API returned 179 issue buckets — [CFPB API](https://www.consumerfinance.gov/data-research/consumer-complaints/search/api/v1/?size=0).
  - Samples (verbatim):
    - `{"Product": "Student loan", "Issue": "Dealing with your lender or servicer", "Company response to consumer": "Closed with explanation", "Consumer complaint narrative": "OnXX/XX/XXXX I called Navient to pay off my remaining balance in full to close my account which was {$16000.00}. I found out on XX/XX/XXXX that they allocated {$3900.00} towards my Navient account, not closing my account. …"}`
    - `{"Product": "Debt collection", "Issue": "Attempts to collect debt not owed", "Consumer complaint narrative": "Wakefield XX/XX/2022 XXXX : {$1000.00} I looked at my credit report and noticed companies that I did not do business with or authorize any debt under my name. …"}`
    - `{"Product": "Credit reporting, credit repair services, or other personal consumer reports", "Issue": "Incorrect information on your report", "Consumer complaint narrative": "XXXX # XXXX is reporting lates in XX/XX/XXXX, XX/XX/XXXX, and XX/XX/XXXX that I should not have. …"}`
    - `{"Product": "Credit reporting, …", "Issue": "Improper use of your report", "Consumer complaint narrative": "My credit reports are inaccurate. These inaccuracies are causing creditors to deny me credit. …"}`
- **BANKING77, English online-banking queries.**
  - (computed) test has 3,080 rows, exactly 40 per intent across 77 intents. Train has 10,003. Text median 45 chars, mean 54, max 368 — [HF](https://huggingface.co/datasets/PolyAI/banking77).
  - Samples (verbatim): `{"text": "Can I top up using my car?", "label": "topping_up_by_card"}`, `{"text": "Will I be charged if someone needs to send me money?", "label": "top_up_by_bank_transfer_charge"}`, `{"text": "I would like to know why my purchases from this morning are still pending.", "label": "pending_card_payment"}`.
- **Bitext, English, which its README calls a "hybrid synthetic dataset".**
  - (computed) 26,872 rows, 11 categories: ACCOUNT 5,986, ORDER 3,988, REFUND 2,992, INVOICE 1,999, CONTACT 1,999, PAYMENT 1,998, FEEDBACK 1,997, DELIVERY 1,994, SHIPPING 1,970, SUBSCRIPTION 999, CANCEL 950. 27 intents with about 1,000 each. Instruction median 48 chars. Uses placeholders such as `{{Order Number}}` — [HF](https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset).
  - Samples (verbatim): `{"instruction": "where can I see when will my article arrive?", "category": "DELIVERY", "intent": "delivery_period"}`, `{"instruction": "want help to inform of errors with a signup", "category": "ACCOUNT", "intent": "registration_problems"}`, `{"instruction": "is it possible to see your available payment methods?", "category": "PAYMENT", "intent": "check_payment_methods"}`.
- **Tobi-Bueck tickets, English and German. The README advertises a "Synthetic IT Ticket Generator", so treat it as synthetic.**
  - (quoted, HF `/statistics`) 61,765 rows: de 33,504, en 28,261. Type: Incident 19,444, Request 13,950, Problem 10,196, Change 4,997; I computed about 13,178 null by difference. Priority: medium 23,378, high 21,925, low 12,765, critical 1,914, very_low 1,783. 52 queues, with Technical Support at 14,186. Body median 415 chars — [HF](https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets).
  - Samples (verbatim): `{"subject": "Project Management Problem", "body": "High activity crashing detected", "type": "Problem", "queue": "Technical Support", "priority": "high"}`, `{"subject": "Urgent: Reporting Security Breach in System", "body": "A security breach in our system has exposed sensitive medical data. …", "type": "Problem"}`.
- **AI Hub Korean 민원/상담 corpora (quoted from the detail pages, not downloaded).**
  - "공공 민원 상담 LLM 사전학습 및 Instruction Tuning 데이터": built in 2024, updated 2026-11. 원천 10,182 consultations and 124,717 labeled items. 분류 labels are 상담 주제/요건/내용/사유/결과 — [AI Hub 71852](https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=71852).
  - "민간 민원 상담 LLM …": 12,303 consultations, each at least 500 chars and 3 turns, with 132,401 labeled items — [AI Hub 71844](https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=71844).
  - "금융분야 고객상담 데이터": built in 2025 from consultations purchased from 하나은행/하나손해보험/하나증권. 71,257 원천 (bank 32,998, insurance 22,485, securities 15,774) and 100,000 labeled. Its classifier outputs '작업 분류', '상담 상황', '상담 주제' — [AI Hub 71926](https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=71926).
  - "민원(콜센터) 질의-응답 데이터": 2020, updated 2023-12. 1.1M QA pairs, 440 h of audio, and about 22,000 transcribed texts — [AI Hub 98](https://www.aihub.or.kr/aihubdata/data/view.do?dataSetSn=98).

**Extraction with absent fields (stage 2 analogs)**
- **KOLD, Korean news and YouTube comments.**
  - (computed, train 40,429) OFF True 20,310 / False 20,119. TGT: group 12,413, individual 3,899, untargeted 2,596, other 1,402, none 20,119. A TGT_span is filled for 5,576 of 12,413 group, 1,760 of 3,899 individual and 452 of 1,402 other. Sources: naver_news 22,028, youtube 18,401. Comment median 36 chars — [HF](https://huggingface.co/datasets/nayohan/KOLD); [GitHub](https://github.com/boychaboy/KOLD).
  - Samples (verbatim):
    - `{"title": "유엔 \"성전환 변희수 前하사 강제전역은 국제인권법 위반\"", "comment": "Un도 맛이 갔군", "OFF": true, "TGT": "group", "OFF_span": "맛이 갔군", "TGT_span": "Un"}`
    - `{"comment": "전두환의 독재가 싫어서 운동하신분들이 왜 지금 독재는 가만있나", "OFF": true, "TGT": "group", "GRP": "others-others", "TGT_span": ""}`. The target is described but no span is given.
    - `{"comment": "이 시대에 군정이라니ㅡㅡ 말리가 말로를 걷는구나! ㅡㅡㅡ말세로다!", "OFF": true, "TGT": "group", "GRP": "race-others", "TGT_span": "말리"}`
- **KLUE NER validation, Korean.**
  - (computed) 5,000 sentences with entity counts PS 4,418, QT 3,151, DT 2,312, OG 2,182, LC 1,649, TI 545. No sentence lacks an entity, so absence has to be tested per entity type. KLUE RE validation has 7,765 rows across 30 labels; no_relation is 4,631 and per:title 718 — [HF](https://huggingface.co/datasets/klue/klue).
  - Samples (verbatim): `<엠비씨:OG>에서 사극이 이렇게 망한다는 것을 깨달았다`, `중견 연기자들과 주인공 <김재원:PS>의 뛰어난 연기가 <올해:DT>의 최고 -심리 스릴러 드라마의 성공을 탄생시켰다.`, `앞으로 여감독의 영화는 안보기로한 <1人:QT>`.

**Agentic record lookup (stage 3 analog)**
- **tau2-bench retail, English, synthetic DB written by the benchmark authors.**
  - (computed) DB holds 50 products, 500 users and 1,000 orders. Order status: pending 423, delivered 373, processed 102, cancelled 102. There are 114 tasks, and 104 of them contain no order ID (`#W…`) in the user's instructions. 66 tasks require `find_user_id_by_name_zip` or `find_user_id_by_email`. Gold action counts: get_order_details 168, find_user_id_by_name_zip 61, get_product_details 57, get_user_details 57, return_delivered_order_items 43, … — [HF](https://huggingface.co/datasets/HuggingFaceH4/tau2-bench-data); [GitHub](https://github.com/sierra-research/tau2-bench).
  - Samples (verbatim):
    - Task 0: `{"reason_for_call": "You received your order #W2378156 and wish to exchange the mechanical keyboard for a similar one but with clicky switches …", "known_info": "You are Yusuf Rossi in zip code 19122.", "unknown_info": "You do not remember your email address.", gold actions: find_user_id_by_name_zip → get_order_details(#W2378156) → get_product_details ×2 → exchange_delivered_order_items}`
    - A task with no ID: `{"reason": "You want to know how many tshirt options are available in the online store right now. You want to also return the cleaner, headphone, and smart watch.", "known": "You are Yusuf Rossi in zip code 19122.", "gold_actions": ["find_user_id_by_name_zip", "get_product_details", "get_product_details", "get_user_details", "get_order_details" ×5, "get_product_details", "return_delivered_order_items"]}`
    - Order record: `{"order_id": "#W2611340", "user_id": "james_li_5688", "items": [{"name": "Water Bottle", … "price": 47.84, …}], "status": "processed", "fulfillments": [{"tracking_id": ["357962501027"], …}]}`
- **No abuse or trust-and-safety report datasets turned up.** An HF hub search for "abuse report" returned no datasets (computed, 2026-11-26) — [HF search](https://huggingface.co/api/datasets?search=abuse+report).

### Inferences
- AVeriTeC skews heavily toward Refuted: 305 of 500, which is 61%. Our score set is 6 of 36 기록과 다름. Stratified sampling should be used to rebalance.
- FEVEROUS "Numerical Reasoning" (873 claims) and TabFact are the nearest real analogs to claims checked against stats or log tables, such as checking "명중률이 비정상" against a match stat table.
- 국민청원 categories are chosen by the petitioner, as are CFPB issues. That makes them real but noisy labels. The noise resembles our `reporter-mislabel` hard cases, but it also means gold labels need a cleaning pass.

### Gaps
- I did not compute CFPB issue distributions within a single product, for example Debt collection only. The API supports product filters; that is the next step if CFPB is chosen.
- I did not inspect ABCD (asappresearch/abcd, MIT per GitHub API, last pushed 2022-01-26). Its schema and label counts are unverified — [GitHub](https://github.com/asappresearch/abcd).
- I did not verify that the Dzeniks FEVEROUS integer labels follow the order SUPPORTS/REFUTES/NEI.

## Q4. Concrete mapping proposal per stage, ranked by how directly each dataset could replace it

### Takeaway
Ranked by how directly each could replace the stage:
- **Stage 4 (score):** 1. AVeriTeC (4-way, real); 2. FEVEROUS/TabFact (records as tables); 3. Climate-FEVER; 4. KorFactScore (Korean but tiny).
- **Stage 3 (inv):** 1. tau2-bench retail (synthetic but structurally exact); 2. a CFPB-built "record DB" (real records, needs construction).
- **Stage 2 (ext):** 1. KOLD (Korean, real, null targets); 2. CFPB narratives (real redactions act as missing IDs); 3. KLUE NER.
- **Stage 1 (cls):** 1. 국민청원 (Korean, real); 2. CFPB product/issue; 3. BANKING77; gated alternative: AI Hub 민원/금융 상담.

No dataset gives specificity (0–2) or severity (0–3) gold. Those always have to be annotated or synthesized.

### Cited Findings
- AVeriTeC's verdict set is Supported / Refuted / Not Enough Evidence / Conflicting Evidence/Cherrypicking (computed from dev.json) — [GitHub](https://github.com/MichSchli/AVeriTeC). Our set is 확인됨 / 기록과 다름 / 확인 불가 / 일부 확인 (`evals/game/data/score.jsonl`, computed).
- Climate-FEVER DISPUTED means the evidence sentences disagree with each other. In the sample above, one sentence SUPPORTS, one REFUTES and one is NOT_ENOUGH_INFO (computed) — [HF](https://huggingface.co/datasets/tdiggelm/climate_fever).
- tau2 tool names `find_user_id_by_name_zip`, `get_user_details`, `get_order_details` and the gold action sequences come from tasks.json (computed) — [HF](https://huggingface.co/datasets/HuggingFaceH4/tau2-bench-data). Our inv gold fields are `game_id`, `game_id_source` (신고문/조회), `target_nicknames` and `target_sources` (`evals/game/data/inv.jsonl`).
- Our ext gold fields are `game_id`, `target_nicknames`, `target_description_only`, `content_present` and `content_keywords` (`evals/game/data/ext.jsonl`). KOLD offers `TGT` / `TGT_span` / `OFF` / `OFF_span` (computed) — [HF](https://huggingface.co/datasets/nayohan/KOLD).
- Our classifier prompt hard-codes the game taxonomy table and its rules ("대리 게임 | 계정 주인이 아닌 사람이 플레이함…", the severity order `불법 프로그램 > 대리 게임 > …`) in `gamesvc/prompts.py` (lines 26–43).

### Inferences
**Stage 4 (score), best: AVeriTeC.**
- **Field mapping:**
  - `report` = claim, with speaker and date as context.
  - `upstream.extraction.content.claims` = [claim]. Multi-part claims could be split.
  - The retrieved "records" = the claim's QA pairs (question plus answers), rendered as a record block in place of match logs.
  - `gold.corroboration`: Supported → 확인됨, Refuted → 기록과 다름, Not Enough Evidence → 확인 불가, Conflicting Evidence/Cherrypicking → 일부 확인.
  - `rationale` = justification.
- **Caveats:** Cherrypicking ("true but misleading") is not exactly "partially confirmed". Hand-check those 38 rows.
- **Real vs synthetic:** the claims, verdicts and evidence are real. Specificity and severity must be annotated or synthesized.
- **Second choice, FEVEROUS (Numerical Reasoning and Tables+Text subsets) or TabFact.** Feed the table as the "match stats record". Map SUPPORTS → 확인됨, REFUTES → 기록과 다름, NEI → 확인 불가. 일부 확인 has to be constructed by conjoining one supported and one refuted claim about the same table. TabFact has no NEI.
- **KorFactScore** is the only Korean option. Aggregate atoms per document: all true → 확인됨, mixed → 일부 확인, all false → 기록과 다름, all null → 확인 불가. These are derived labels over only 43 documents, so use it as a small Korean smoke test.
- **CFPB `company_public_response`** ("disputes the facts" / "can't verify or dispute") is a stance, not ground truth. Do not use it as gold.

**Stage 3 (inv), best: tau2-bench retail.**
- **Field mapping:**
  - `report` = reason_for_call + known_info, rewritten as a first-person message.
  - `reporter_account` = the user_id hidden behind name+zip.
  - Tool shim: `search recent records` ↔ find_user_id_by_name_zip + get_user_details (which lists orders); `get record by ID` ↔ get_order_details.
  - `gold.game_id` ↔ the order_id passed to the final write action. `game_id_source` = 신고문 for the 10 tasks with `#W…` in the text, 조회 for the other 104.
- **Real vs synthetic:** everything is synthetic, but the DB is coherent and the gold is a tool trajectory.
- **Real-records alternative (needs construction):** use CFPB structured rows (complaint_id, company, product, state, zip, date_received) as the record DB and the narrative as the report. The agent then has to find the complaint_id from the narrative plus a reporter "account" of state and zip. Records and reports would both be real, and the gold complaint_id is real. The ambiguity is genuine too, since many complaints share a company and month.

**Stage 2 (ext), best for Korean: KOLD.**
- **Field mapping:**
  - `report` = comment (title as context).
  - `gold.target_nicknames` = TGT_span split on ", ", or [] when empty.
  - `target_description_only` = true when TGT is individual or group and the span is empty.
  - `content_present` = OFF.
  - `content_keywords` = OFF_span.
- **Real vs synthetic:** Korean, real, with plenty of empty-span cases.
- **Gaps:** there is no ID field. A `game_id` analog has to be injected, or taken from CFPB.
- **CFPB narratives:** the gold `company`, `product` and `date` come from real record fields. "XXXX" redactions, present in 1,188 of 1,500 rows, act as natural missing or garbled IDs. Whether the narrative itself mentions a field still needs manual annotation before it can serve as null-when-absent gold.

**Stage 1 (cls), best for Korean: 국민청원.**
- **Field mapping:** `report` = title + content; `label` = category. Pick 6 well-separated categories plus 기타. Build 판단 불가 by human relabeling of vague or very short petitions; 155 of 2,000 have content under 30 chars.
- **Caveat:** the labels are self-selected, so a cleaning pass is needed. The upside is the realistic mislabels.
- **English:** CFPB issues within one product (for example Debt collection: "Attempts to collect debt not owed", "Written notification about debt", "Took or threatened to take negative or legal action", "False statements or representation", "Communication tactics" …). They are real, but there is no native 판단 불가.
- **AI Hub 공공/민간 민원 상담** (분류 labels 상담 주제/요건/…) and **금융분야 고객상담** (작업 분류/상담 상황/상담 주제) are the strongest Korean real options. They need approval.
- **Avoid as "real":** Bitext and Tobi-Bueck are synthetic by their own READMEs.

**Running the existing pipeline on these.** Stages 1 and 2 need a domain adapter: a swapped taxonomy table and rules in `prompts.py`, and renamed schema fields (`game_id` → `order_id` / `complaint_id`). Stage 3 needs a tool shim. Stage 4 is the most portable, because it only needs claims plus records.

### Gaps
- No public dataset gives real gold for specificity (0–2) or severity (0–3). KOLD's OFF/TGT/GRP and UnSmile's 악플/욕설 vs. identity-hate categories could anchor a severity rubric for 욕설·비하, but the mapping would be my own design.
- I found no public Korean FEVER-style dataset (claim, evidence, S/R/NEI) other than KorFactScore. The KoreaScience paper on Korean fact-verification data augmentation mentions a manually built dataset, but I found no public download — [KoreaScience](https://koreascience.kr/article/CFKO202130060782846.pdf).
- I found no public dataset pairing real free-text user requests with the real database record they refer to. tau2 is synthetic, and CFPB does not publish company-side records.
