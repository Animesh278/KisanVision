"""
Evidence retrieval over the knowledge base built by ingest.py (rebuild Phase 6).

  r = Retriever.load()                       # reads kb/chunks.jsonl, kb/e5.faiss, [kb/gemini.faiss], kb/retrieval_policy.json
  res = r.search("how to manage early blight", crop="tomato", labels=["tomato__early_blight"], k=3)
  res.status in {"ok", "INSUFFICIENT_EVIDENCE"}; res.chunks = [{..chunk metadata.., "scores": {...}}]

Order: filter by crop and canonical label (and optional section types) -> rank candidates with BM25 and the dense
index(es) -> reciprocal rank fusion (k = 60) -> drop chunks whose e5 cosine to the query is below `min_score`
(calibrated on rag/eval/retrieval_qrels.jsonl by eval_retrieval.py, stored in kb/retrieval_policy.json) -> top k,
or INSUFFICIENT_EVIDENCE when nothing passes. There is never a fallback to unrelated chunks.
The local e5 index works without any API key; the Gemini index is used only when it exists, a client is given and
the policy says so.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from smart_system.rag.ingest import E5_MODEL, GEMINI_DIM, GEMINI_EMBED_MODEL, KB_DIR, passage_text

RRF_K = 60
TOKEN_RE = re.compile(r"[a-z0-9]+")
STOP = set("a an and are as at be by for from has have how i in is it its my of on or the this to what when which "
           "with do does can should will my me we our your".split())


def bm25_tokens(text: str) -> list[str]:
    return [t for t in TOKEN_RE.findall(text.lower()) if t not in STOP]


@dataclass
class RetrievalResult:
    status: str                                   # "ok" | "INSUFFICIENT_EVIDENCE"
    chunks: list = field(default_factory=list)
    reason: str | None = None
    n_candidates: int = 0
    index_version: str | None = None


class Retriever:
    def __init__(self, chunks: list[dict], e5_index, e5_model, policy: dict, manifest: dict, gemini_index=None,
                 gemini_client=None):
        from rank_bm25 import BM25Okapi
        self.chunks = chunks
        self.e5_index, self.e5_model = e5_index, e5_model
        self.gemini_index, self.gemini_client = gemini_index, gemini_client
        self.policy, self.manifest = policy, manifest
        self.version = manifest.get("kb_version")
        self._bm25_corpus = [bm25_tokens(passage_text(c)) for c in chunks]
        self._bm25 = BM25Okapi(self._bm25_corpus)
        self._E5 = e5_index.reconstruct_n(0, e5_index.ntotal) if e5_index is not None else None
        self._G = gemini_index.reconstruct_n(0, gemini_index.ntotal) if gemini_index is not None else None
        self._gq_cache: dict[str, np.ndarray] = {}
        self.last_gemini_error: str | None = None

    # ------------------------------------------------------------------ loading
    @classmethod
    def load(cls, kb_dir: str | Path = KB_DIR, e5_model=None, gemini_client=None) -> "Retriever":
        import faiss
        kb = Path(kb_dir)
        man = json.loads((kb / "manifest.json").read_text(encoding="utf-8"))
        chunks = [json.loads(line) for line in (kb / "chunks.jsonl").read_text(encoding="utf-8").splitlines() if line]
        if len(chunks) != man["n_chunks"]:
            raise RuntimeError("chunks.jsonl does not match manifest.json; rebuild with ingest.py")
        e5 = faiss.read_index(str(kb / "e5.faiss"))
        if e5.ntotal != len(chunks):
            raise RuntimeError("e5.faiss does not match chunks.jsonl; rebuild with ingest.py")
        g = None
        if (kb / "gemini.faiss").exists():
            g = faiss.read_index(str(kb / "gemini.faiss"))
            if g.ntotal != len(chunks):
                raise RuntimeError("gemini.faiss does not match chunks.jsonl; rebuild with ingest.py")
        pol_path = kb / "retrieval_policy.json"
        policy = json.loads(pol_path.read_text(encoding="utf-8")) if pol_path.exists() else {}
        if e5_model is None:
            from sentence_transformers import SentenceTransformer
            e5_model = SentenceTransformer(E5_MODEL, device="cpu")
        return cls(chunks, e5, e5_model, policy, man, g, gemini_client)

    # ------------------------------------------------------------------ scoring
    def candidates(self, crop: str | None = None, labels: list[str] | None = None,
                   section_types: list[str] | None = None) -> np.ndarray:
        idx = []
        for i, c in enumerate(self.chunks):
            if crop and crop not in c["crops"]:
                continue
            if labels and not set(labels) & set(c["canonical_labels"]):
                continue
            if section_types and c["section_type"] not in section_types:
                continue
            idx.append(i)
        return np.asarray(idx, dtype=int)

    def e5_query(self, query: str) -> np.ndarray:
        return self.e5_model.encode(["query: " + query], normalize_embeddings=True)[0].astype("float32")

    def gemini_query(self, query: str) -> np.ndarray | None:
        """Gemini query vector, or None when there is no Gemini index / client or the call fails (rate limit,
        network): retrieval then falls back to BM25 + e5 instead of failing the request. Vectors are cached
        in memory per query string (at most 512) so repeated queries cost one call."""
        if self._G is None or self.gemini_client is None:
            return None
        if query in self._gq_cache:
            return self._gq_cache[query]
        from google.genai import types
        try:
            r = self.gemini_client.models.embed_content(
                model=GEMINI_EMBED_MODEL, contents=[query],
                config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY", output_dimensionality=GEMINI_DIM))
        except Exception as e:                                   # never let GenAI outages break retrieval
            self.last_gemini_error = f"{type(e).__name__} {getattr(e, 'code', '') or ''}".strip()
            return None
        v = np.asarray(r.embeddings[0].values, dtype="float32")
        v = v / np.linalg.norm(v)
        if len(self._gq_cache) >= 512:
            self._gq_cache.pop(next(iter(self._gq_cache)))
        self._gq_cache[query] = v
        return v

    def scores(self, query: str, cand: np.ndarray, use_gemini: bool = False) -> dict[str, np.ndarray]:
        """Per-method scores for the candidate rows (same order as cand)."""
        out = {"bm25": np.asarray(self._bm25.get_scores(bm25_tokens(query)))[cand],
               "e5": self._E5[cand] @ self.e5_query(query)}
        if use_gemini:
            q = self.gemini_query(query)
            if q is not None:
                out["gemini"] = self._G[cand] @ q
        return out

    @staticmethod
    def rrf(score_lists: list[np.ndarray]) -> np.ndarray:
        fused = np.zeros(len(score_lists[0]))
        for s in score_lists:
            ranks = np.empty(len(s), dtype=int)
            ranks[np.argsort(-s, kind="stable")] = np.arange(1, len(s) + 1)
            fused += 1.0 / (RRF_K + ranks)
        return fused

    def rank(self, query: str, cand: np.ndarray, method: str = "hybrid"):
        """Return (order of cand rows best-first, per-method score dict).
        hybrid = RRF(BM25, e5); hybrid_g = RRF(BM25, e5, Gemini); or a single method name."""
        sc = self.scores(query, cand, use_gemini=method in ("hybrid_g", "gemini"))
        if method == "hybrid":
            key = self.rrf([sc["bm25"], sc["e5"]])
        elif method == "hybrid_g":
            key = self.rrf([sc[m] for m in ("bm25", "e5", "gemini") if m in sc])
        elif method == "gemini" and "gemini" not in sc and self._G is not None:
            key = self.rrf([sc["bm25"], sc["e5"]])          # Gemini call failed: fall back to hybrid
        else:
            if method not in sc:
                raise ValueError(f"method {method!r} not available")
            key = sc[method]
        return np.argsort(-key, kind="stable"), sc

    # ------------------------------------------------------------------ public
    def search(self, query: str, crop: str | None = None, labels: list[str] | None = None,
               section_types: list[str] | None = None, k: int = 3, min_score: float | None = None,
               method: str | None = None) -> RetrievalResult:
        cand = self.candidates(crop, labels, section_types)
        if not len(cand):
            return RetrievalResult("INSUFFICIENT_EVIDENCE", reason="no_documents_for_this_crop_and_condition",
                                   index_version=self.version)
        order, sc = self.rank(query, cand, method or self.policy.get("method", "hybrid"))
        tau = self.policy.get("min_score_e5") if min_score is None else min_score
        out = []
        for j in order:
            if tau is not None and sc["e5"][j] < tau:
                continue
            c = dict(self.chunks[cand[j]])
            c["scores"] = {m: float(v[j]) for m, v in sc.items()}
            out.append(c)
            if len(out) == k:
                break
        if not out:
            return RetrievalResult("INSUFFICIENT_EVIDENCE", reason="no_passage_above_min_score",
                                   n_candidates=len(cand), index_version=self.version)
        return RetrievalResult("ok", out, n_candidates=len(cand), index_version=self.version)
