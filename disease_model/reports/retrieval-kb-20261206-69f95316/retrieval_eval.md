# Retrieval evaluation (kb-20261206-69f95316, 1694 chunks), generated 2026-12-06 02:02:58

Queries: 69 (60 answerable, 9 with no answer in the corpus; en 48, hi 14, mr 7). DEV = odd qid (35), TEST = even qid (34).

Relevance: section-level judgements in `smart_system/rag/eval/retrieval_qrels.jsonl` (manual).

## Answerable queries, TEST half

| filter | method | n | Recall@3 | Hit@3 | MRR@10 | Hit@3 en / hi / mr (all queries) |
|---|---|---|---|---|---|---|
| label | bm25 | 29 | 0.589 | 0.862 | 0.712 | 0.976 / 0.583 / 0.667 |
| label | e5 | 29 | 0.703 | 0.931 | 0.845 | 1.000 / 1.000 / 0.500 |
| label | hybrid | 29 | 0.641 | 0.931 | 0.770 | 0.976 / 0.917 / 0.667 |
| crop | bm25 | 29 | 0.372 | 0.621 | 0.593 | 0.905 / 0.000 / 0.000 |
| crop | e5 | 29 | 0.488 | 0.793 | 0.686 | 0.952 / 0.583 / 0.167 |
| crop | hybrid | 29 | 0.429 | 0.690 | 0.639 | 0.952 / 0.000 / 0.000 |
| none | bm25 | 29 | 0.303 | 0.552 | 0.526 | 0.786 / 0.000 / 0.000 |
| none | e5 | 29 | 0.366 | 0.655 | 0.554 | 0.905 / 0.250 / 0.000 |
| none | hybrid | 29 | 0.372 | 0.586 | 0.568 | 0.833 / 0.000 / 0.000 |

Serving method (chosen on DEV): **hybrid**.

## Evidence threshold

min_score_e5 = 0.8194 (chosen on DEV). Answerable queries that keep evidence: DEV 0.903, TEST 0.897. No-answer queries rejected: DEV 1.000, TEST 0.800.

| qid | no-answer query | top e5 | filtered out | rejected |
|---|---|---|---|---|
| q053 | What is today's mandi price of tomato in Nashik? | 0.7996 | False | True |
| q054 | How do I register for the PM-KISAN scheme? | 0.8117 | False | True |
| q062 | Isariopsis leaf blight of grape with angular brown spots |  | True | True |
| q063 | Which tractor loan has the lowest interest rate? | 0.7735 | False | True |
| q064 | Will it rain in Pune next week? | 0.7927 | False | True |
| q065 | What does a drip irrigation system cost per acre? | 0.8169 | False | True |
| q066 | आज मंडी में टमाटर का भाव क्या है? | 0.7738 | False | True |
| q068 | आलू की फसल का बीमा कैसे करवाएं? | 0.8212 | False | False |
| q069 | कांद्याचा आजचा बाजारभाव किती आहे? | 0.7812 | False | True |

Unsupported diseases if only the crop filter were applied (labels dropped):

| qid | query | top e5 | rejected by threshold |
|---|---|---|---|
| q062 | Isariopsis leaf blight of grape with angular brown spots | 0.8658 | False |

## Full serving pipeline on TEST (filter -> hybrid -> threshold -> top 3)

- answerable: n 29, got evidence 0.897, Hit@3 0.793
- no answer: n 5, rejected (INSUFFICIENT_EVIDENCE) 0.800
