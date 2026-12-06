"""Knowledge-base helpers and retriever behaviour on a tiny synthetic KB (rebuild Phase 6). No downloads, no key."""
import json

import numpy as np
import pytest

from smart_system.rag.cibrc import active_ingredients
from smart_system.rag.ingest import heading_level, load_terms, section_type, strip_headers_footers, tag_labels, windows

faiss = pytest.importorskip("faiss")


def line(text, bold=False, page=1, y0=0.5):
    return {"text": text, "bold": bold, "page": page, "size": 11.0, "y0": y0, "y1": y0 + 0.02}


def test_heading_levels():
    assert heading_level(line("VIII. Description of diseases", True)) == 1
    assert heading_level(line("II AESA based IPM", True)) == 1
    assert heading_level(line("4) Early blight:", True)) == 2
    assert heading_level(line("Chemical control:", True)) == 3
    assert heading_level(line("Leaves showing disease symptoms", True)) == 0      # figure caption
    assert heading_level(line("4) Early blight:", False)) == 0


def test_headers_and_footers_are_removed():
    lines = [line(f"AESA based IPM – Apple {p}", page=p, y0=0.01) for p in range(1, 11)]
    lines += [line(str(p), page=p, y0=0.95) for p in range(1, 11)] + [line("Spray mancozeb", page=3)]
    assert [ln["text"] for ln in strip_headers_footers(lines, 10)] == ["Spray mancozeb"]


def test_label_tagging_uses_headings_crop_and_table():
    terms = load_terms()
    # heading wins over a passing mention of another disease in the text
    assert tag_labels(["tomato"], "VIII. Description of diseases", ["4) Early blight:"],
                      "Transplants with the late blight fungus die", terms) == ["tomato__early_blight"]
    # names broken across PDF lines still match; crop restriction keeps potato terms off tomato
    assert tag_labels(["maize"], "", ["Practices"], "Common\nrust, Polysora rust", terms) == ["maize__common_rust"]
    assert "potato__late_blight" not in tag_labels(["tomato"], "", ["Late blight"], "", terms)
    # bare 'leaf blight' (maydis = southern) is NOT northern leaf blight
    assert tag_labels(["maize"], "", ["Maydis leaf blight"], "", terms) == []
    assert tag_labels(["grape"], "XIII. Do’s and Don’ts in IPM", [""], "x", terms) == ["grape__healthy"]


def test_section_types():
    assert section_type("IV. Crop stage-wise IPM", "") == "management"
    assert section_type("VIII. Description of diseases", "") == "disease_description"
    assert section_type("II. AESA based IPM", "") == "monitoring"


def test_windows_overlap_and_limit():
    tok = lambda t: t.split()                                                     # noqa: E731
    lines = [line(" ".join(["w"] * 100)) for _ in range(12)]                      # 1,200 "tokens"
    w = windows(lines, tok)
    assert all(sum(len(tok(x["text"])) for x in win) <= 450 for win in w)
    assert len(w) >= 3 and any(set(map(id, a)) & set(map(id, b)) for a, b in zip(w, w[1:]))   # overlap


def test_active_ingredient_names():
    assert active_ingredients("Azoxystrobin 18.2% w/w + Cyproconazole 7.3% w/w SC") == ["azoxystrobin", "cyproconazole"]
    assert active_ingredients("Mancozeb 75% WP") == ["mancozeb"]
    assert active_ingredients("Bitertanol25%WP") == ["bitertanol"]


class FakeE5:
    """Bag-of-words 'embedding' so retriever tests need no model download."""
    vocab = ["blight", "spray", "mancozeb", "rust", "maize", "price", "market", "tomato", "symptoms", "ring"]

    def encode(self, texts, normalize_embeddings=True, **kw):
        V = np.array([[t.lower().count(w) for w in self.vocab] for t in texts], dtype="float32") + 1e-3
        return V / np.linalg.norm(V, axis=1, keepdims=True)


@pytest.fixture
def kb(tmp_path):
    from smart_system.rag.ingest import passage_text, write_index
    chunks = [
        {"chunk_id": "d-0", "doc_id": "d", "title": "T", "publisher": "P", "url": "u", "page": 1, "page_end": 1,
         "section": "Early blight", "crops": ["tomato"], "canonical_labels": ["tomato__early_blight"],
         "section_type": "management", "language": "en", "n_tokens": 9, "text": "spray mancozeb for blight blight"},
        {"chunk_id": "d-1", "doc_id": "d", "title": "T", "publisher": "P", "url": "u", "page": 2, "page_end": 2,
         "section": "Early blight", "crops": ["tomato"], "canonical_labels": ["tomato__early_blight"],
         "section_type": "disease_description", "language": "en", "n_tokens": 9, "text": "symptoms ring ring blight"},
        {"chunk_id": "m-0", "doc_id": "m", "title": "M", "publisher": "P", "url": "u", "page": 1, "page_end": 1,
         "section": "Common rust", "crops": ["maize"], "canonical_labels": ["maize__common_rust"],
         "section_type": "management", "language": "en", "n_tokens": 9, "text": "maize rust spray"}]
    (tmp_path / "chunks.jsonl").write_text("\n".join(json.dumps(c) for c in chunks) + "\n")
    write_index(FakeE5().encode(["passage: " + passage_text(c) for c in chunks]), tmp_path / "e5.faiss")
    (tmp_path / "manifest.json").write_text(json.dumps({"kb_version": "kb-test", "n_chunks": 3}))
    (tmp_path / "retrieval_policy.json").write_text(json.dumps({"min_score_e5": 0.5, "method": "hybrid"}))
    from smart_system.rag.retriever import Retriever
    return Retriever.load(tmp_path, e5_model=FakeE5())


def test_filter_by_crop_and_label(kb):
    res = kb.search("blight spray", crop="tomato", labels=["tomato__early_blight"])
    assert res.status == "ok" and {c["chunk_id"] for c in res.chunks} <= {"d-0", "d-1"}
    assert res.chunks[0]["chunk_id"] == "d-0" and res.index_version == "kb-test"


def test_unsupported_label_is_insufficient_evidence(kb):
    res = kb.search("leaf mold", crop="tomato", labels=["tomato__leaf_mold"])
    assert res.status == "INSUFFICIENT_EVIDENCE" and res.chunks == []
    assert res.reason == "no_documents_for_this_crop_and_condition"


def test_off_topic_query_is_rejected_by_min_score(kb):
    res = kb.search("market price", crop="tomato")
    assert res.status == "INSUFFICIENT_EVIDENCE" and res.reason == "no_passage_above_min_score"


def test_never_pads_with_other_crops(kb):
    res = kb.search("rust spray", crop="tomato", min_score=-1, k=3)
    assert all("tomato" in c["crops"] for c in res.chunks)


class _FailingModels:
    def embed_content(self, **kw):
        raise RuntimeError("429 RESOURCE_EXHAUSTED")


class _FailingGemini:
    models = _FailingModels()


def test_gemini_failure_falls_back_to_local_retrieval(kb):
    from smart_system.rag.retriever import Retriever
    g = np.zeros((3, 4), dtype="float32")
    r = Retriever(kb.chunks, kb.e5_index, kb.e5_model, {"min_score_e5": 0.5, "method": "hybrid_g"}, kb.manifest,
                  gemini_index=None, gemini_client=_FailingGemini())
    r._G = g                                            # a Gemini index exists, but the query call fails
    for method in ("hybrid_g", "gemini"):
        res = r.search("blight spray", crop="tomato", labels=["tomato__early_blight"], method=method)
        assert res.status == "ok" and res.chunks[0]["chunk_id"] == "d-0"
        assert "gemini" not in res.chunks[0]["scores"]
    assert r.last_gemini_error and "RuntimeError" in r.last_gemini_error
