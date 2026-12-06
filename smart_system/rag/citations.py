"""
Citation checking and rendering (rebuild Phase 7, master prompt rule 8).

- Every claim / action / monitoring / prevention item the model returns must cite chunk ids, and every cited id must
  be one of the passages retrieved for this request. An item with no ids, or with any id that was not retrieved,
  is dropped whole: a made-up id means the model is not quoting the evidence.
- Citations are rendered by the server from the retrieved chunks' metadata (publisher, title, page, section, URL),
  never from model text.
- citation_validity = items whose citations all check out / items returned (None when the model returned none).
"""
from __future__ import annotations


def render_citations(chunks: list[dict]) -> list[dict]:
    """Numbered citation list in retrieval order (n starts at 1)."""
    return [{"n": i + 1, "chunk_id": c["chunk_id"], "publisher": c.get("publisher"), "title": c.get("title"),
             "page": c.get("page"), "section": c.get("section"), "url": c.get("url")}
            for i, c in enumerate(chunks)]


def check_ids(chunk_ids: list[str], allowed: set[str]) -> str | None:
    """None if the item's citations are valid, else the reason it is dropped."""
    if not chunk_ids:
        return "no_citation"
    if any(cid not in allowed for cid in chunk_ids):
        return "cites_unretrieved_chunk"
    return None


def citation_validity(n_valid: int, n_total: int) -> float | None:
    return round(n_valid / n_total, 4) if n_total else None
