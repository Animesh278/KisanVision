"""
Evaluate retrieval and calibrate the evidence threshold (rebuild Phase 6).

  python -m smart_system.rag.eval_retrieval [--no-gemini]

Reads rag/eval/retrieval_qrels.jsonl. Relevance is judged at section level (doc + section regex + optional section
types + optional text regex) and resolved to chunk ids here; every answerable query must resolve to >= 1 chunk.
Queries with an odd qid number form the DEV half (threshold and method choice), even ones the TEST half (reported).

Reports, per method (bm25, e5, gemini, hybrid = RRF(bm25, e5), hybrid_g = RRF(bm25, e5, gemini)) and filter
setting (label = crop + canonical labels as the API sends them; crop = crop only; none):
  Recall@3 (|relevant in top 3| / |relevant|), Hit@3 (>= 1 relevant in top 3) and MRR@10, overall and per language.
Then chooses min_score_e5 on DEV (max balanced accuracy of "answerable query gets >= 1 chunk" vs "no-answer query
gets nothing", in the serving filter setting) and reports it on TEST. Writes kb/retrieval_policy.json and
disease_model/reports/retrieval-<kb_version>/{retrieval_eval.json, retrieval_eval.md}.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
from pathlib import Path

import numpy as np

from smart_system.rag.ingest import KB_DIR
from smart_system.rag.retriever import Retriever

HERE = Path(__file__).resolve().parent
QRELS = HERE / "eval" / "retrieval_qrels.jsonl"
REPORTS = HERE.parents[1] / "disease_model" / "reports"
K = 3


def load_qrels() -> list[dict]:
    return [json.loads(line) for line in QRELS.read_text(encoding="utf-8").splitlines() if line.strip()]


def resolve(q: dict, chunks: list[dict]) -> set[str]:
    rel = set()
    for r in q["relevant"]:
        for c in chunks:
            if c["doc_id"] != r["doc"] or not re.search(r["section"], c["section"], re.I):
                continue
            if r.get("types") and c["section_type"] not in r["types"]:
                continue
            if r.get("text") and not re.search(r["text"], re.sub(r"\s+", " ", c["text"]), re.I):
                continue
            rel.add(c["chunk_id"])
    return rel


def fmt(v) -> str:
    return "" if v is None else f"{v:.4f}"


def is_dev(q) -> bool:
    return int(q["qid"][1:]) % 2 == 1


def filt(q, setting):
    if setting == "label":
        return q["crop"], q["labels"]
    if setting == "crop":
        return q["crop"], None
    return None, None


def metrics(rows: list[dict]) -> dict:
    if not rows:
        return {"n": 0}
    return {"n": len(rows), "recall@3": float(np.mean([r["recall"] for r in rows])),
            "hit@3": float(np.mean([r["hit"] for r in rows])), "mrr@10": float(np.mean([r["rr"] for r in rows]))}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-gemini", action="store_true")
    args = ap.parse_args()
    t0 = time.time()
    client = None
    if not args.no_gemini and (KB_DIR / "gemini.faiss").exists():
        from ai_api.settings import get_settings
        st = get_settings()
        if st.genai_key_present:
            from google import genai
            client = genai.Client(api_key=st.gemini_api_key.get_secret_value())
    r = Retriever.load(KB_DIR, gemini_client=client)
    r.policy = {}                                               # evaluate without any previous threshold
    qs = load_qrels()
    for q in qs:
        q["_rel"] = resolve(q, r.chunks)
        if q["answerable"] and not q["_rel"]:
            raise SystemExit(f"{q['qid']}: no chunk matches its relevance rule; fix the qrels")
    methods = ["bm25", "e5", "hybrid"] + (["gemini", "hybrid_g"] if client else [])
    cache = {}                                                  # (qid, setting) -> (cand, score dict)

    def ranked(q, setting, method):
        key = (q["qid"], setting)
        if key not in cache:
            crop, labels = filt(q, setting)
            cand = r.candidates(crop, labels)
            cache[key] = (cand, r.scores(q["query"], cand, use_gemini=client is not None) if len(cand) else {})
        cand, sc = cache[key]
        if not len(cand):
            return [], sc, cand
        if method == "hybrid":
            key_ = r.rrf([sc["bm25"], sc["e5"]])
        elif method == "hybrid_g":
            key_ = r.rrf([sc["bm25"], sc["e5"], sc["gemini"]])
        else:
            key_ = sc[method]
        order = np.argsort(-key_, kind="stable")
        return [r.chunks[cand[j]]["chunk_id"] for j in order], sc, cand

    results = {}
    for setting in ("label", "crop", "none"):
        for m in methods:
            rows = []
            for q in qs:
                if not q["answerable"]:
                    continue
                ids, _, _ = ranked(q, setting, m)
                rel = q["_rel"]
                ranks = [i + 1 for i, cid in enumerate(ids[:10]) if cid in rel]
                rows.append({"qid": q["qid"], "lang": q["lang"], "dev": is_dev(q),
                             "recall": len(set(ids[:K]) & rel) / len(rel), "hit": float(bool(set(ids[:K]) & rel)),
                             "rr": 1.0 / ranks[0] if ranks else 0.0})
            results[f"{setting}/{m}"] = {
                "all": metrics(rows), "dev": metrics([x for x in rows if x["dev"]]),
                "test": metrics([x for x in rows if not x["dev"]]),
                **{f"lang_{lg}": metrics([x for x in rows if x["lang"] == lg]) for lg in ("en", "hi", "mr")}}

    # method for serving: best DEV hit@3 then MRR in the label setting; Gemini only if it beats the local hybrid
    cands = [m for m in methods if m in ("hybrid", "hybrid_g")]
    best = max(cands, key=lambda m: (results[f"label/{m}"]["dev"]["hit@3"], results[f"label/{m}"]["dev"]["mrr@10"],
                                     m == "hybrid"))

    # threshold on the e5 cosine, serving setting (crop + labels when given)
    def top_e5(q):
        crop, labels = q["crop"], q["labels"]
        cand = r.candidates(crop, labels)
        if not len(cand):
            return None                                         # rejected by the filter itself
        return float(np.max(r.scores(q["query"], cand, use_gemini=False)["e5"]))

    s = {q["qid"]: top_e5(q) for q in qs}
    grid = sorted({v for v in s.values() if v is not None})

    def accuracy(tau, subset):
        ans = [q for q in subset if q["answerable"]]
        neg = [q for q in subset if not q["answerable"]]
        tpr = np.mean([s[q["qid"]] is not None and s[q["qid"]] >= tau for q in ans])
        tnr = np.mean([s[q["qid"]] is None or s[q["qid"]] < tau for q in neg])
        return float(tpr), float(tnr)

    dev = [q for q in qs if is_dev(q)]
    test = [q for q in qs if not is_dev(q)]
    scored = [(sum(accuracy(t, dev)) / 2, accuracy(t, dev)[0], -t, t) for t in grid]
    _, _, _, tau = max(scored)
    tpr_d, tnr_d = accuracy(tau, dev)
    tpr_t, tnr_t = accuracy(tau, test)
    neg_by = {q["qid"]: {"query": q["query"], "top_e5": s[q["qid"]], "filtered_out": s[q["qid"]] is None,
                         "rejected": s[q["qid"]] is None or s[q["qid"]] < tau} for q in qs if not q["answerable"]}
    # harder check: unsupported diseases if only the crop filter were applied (labels dropped)
    crop_only = {}
    for q in qs:
        if not q["answerable"] and q["labels"]:
            cand = r.candidates(q["crop"], None)
            v = float(np.max(r.scores(q["query"], cand, use_gemini=False)["e5"])) if len(cand) else None
            crop_only[q["qid"]] = {"query": q["query"], "top_e5": v, "rejected": v is None or v < tau}

    # final serving pipeline on TEST: filter -> method -> per-chunk threshold -> top 3
    final = []
    for q in test:
        res = r.search(q["query"], q["crop"], q["labels"], k=K, min_score=tau, method=best)
        keep = [c["chunk_id"] for c in res.chunks]
        final.append({"qid": q["qid"], "answerable": q["answerable"], "returned": len(keep),
                      "hit": bool(set(keep) & q["_rel"]) if q["answerable"] else None})
    fa = [x for x in final if x["answerable"]]
    fn = [x for x in final if not x["answerable"]]
    serving_test = {"answerable_n": len(fa), "answerable_hit@3": float(np.mean([x["hit"] for x in fa])),
                    "answerable_got_evidence": float(np.mean([x["returned"] > 0 for x in fa])),
                    "no_answer_n": len(fn), "no_answer_rejected": float(np.mean([x["returned"] == 0 for x in fn]))}

    man = r.manifest
    date = time.strftime("%Y-%m-%d")
    policy = {"name": "min_score_e5", "min_score_e5": tau, "method": best, "use_gemini": best == "hybrid_g",
              "metric": "balanced accuracy (answerable gets evidence / no-answer gets none), top e5 cosine",
              "split": "qrels DEV (odd qid)", "kb_version": man["kb_version"], "date": date,
              "achieved": {"dev_tpr": tpr_d, "dev_tnr": tnr_d, "test_tpr": tpr_t, "test_tnr": tnr_t}}
    (KB_DIR / "retrieval_policy.json").write_text(json.dumps(policy, indent=1), encoding="utf-8")
    out_dir = REPORTS / f"retrieval-{man['kb_version']}"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {"created": time.strftime("%Y-%m-%d %H:%M:%S"), "kb_version": man["kb_version"], "n_chunks": man["n_chunks"],
              "qrels": {"n": len(qs), "answerable": sum(q["answerable"] for q in qs),
                        "no_answer": sum(not q["answerable"] for q in qs),
                        "by_lang": {lg: sum(q["lang"] == lg for q in qs) for lg in ("en", "hi", "mr")},
                        "dev": len(dev), "test": len(test)},
              "relevant_chunks": {q["qid"]: sorted(q["_rel"]) for q in qs if q["answerable"]},
              "methods": results, "serving_method": best, "policy": policy, "no_answer": neg_by,
              "unsupported_with_crop_filter_only": crop_only, "serving_pipeline_test": serving_test,
              "seconds": round(time.time() - t0, 1)}
    (out_dir / "retrieval_eval.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    L = [f"# Retrieval evaluation ({man['kb_version']}, {man['n_chunks']} chunks), generated {report['created']}\n",
         f"Queries: {report['qrels']['n']} ({report['qrels']['answerable']} answerable, {report['qrels']['no_answer']} "
         f"with no answer in the corpus; en {report['qrels']['by_lang']['en']}, hi {report['qrels']['by_lang']['hi']}, "
         f"mr {report['qrels']['by_lang']['mr']}). DEV = odd qid ({len(dev)}), TEST = even qid ({len(test)}).\n",
         "Relevance: section-level judgements in `smart_system/rag/eval/retrieval_qrels.jsonl` (manual).\n",
         "## Answerable queries, TEST half\n", "| filter | method | n | Recall@3 | Hit@3 | MRR@10 | Hit@3 en / hi / mr (all queries) |",
         "|---|---|---|---|---|---|---|"]
    for key, v in results.items():
        st, m = key.split("/")
        L.append(f"| {st} | {m} | {v['test']['n']} | {v['test']['recall@3']:.3f} | {v['test']['hit@3']:.3f} | "
                 f"{v['test']['mrr@10']:.3f} | {v['lang_en']['hit@3']:.3f} / {v['lang_hi']['hit@3']:.3f} / "
                 f"{v['lang_mr']['hit@3']:.3f} |")
    L += [f"\nServing method (chosen on DEV): **{best}**.\n",
          f"## Evidence threshold\n", f"min_score_e5 = {tau:.4f} (chosen on DEV). Answerable queries that keep evidence: "
          f"DEV {tpr_d:.3f}, TEST {tpr_t:.3f}. No-answer queries rejected: DEV {tnr_d:.3f}, TEST {tnr_t:.3f}.\n",
          "| qid | no-answer query | top e5 | filtered out | rejected |", "|---|---|---|---|---|"]
    for qid, v in neg_by.items():
        L.append(f"| {qid} | {v['query']} | {fmt(v['top_e5'])} | {v['filtered_out']} | {v['rejected']} |")
    L += ["\nUnsupported diseases if only the crop filter were applied (labels dropped):\n",
          "| qid | query | top e5 | rejected by threshold |", "|---|---|---|---|"]
    for qid, v in crop_only.items():
        L.append(f"| {qid} | {v['query']} | {fmt(v['top_e5'])} | {v['rejected']} |")
    L += [f"\n## Full serving pipeline on TEST (filter -> {best} -> threshold -> top 3)\n",
          f"- answerable: n {serving_test['answerable_n']}, got evidence {serving_test['answerable_got_evidence']:.3f}, "
          f"Hit@3 {serving_test['answerable_hit@3']:.3f}",
          f"- no answer: n {serving_test['no_answer_n']}, rejected (INSUFFICIENT_EVIDENCE) {serving_test['no_answer_rejected']:.3f}"]
    (out_dir / "retrieval_eval.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")   # Hindi / Marathi queries on a cp1252 console
    print("\n".join(L))


if __name__ == "__main__":
    main()
