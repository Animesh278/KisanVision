# Knowledge base (rebuild Phase 6, extended in Phase 10)

Research prototype. The Crop Doctor cites only passages from the documents below; it does not cite the
project-written notes used before the rebuild (deleted on 2026-12-06; in git history, commit f26a073).

## Sources

The Phase 6 sources are Government of India publications downloaded from official websites on 2026-12-05. Phase 10
added nine non-Indian extension documents (downloaded 2026-12-06) for diseases and a crop that no Indian document
found during the rebuild describes (see "Non-Indian sources" below). `smart_system/rag/sources.yaml` records URL,
sha256, size, access date and a licence note for each. The Indian documents state no explicit licence; all documents
are cited with attribution and a link, and the raw files are not redistributed (they live in
`$KV_DATA_ROOT/knowledge_base/raw/`, outside git).

| id | document | crop id(s) | role |
|---|---|---|---|
| niphm-ipm-tomato | AESA based IPM Package: Tomato (NIPHM / DPPQS, 2014) | tomato | corpus |
| niphm-ipm-potato | AESA based IPM Package: Potato (2014) | potato | corpus |
| niphm-ipm-maize | AESA based IPM Package: Maize (2014) | maize | corpus |
| niphm-ipm-grapes | AESA based IPM Package: Grapes (2014) | grape | corpus |
| niphm-ipm-apple | AESA based IPM Package: Apple (2014) | apple | corpus |
| niphm-ipm-chilli-capsicum | AESA based IPM Package: Chillies/Capsicum (2014) | pepper_bell | corpus |
| niphm-ipm-citrus | AESA based IPM Package: Citrus (2014) | orange | corpus |
| niphm-ipm-cherry | AESA based IPM Package: Cherry (2016) | cherry | corpus |
| niphm-ipm-peach | AESA based IPM Package: Peach (2015) | peach | corpus |
| niphm-ipm-strawberry | AESA based IPM Package: Strawberry (2016) | strawberry | corpus |
| niphm-ipm-raspberry | AESA based IPM Package: Raspberry (2016) | raspberry | corpus |
| niphm-ipm-soybean | AESA based IPM Package: Soybean (2014) | soybean | corpus |
| niphm-ipm-cucurbits | AESA based IPM Package: Cucurbitaceous Vegetable Crops, incl. squash (2014) | squash | corpus |
| uky-ppfs-fr-t-05-cedar-apple-rust | Cedar-Apple Rust, PPFS-FR-T-05 (University of Kentucky Extension, 2015) | apple | corpus, Phase 10 |
| tamu-eplp-034-grapevine-trunk-diseases | Grapevine Trunk Diseases, EPLP-034 (Texas A&M AgriLife Extension, 2017) | grape | corpus, Phase 10 |
| plantwise-grey-leaf-spot-maize-zambia | Grey leaf spot disease management in maize (CABI Plantwise factsheet, Zambia, 2013; CC-BY-SA 4.0) | maize | corpus, Phase 10 |
| udel-gray-leaf-spot-quick | Gray Leaf Spot, quick version (University of Delaware Extension, 2025) | maize | corpus, Phase 10 |
| aces-anr-2962-peach-bacterial-spot | Bacterial Spot Treatment in Peaches, ANR-2962 (Alabama Extension, 2025; "All rights reserved") | peach | corpus, Phase 10 |
| ufifas-pp359-strawberry-leaf-spots | Leaf Spot Diseases of Strawberry, PP359 (University of Florida IFAS, 2020) | strawberry | corpus, Phase 10 |
| uky-ppfs-vg-52-tomato-leaf-mold | Leaf Mold of Tomato, PPFS-VG-52 (University of Kentucky Extension, 2025) | tomato | corpus, Phase 10 |
| ufifas-pp351-tomato-target-spot | Target Spot of Tomato in Florida, PP351 (University of Florida IFAS, 2019) | tomato | corpus, Phase 10 |
| ufifas-pp348-blueberry-leaf-diseases | Florida Blueberry Leaf Disease Guide, PP348 (University of Florida IFAS, 2019) | blueberry | corpus, Phase 10 |
| cibrc-mup-fungicides | CIB&RC Major uses of pesticides: Fungicides (as on 30.09.2026) | all | registry (`cibrc_uses.csv`) |
| cibrc-mup-biofungicides | CIB&RC Major uses of pesticides: Bio-fungicides (as on 30.09.2026) | all | registry |
| cibrc-mup-insecticides | CIB&RC Major uses of pesticides: Insecticides (as on 30.09.2026) | all | registry |

Years for NIPHM packages are the PDF creation dates; years for the Phase 10 documents are the dates printed in them.
TNAU Agritech, ICAR-CPRI and ICAR-IIMR refused connections from the build machine on 2026-12-05 and are not included.

### Non-Indian sources (Phase 10)

The nine Phase 10 documents were written for farmers in the USA and Zambia, not India. They describe the disease, its
symptoms and its cultural management correctly, but their product names, doses (often in lb/acre or fl oz per
100 gal) and spray calendars are not Indian recommendations. Two safeguards apply unchanged:
- every chemical a GenAI answer names is annotated with its CIB&RC status for the crop (`registered` or
  `not_in_cibrc_major_uses_for_crop`), and the fixed safety note tells the farmer to use only registered products;
- a dose may reach the farmer only if it appears in a cited passage. The dose detector now also recognises
  imperial units (lb, oz, fl oz, pt, qt, gal per acre / A / gallon), so an invented imperial dose is withheld too.
The Alabama peach sheet is "All rights reserved"; it is quoted only in short cited passages for non-commercial
research. A deployment in India should replace these documents with Indian ones when they become available.

## Coverage of the classifier's disease classes

25 of the 26 disease classes and 10 of the 12 healthy classes have at least one tagged passage
(`kb-20261206-69f95316`).

From the NIPHM packages (Phase 6): apple scab, apple black rot, cherry powdery mildew, grape black rot, maize common
rust, maize northern (turcicum) leaf blight, orange huanglongbing (greening), bell-pepper bacterial spot (from the
chilli/capsicum package), potato early blight, potato late blight, squash powdery mildew, tomato bacterial spot,
early blight, late blight, mosaic virus, septoria leaf spot, spider mites, yellow leaf curl virus.

From the Phase 10 documents (passages tagged by `label_terms.csv`, then every tagged passage of the new documents
reviewed by hand; corrections in `label_overrides.csv`): apple cedar rust (12 passages), grape esca (8), maize gray
leaf spot (3), peach bacterial spot (7), strawberry leaf scorch (3), tomato leaf mold (5), tomato target spot (9),
blueberry healthy (7: introduction, symptom key, general leaf-disease management, calendar).

**Still not covered (the API answers `INSUFFICIENT_EVIDENCE`):** grape (Isariopsis / Pseudocercospora) leaf blight,
and the maize and soybean healthy classes. The NIPHM grape package's "Leaf blight" heading names no pathogen, and the
National Horticulture Board's grape "leaf blight" is caused by Alternaria, a different fungus, so neither is mapped;
no extension document on Isariopsis leaf spot was found.

## Build

```
python -m smart_system.rag.fetch_sources          # download + sha256 into sources.yaml
python -m smart_system.rag.ingest --gemini         # chunks, e5 index, Gemini index, manifest (needs GEMINI_API_KEY for --gemini)
python -m smart_system.rag.cibrc                   # cibrc_uses.csv
python -m smart_system.rag.eval_retrieval          # metrics + kb/retrieval_policy.json
```

- **Extraction:** PyMuPDF, line level with page numbers; running headers and footers removed (lines at the page
  edge repeated on >= 30 % of pages, bare page numbers).
- **Chunking:** heading-aware. Roman-numbered sections are level 1, bold disease / pest / topic headings level 2,
  "Damage symptoms", "Chemical control" etc. level 3; bold figure captions are not headings. A chunk never spans two
  level-2 headings, except that sections under 120 tokens are merged with the next one of the same level-1 section;
  long sections are split at 450 tokens with ~15 % overlap (multilingual-e5 tokenizer). This is below the 300–500
  tokens in the master prompt for many chunks (median about 200): keeping one disease per chunk keeps the labels
  clean, which matters more for filtering than the chunk length.
- **Metadata:** `chunk_id, doc_id, title, publisher, url, page, page_end, section, crops, canonical_labels,
  section_type, language, n_tokens`.
- **Labels:** `label_terms.csv` maps disease names and pathogen names to canonical labels (heading match first, text
  match only when no heading matched, restricted to the document's crop; `*__healthy` is assigned to monitoring and
  prevention sections). Every tagged chunk was reviewed by hand on 2026-12-05; corrections are in
  `label_overrides.csv` with reasons.
- **Indexes:** `intfloat/multilingual-e5-small` (local, no key, works for Hindi and Marathi queries),
  `gemini-embedding-001` at 768 dimensions (optional), BM25 rebuilt at load time.
- **Gemini index status (kb-20261205-caa2887f): not built.** The free tier allows 1,000 embed requests per day per
  project and model (`EmbedContentRequestsPerDayPerProjectPerModel-FreeTier`), and each passage is one request, so
  the 1,574 passages need two days of quota. 980 vectors are cached in `.tmp/gemini_embed_cache/`; rerunning
  `ingest --gemini` on a later day embeds only the other 594. A failed Gemini build is not fatal: the manifest records
  `indexes.gemini.built = false` with the reason and the KB serves on BM25 + e5. Query embeddings would draw on the
  same daily quota, which is one more reason serving must not depend on Gemini.

Current build (`kb/manifest.json`, `kb-20261206-69f95316`): 22 documents, 1,694 chunks, tokens min 25 / median 207 /
max 450; 30 label overrides applied. The 1,574 chunks of the Phase 6 build are unchanged in text and labels (checked
against `kb-20261205-caa2887f` before embedding). The Gemini index was not rebuilt (`ingest` without `--gemini`).

## Retrieval

Filter by crop and canonical labels from the server-side decision -> BM25 and dense ranking -> reciprocal rank
fusion -> passages below the calibrated e5 cosine threshold are dropped -> top 3 or `INSUFFICIENT_EVIDENCE`.
If a Gemini index exists and a Gemini query call fails (rate limit, network), ranking falls back to BM25 + e5.

Evaluation: `disease_model/reports/retrieval-kb-20261206-69f95316/retrieval_eval.md`, from
`python -m smart_system.rag.eval_retrieval --no-gemini` on 69 hand-judged queries (60 answerable, 9 with no answer in
the corpus; 48 English, 14 Hindi, 7 Marathi). Method and threshold are chosen on the DEV half (odd qid) and reported on
the TEST half (even qid), by the rule fixed in Phase 6. `kb/retrieval_policy.json`: method `hybrid` (BM25 + e5),
`min_score_e5` 0.8194.

Phase 10 changes to the judgements (`retrieval_qrels.jsonl`): the 7 queries about tomato leaf mold, tomato target
spot, cedar apple rust, grape esca, maize gray leaf spot, peach bacterial spot and strawberry leaf scorch (q055–q061)
were no-answer queries and are now answerable, judged against the new documents' sections. q067 ("How do I care for
blueberry leaves?") was a no-answer query because no blueberry document existed; it is now answerable from the UF/IFAS
guide. That change was made after seeing it pass the threshold in the first Phase 10 run, so it is a post-hoc
correction. It moved a DEV query, which raised DEV no-answer rejection from 0.800 to 1.000; the threshold did not
change. q062 (Isariopsis leaf blight) stays a no-answer query.

| TEST half, label filter | Recall@3 | Hit@3 | MRR@10 |
|---|---|---|---|
| BM25 | 0.589 | 0.862 | 0.712 |
| e5 | 0.703 | 0.931 | 0.845 |
| hybrid (served) | 0.641 | 0.931 | 0.770 |

Full serving pipeline on TEST: 26 of 29 answerable queries get evidence (0.897), Hit@3 0.793; 4 of 5 no-answer queries
are rejected (0.800). Phase 6 KB for comparison (26 answerable, 8 no-answer TEST queries; 3 of those no-answer queries
are answerable now): 0.962, Hit@3 0.923, rejected 0.750.

What this means, and its limits:
- **The threshold rose and costs Hindi and Marathi questions.** With fewer no-answer queries on DEV (4, down from 9), the DEV rule
  picked 0.8194 instead of 0.7999. On the TEST half of the new KB, the old threshold would give 28 of 29 queries
  evidence and 27 a relevant passage in the top 3; the new one gives 26 and 23. All 6 queries whose result changed
  are Hindi or Marathi (`threshold_shift.json` in the same report folder), because cross-lingual e5 scores are lower.
  The threshold was not changed after seeing this: doing so would tune it on TEST. Case queries are written by the
  server in English, so the case evidence is not affected. Follow-up questions were: in the Phase 10 demo run, "How do
  I manage this in my field?" on a potato early-blight case got no evidence at 0.8194, because the question names no
  disease. Since Phase 10 the server prefixes a follow-up question with the case's stored diagnosis
  (`follow_up_query` in `ai_api/routes/crop_doctor.py`, e.g. "Potato early blight: How do I manage this in my
  field?"). With that, all 6 eligible demo cases got evidence for that question, and all 5 eligible samples for its Hindi
  translation
  (`reports/demo_2026-12-06_effb0-v3.json`; the Hindi run was a check in `.tmp/`, not a report). The retrieval
  evaluation above scores the query text alone and does not measure this change. The cost: an off-topic question
  ("What is today's mandi price of tomato in Nashik?") was still rejected on 3 of the 5 eligible demo cases, but on the
  2 UNCERTAIN cases it got 2 disease passages (`.tmp/phase10/probe_offtopic.json`). The follow-up prompt tells Gemini
  to return no answer when the passages do not answer the question (`smart_system/rag/advisor.py`); that was not
  re-tested live, to save quota.
- **The label filter does most of the work.** The Isariopsis query is rejected because no passage carries its label.
  With the crop filter alone it scores e5 0.866, above the threshold, and would get passages about other grape
  diseases.
- **The e5 threshold separates poorly.** Off-topic questions score 0.7735–0.8212 (top e5), in the same range as answerable ones.
  At 0.8194 the threshold rejects mandi price, weather, tractor loan, PM-KISAN and drip-irrigation cost, and passes
  crop insurance in Hindi (0.821). These can reach retrieval only as follow-up questions, where the label filter
  still limits the passages to the case's disease.
- On TEST, e5 alone ranks better than the served hybrid (Recall@3 0.703 vs 0.641). The method was fixed on DEV and is
  not changed after seeing TEST; 69 queries, 29 answerable per TEST half, is a small sample.
- Hindi and Marathi: Hit@3 over all queries with the label filter is 0.917 (hi, 12) and 0.667 (mr, 6) for hybrid
  (before the threshold); BM25 alone cannot match Devanagari queries to English passages once the label filter is
  removed (0.000). The UI offers English and Hindi only since Phase 9b; the Marathi queries stay in the set.
