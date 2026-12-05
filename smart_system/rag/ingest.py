"""
Build the knowledge base from the downloaded sources (rebuild Phase 6).

  python -m smart_system.rag.ingest [--gemini] [--kb-dir smart_system/rag/kb]

Steps
 1. PDF text with PyMuPDF (line level: text, bold, font size, position, page number). Raw files are read from
    $KV_DATA_ROOT/knowledge_base/raw and checked against the sha256 in sources.yaml.
 2. Running headers / footers removed: lines in the top or bottom 7 % of the page whose text (digits masked)
    repeats on >= 30 % of the pages, and bare page numbers.
 3. Headings: bold, short lines. Level 1 = roman-numbered sections ("VIII. Description of diseases"); level 3 =
    sub-labels ("Damage symptoms", "Chemical control", ...); every other bold heading is level 2 (a disease, pest
    or topic). Heading lines stay in the text too, so nothing is dropped.
 4. Chunks never cross a level-2 heading, except that sections shorter than MIN_TOKENS are merged with the next
    section of the same level-1 heading. Long sections are split into windows of at most MAX_TOKENS with ~15 %
    overlap. Tokens are counted with the multilingual-e5 tokenizer (the local embedding model).
 5. Metadata per chunk: chunk_id, doc_id, title, publisher, url, page, page_end, section, crops, canonical_labels,
    section_type, language, n_tokens. canonical_labels come from label_terms.csv (level-2 heading match first,
    text match only if no heading matched; restricted to the document's crops), then label_overrides.csv
    (manual review) is applied.
 6. Indexes: multilingual-e5-small (always; no API key needed) and, with --gemini and a key,
    gemini-embedding-001 (768-d). BM25 is rebuilt from chunks.jsonl at load time.
 Output in kb_dir: chunks.jsonl, e5.faiss, [gemini.faiss], manifest.json.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import time
from collections import Counter
from pathlib import Path

import numpy as np

from smart_system.rag.fetch_sources import load_sources, raw_dir, raw_path, sha256

HERE = Path(__file__).resolve().parent
KB_DIR = HERE / "kb"
E5_MODEL = "intfloat/multilingual-e5-small"
GEMINI_EMBED_MODEL = "gemini-embedding-001"
GEMINI_DIM = 768
MIN_TOKENS, MAX_TOKENS, OVERLAP = 120, 450, 0.15
L1_RE = re.compile(r"^\s*[IVX]{1,5}\s*(\.\s*|\s+)(?=[A-Z])")   # "VIII. Description", "II AESA based IPM"
L3_RE = re.compile(r"^\s*(\d+[.)]\s*)?(damage symptoms?|disease symptoms?|symptoms?( of damage)?|survival and spread|"
                   r"favou?rable conditions?|cultural (control|practices|methods?)|chemical control|biological control|"
                   r"mechanical control|physical control|management|disease cycles?|life cycle|identification|"
                   r"primary\s*:|secondary\s*:|natural enemies|photos? by|source|egg|larva|pupa|adult|nymph)",
                   re.I)
CAPTION_RE = re.compile(r"(showing|photo|symptoms? on |^\s*(\d+\s*[.,:)]?\s*)+:?\s*$|^\s*fig|^\s*plate|"
                        r"^\s*source\s*:|http)", re.I)    # bold figure captions are not headings
BULLETS = re.compile("[▪●•]")


# ----------------------------------------------------------------------------------------------- PDF to lines
def pdf_lines(path: Path) -> tuple[list[dict], int]:
    import pymupdf
    doc = pymupdf.open(path)
    out = []
    for pn in range(doc.page_count):
        page = doc[pn]
        H = page.rect.height
        for b in page.get_text("dict")["blocks"]:
            for ln in b.get("lines", []):
                spans = [s for s in ln["spans"] if s["text"].strip()]
                if not spans:
                    continue
                text = BULLETS.sub("•", "".join(s["text"] for s in spans))
                text = re.sub(r"\s+", " ", text).strip()
                if not text:
                    continue
                chars = sum(len(s["text"].strip()) for s in spans)
                bold_chars = sum(len(s["text"].strip()) for s in spans
                                 if s["flags"] & 16 or "bold" in s.get("font", "").lower())
                out.append({"page": pn + 1, "text": text, "bold": bold_chars >= 0.6 * chars,
                            "size": max(s["size"] for s in spans), "y0": ln["bbox"][1] / H, "y1": ln["bbox"][3] / H})
    return out, doc.page_count


def strip_headers_footers(lines: list[dict], n_pages: int) -> list[dict]:
    mask = lambda t: re.sub(r"\d+", "#", t.lower())   # noqa: E731
    edge = [ln for ln in lines if ln["y0"] < 0.07 or ln["y1"] > 0.93]
    pages_with = Counter()
    for key in {(mask(ln["text"]), ln["page"]) for ln in edge}:
        pages_with[key[0]] += 1
    repeated = {k for k, c in pages_with.items() if c >= max(3, 0.3 * n_pages)}
    keep = []
    for ln in lines:
        at_edge = ln["y0"] < 0.07 or ln["y1"] > 0.93
        if at_edge and (mask(ln["text"]) in repeated or re.fullmatch(r"[\d\s\-–]+", ln["text"])):
            continue
        keep.append(ln)
    return keep


def heading_level(ln: dict) -> int:
    t = ln["text"]
    if not ln["bold"] or len(t) > 120 or len(t.split()) > 16 or t[:1].islower() or CAPTION_RE.search(t):
        return 0
    if L1_RE.match(t):
        return 1
    if L3_RE.match(t):
        return 3
    return 2


# ----------------------------------------------------------------------------------------------- sections
def sections(lines: list[dict]) -> list[dict]:
    """Group lines into sections keyed by (level-1 heading, level-2 heading)."""
    out, l1, l2 = [], "", ""
    cur = None
    for ln in lines:
        lvl = heading_level(ln)
        if lvl == 1:
            l1, l2 = ln["text"], ""
        elif lvl == 2:
            if cur and cur["l1"] == l1 and cur["lines"] and all(heading_level(x) == 2 for x in cur["lines"]) \
                    and cur["lines"][-1]["page"] == ln["page"]:
                l2 = f"{l2} {ln['text']}"           # a heading wrapped over two bold lines
                cur["l2"] = l2
                cur["lines"].append(ln)
                continue
            l2 = ln["text"]
        if cur is None or cur["l1"] != l1 or cur["l2"] != l2:
            cur = {"l1": l1, "l2": l2, "lines": []}
            out.append(cur)
        cur["lines"].append(ln)
    return out


def section_type(l1: str, text: str) -> str:
    s = l1.lower()
    rules = [("description of diseases", "disease_description"), ("disease", "disease_description"),
             ("description of insect", "pest_description"), ("description of", "description"),
             ("stage", "management"), ("insecticide resistance", "management"), ("ecological engineering", "prevention"),
             ("resistant", "prevention"), ("aesa", "monitoring"), ("agro-ecosystem", "monitoring"),
             ("field scouting", "monitoring"), ("surveillance", "monitoring"), ("trap", "monitoring"),
             ("safety", "safety"), ("do", "safety"), ("nutritional", "nutrition"), ("pests", "pest_list")]
    for key, val in rules:
        if key in s:
            return val
    return "general"


# ----------------------------------------------------------------------------------------------- labels
def load_terms() -> list[dict]:
    with open(HERE / "label_terms.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def term_hit(term: str, text: str) -> bool:
    text = re.sub(r"\s+", " ", text)                          # PDF line breaks inside names ("Common<newline>rust")
    return re.search(r"(?<![a-z])" + re.escape(term.lower()) + r"(?:e?s)?(?![a-z])", text.lower()) is not None   # plural ok


def tag_labels(crops: list[str], l1: str, l2_headings: list[str], text: str, terms: list[dict]) -> list[str]:
    name_terms = [t for t in terms if t["match"] == "name" and t["canonical_label"].split("__")[0] in crops]
    heads = " | ".join(l2_headings)
    labels = {t["canonical_label"] for t in name_terms if term_hit(t["term"], heads)}
    if not labels:
        labels = {t["canonical_label"] for t in name_terms if term_hit(t["term"], text)}
    for t in terms:
        if t["match"] == "l1" and term_hit(t["term"], l1):
            labels |= {t["canonical_label"].replace("*", c) for c in crops}
    return sorted(labels)


def apply_overrides(chunks: list[dict]) -> int:
    p = HERE / "label_overrides.csv"
    if not p.exists():
        return 0
    by_id = {c["chunk_id"]: c for c in chunks}
    n = 0
    with open(p, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            c = by_id.get(r["chunk_id"])
            if c is None:
                raise SystemExit(f"label_overrides.csv: unknown chunk_id {r['chunk_id']} (chunking changed? re-review)")
            labs = set(c["canonical_labels"])
            labs = labs | {r["canonical_label"]} if r["action"] == "add" else labs - {r["canonical_label"]}
            c["canonical_labels"] = sorted(labs)
            n += 1
    return n


# ----------------------------------------------------------------------------------------------- chunking
def windows(lines: list[dict], tok) -> list[list[dict]]:
    """Split a list of lines into windows of <= MAX_TOKENS with ~OVERLAP token overlap (line granularity)."""
    n = [len(tok(ln["text"])) for ln in lines]
    if sum(n) <= MAX_TOKENS:
        return [lines]
    out, i = [], 0
    while i < len(lines):
        j, total = i, 0
        while j < len(lines) and (total + n[j] <= MAX_TOKENS or j == i):
            total += n[j]
            j += 1
        out.append(lines[i:j])
        if j >= len(lines):
            break
        back, k = 0, j
        while k > i + 1 and back < OVERLAP * MAX_TOKENS:      # step back ~15 % of a window for overlap
            k -= 1
            back += n[k]
        i = max(k, i + 1)
    return out


def chunk_document(src: dict, lines: list[dict], terms: list[dict], tok) -> list[dict]:
    secs = sections(lines)
    merged, buf = [], None                                    # merge tiny sections within the same level-1 heading
    for s in secs:
        ntok = sum(len(tok(ln["text"])) for ln in s["lines"])
        if buf and buf["l1"] == s["l1"] and (buf["ntok"] < MIN_TOKENS) and buf["ntok"] + ntok <= MAX_TOKENS:
            buf["lines"] += s["lines"]
            buf["l2s"].append(s["l2"])
            buf["ntok"] += ntok
            continue
        buf = {"l1": s["l1"], "l2s": [s["l2"]], "lines": list(s["lines"]), "ntok": ntok}
        merged.append(buf)
    chunks = []
    for s in merged:
        l2s = [x for x in s["l2s"] if x]
        for win in windows(s["lines"], tok):
            text = "\n".join(ln["text"] for ln in win)
            if len(tok(text)) < 25:                           # stray captions / single words
                continue
            section = " > ".join(x for x in [s["l1"], " / ".join(dict.fromkeys(l2s))] if x)[:300]
            chunks.append({
                "chunk_id": f"{src['id']}-{len(chunks):04d}", "doc_id": src["id"], "title": src["title"],
                "publisher": src["publisher"], "url": src["url"], "page": win[0]["page"], "page_end": win[-1]["page"],
                "section": section, "crops": src["crops"],
                "canonical_labels": tag_labels(src["crops"], s["l1"], l2s, text, terms),
                "section_type": section_type(s["l1"], text), "language": "en", "n_tokens": len(tok(text)),
                "text": text})
    return chunks


# ----------------------------------------------------------------------------------------------- embeddings
def e5_model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(E5_MODEL, device="cpu")


def passage_text(c: dict) -> str:
    return f"{c['title']}. {c['section']}\n{c['text']}"


def embed_e5(model, chunks: list[dict]) -> np.ndarray:
    return model.encode(["passage: " + passage_text(c) for c in chunks], batch_size=32, normalize_embeddings=True,
                        show_progress_bar=False).astype("float32")


GEMINI_CACHE = HERE.parents[1] / ".tmp" / "gemini_embed_cache"


def embed_gemini(chunks: list[dict], api_key: str, batch: int = 20, pace_s: float = 15.0) -> np.ndarray:
    """gemini-embedding-001 (RETRIEVAL_DOCUMENT, 768-d). Each vector is cached under .tmp/ by the sha1 of its
    passage text, so a run stopped by rate limits resumes where it stopped. The key is never printed.
    Paced at `batch` passages per `pace_s` seconds (~80/min): unpaced batches of 50 hit HTTP 429 on the free tier
    after ~150 passages on 2026-12-05 and stayed limited for >10 min."""
    from google import genai
    from google.genai import types
    client = genai.Client(api_key=api_key)
    GEMINI_CACHE.mkdir(parents=True, exist_ok=True)
    texts = [passage_text(c) for c in chunks]
    keys = [hashlib.sha1(f"{GEMINI_EMBED_MODEL}|{GEMINI_DIM}|{t}".encode("utf-8")).hexdigest() for t in texts]
    todo = [i for i, k in enumerate(keys) if not (GEMINI_CACHE / f"{k}.npy").exists()]
    print(f"[ingest] gemini: {len(texts) - len(todo)} cached, {len(todo)} to embed", flush=True)
    for j in range(0, len(todo), batch):
        idx = todo[j:j + batch]
        for attempt in range(8):
            try:
                r = client.models.embed_content(model=GEMINI_EMBED_MODEL, contents=[texts[i] for i in idx],
                                                config=types.EmbedContentConfig(task_type="RETRIEVAL_DOCUMENT",
                                                                                output_dimensionality=GEMINI_DIM))
                break
            except Exception as e:                       # 429 / transient: back off
                if attempt == 7 or "PerDay" in str(e):   # daily quota: retrying today cannot help
                    raise
                wait = 30 * (attempt + 1)
                print(f"[ingest] gemini batch {j}: {type(e).__name__} {getattr(e, 'code', '')}; retry in {wait}s",
                      flush=True)
                time.sleep(wait)
        for i, e in zip(idx, r.embeddings):
            np.save(GEMINI_CACHE / f"{keys[i]}.npy", np.asarray(e.values, dtype="float32"))
        print(f"[ingest] gemini embedded {min(j + batch, len(todo))}/{len(todo)}", flush=True)
        if j + batch < len(todo):
            time.sleep(pace_s)
    E = np.stack([np.load(GEMINI_CACHE / f"{k}.npy") for k in keys])
    return E / np.linalg.norm(E, axis=1, keepdims=True)


def write_index(E: np.ndarray, path: Path):
    import faiss
    idx = faiss.IndexFlatIP(E.shape[1])
    idx.add(E)
    faiss.write_index(idx, str(path))


def file_sha(p: Path) -> str:
    return hashlib.sha256(p.read_bytes()).hexdigest()


# ----------------------------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--kb-dir", type=Path, default=KB_DIR)
    ap.add_argument("--gemini", action="store_true", help="also build the gemini-embedding-001 index (needs a key)")
    ap.add_argument("--skip-embed", action="store_true", help="chunks + review file only")
    args = ap.parse_args()
    t0 = time.time()
    src = [s for s in load_sources()["sources"] if s["role"] == "corpus"]
    rd, terms = raw_dir(), load_terms()
    model = e5_model()
    tok = lambda t: model.tokenizer(t, add_special_tokens=False)["input_ids"]   # noqa: E731
    chunks, per_doc = [], {}
    for s in src:
        p = raw_path(s, rd)
        if not p.exists() or sha256(p) != s["sha256"]:
            raise SystemExit(f"{s['id']}: raw file missing or sha256 differs from sources.yaml; run fetch_sources")
        lines, n_pages = pdf_lines(p)
        lines = strip_headers_footers(lines, n_pages)
        cs = chunk_document(s, lines, terms, tok)
        per_doc[s["id"]] = {"pages": n_pages, "chunks": len(cs)}
        chunks += cs
        print(f"[ingest] {s['id']}: {n_pages} pages -> {len(cs)} chunks", flush=True)
    n_over = apply_overrides(chunks)

    kb = args.kb_dir
    kb.mkdir(parents=True, exist_ok=True)
    with open(kb / "chunks.jsonl", "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    review = kb / "label_review.tsv"                         # for manual review of the label tagging
    with open(review, "w", encoding="utf-8") as f:
        f.write("chunk_id\tpage\tsection_type\tcanonical_labels\tsection\tstart_of_text\n")
        for c in chunks:
            f.write("\t".join([c["chunk_id"], str(c["page"]), c["section_type"], ",".join(c["canonical_labels"]),
                               c["section"][:140], c["text"][:140].replace("\n", " ").replace("\t", " ")]) + "\n")
    indexes = {}
    if not args.skip_embed:
        E = embed_e5(model, chunks)
        write_index(E, kb / "e5.faiss")
        indexes["e5"] = {"model": E5_MODEL, "dim": int(E.shape[1]), "file": "e5.faiss",
                         "sha256": file_sha(kb / "e5.faiss"), "prefix": "passage: / query: "}
        if args.gemini:
            from ai_api.settings import get_settings
            st = get_settings()
            if not st.genai_key_present:
                raise SystemExit("--gemini given but GEMINI_API_KEY is not set")
            try:
                G = embed_gemini(chunks, st.gemini_api_key.get_secret_value())
            except Exception as e:
                # Not fatal: the KB works on BM25 + e5 alone. Vectors embedded so far stay in the cache, so a
                # later `--gemini` run only embeds the rest. Only the error type / code is recorded.
                G = None
                reason = f"{type(e).__name__} {getattr(e, 'code', '') or ''}".strip()
                if "PerDay" in str(e):
                    reason += " (daily free-tier quota for embed requests)"
                cached = sum(1 for _ in GEMINI_CACHE.glob("*.npy"))
                indexes["gemini"] = {"model": GEMINI_EMBED_MODEL, "built": False, "reason": reason,
                                     "cached_vectors": cached}
                print(f"[ingest] gemini index NOT built: {reason}; {cached} vectors cached for a later run",
                      flush=True)
            if G is not None:
                write_index(G, kb / "gemini.faiss")
                indexes["gemini"] = {"model": GEMINI_EMBED_MODEL, "dim": GEMINI_DIM, "file": "gemini.faiss",
                                     "sha256": file_sha(kb / "gemini.faiss"), "built": True,
                                     "task_types": "RETRIEVAL_DOCUMENT / RETRIEVAL_QUERY"}
            elif (kb / "gemini.faiss").exists():
                (kb / "gemini.faiss").unlink()
        elif (kb / "gemini.faiss").exists():
            (kb / "gemini.faiss").unlink()                    # never keep an index built from older chunks
    labels = Counter(l for c in chunks for l in c["canonical_labels"])
    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], capture_output=True, text=True,
                                cwd=HERE).stdout.strip()
    except Exception:
        commit = None
    ntok = [c["n_tokens"] for c in chunks]
    chunks_sha = file_sha(kb / "chunks.jsonl")
    manifest = {"kb_version": f"kb-{time.strftime('%Y%m%d')}-{chunks_sha[:8]}", "created": time.strftime("%Y-%m-%d %H:%M:%S"),
                "git_commit": commit, "sources": [{"id": s["id"], "sha256": s["sha256"], "url": s["url"]} for s in src],
                "documents": per_doc, "n_chunks": len(chunks), "chunks_sha256": chunks_sha,
                "tokens": {"min": int(min(ntok)), "median": float(np.median(ntok)), "max": int(max(ntok)),
                           "tokenizer": E5_MODEL},
                "chunking": {"min_tokens": MIN_TOKENS, "max_tokens": MAX_TOKENS, "overlap": OVERLAP},
                "label_counts": dict(sorted(labels.items())), "label_overrides_applied": n_over,
                "section_types": dict(Counter(c["section_type"] for c in chunks)), "indexes": indexes,
                "bm25": "rank_bm25.BM25Okapi, rebuilt at load from chunks.jsonl", "seconds": round(time.time() - t0, 1)}
    (kb / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    print(json.dumps({k: manifest[k] for k in ("kb_version", "n_chunks", "tokens", "label_overrides_applied",
                                               "section_types")}, indent=1))


if __name__ == "__main__":
    main()
