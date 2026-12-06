# Retrieval evaluation (kb-20261205-caa2887f, 1574 chunks), generated 2026-12-05 18:49:00

Queries: 69 (52 answerable, 17 with no answer in the corpus; en 48, hi 14, mr 7). DEV = odd qid (35), TEST = even qid (34).

Relevance: section-level judgements in `smart_system/rag/eval/retrieval_qrels.jsonl` (manual).

## Answerable queries, TEST half

| filter | method | n | Recall@3 | Hit@3 | MRR@10 | Hit@3 en / hi / mr (all queries) |
|---|---|---|---|---|---|---|
| label | bm25 | 26 | 0.596 | 0.846 | 0.679 | 0.971 / 0.583 / 0.667 |
| label | e5 | 26 | 0.722 | 0.923 | 0.827 | 1.000 / 1.000 / 0.500 |
| label | hybrid | 26 | 0.653 | 0.923 | 0.744 | 0.971 / 0.917 / 0.667 |
| crop | bm25 | 26 | 0.371 | 0.577 | 0.546 | 0.912 / 0.000 / 0.000 |
| crop | e5 | 26 | 0.498 | 0.769 | 0.675 | 0.971 / 0.583 / 0.167 |
| crop | hybrid | 26 | 0.442 | 0.654 | 0.614 | 0.971 / 0.000 / 0.000 |
| none | bm25 | 26 | 0.332 | 0.538 | 0.476 | 0.824 / 0.000 / 0.000 |
| none | e5 | 26 | 0.363 | 0.615 | 0.530 | 0.912 / 0.250 / 0.000 |
| none | hybrid | 26 | 0.398 | 0.577 | 0.540 | 0.882 / 0.000 / 0.000 |

Serving method (chosen on DEV): **hybrid**.

## Evidence threshold

min_score_e5 = 0.7999 (chosen on DEV). Answerable queries that keep evidence: DEV 1.000, TEST 0.962. No-answer queries rejected: DEV 0.889, TEST 0.750.

| qid | no-answer query | top e5 | filtered out | rejected |
|---|---|---|---|---|
| q053 | What is today's mandi price of tomato in Nashik? | 0.7996 | False | True |
| q054 | How do I register for the PM-KISAN scheme? | 0.8117 | False | False |
| q055 | Tomato leaf mold symptoms and control |  | True | True |
| q056 | Target spot of tomato caused by Corynespora |  | True | True |
| q057 | Cedar apple rust: orange spots on apple leaves |  | True | True |
| q058 | Grape esca (black measles) tiger-stripe leaves |  | True | True |
| q059 | Gray leaf spot of maize with rectangular lesions |  | True | True |
| q060 | Copper spray for bacterial spot of peach |  | True | True |
| q061 | Strawberry leaf scorch with purple spots |  | True | True |
| q062 | Isariopsis leaf blight of grape with angular brown spots |  | True | True |
| q063 | Which tractor loan has the lowest interest rate? | 0.7735 | False | True |
| q064 | Will it rain in Pune next week? | 0.7927 | False | True |
| q065 | What does a drip irrigation system cost per acre? | 0.8169 | False | False |
| q066 | आज मंडी में टमाटर का भाव क्या है? | 0.7738 | False | True |
| q067 | How do I care for blueberry leaves? |  | True | True |
| q068 | आलू की फसल का बीमा कैसे करवाएं? | 0.8212 | False | False |
| q069 | कांद्याचा आजचा बाजारभाव किती आहे? | 0.7812 | False | True |

Unsupported diseases if only the crop filter were applied (labels dropped):

| qid | query | top e5 | rejected by threshold |
|---|---|---|---|
| q055 | Tomato leaf mold symptoms and control | 0.8854 | False |
| q056 | Target spot of tomato caused by Corynespora | 0.8770 | False |
| q057 | Cedar apple rust: orange spots on apple leaves | 0.8632 | False |
| q058 | Grape esca (black measles) tiger-stripe leaves | 0.8683 | False |
| q059 | Gray leaf spot of maize with rectangular lesions | 0.8624 | False |
| q060 | Copper spray for bacterial spot of peach | 0.8632 | False |
| q061 | Strawberry leaf scorch with purple spots | 0.8677 | False |
| q062 | Isariopsis leaf blight of grape with angular brown spots | 0.8658 | False |

## Full serving pipeline on TEST (filter -> hybrid -> threshold -> top 3)

- answerable: n 26, got evidence 0.962, Hit@3 0.923
- no answer: n 8, rejected (INSUFFICIENT_EVIDENCE) 0.750
