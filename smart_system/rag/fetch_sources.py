"""
Download the knowledge-base sources listed in smart_system/rag/sources.yaml (rebuild Phase 6).

  python -m smart_system.rag.fetch_sources [--force]
  python -m smart_system.rag.fetch_sources --verify     (fresh clone: download, check sha256, never edit sources.yaml)

Files go to $KV_DATA_ROOT/knowledge_base/raw/<id>.<ext> (outside the repo; never committed). For each entry the
script writes sha256, bytes, content_type and date_accessed back into sources.yaml. An existing file whose
sha256 matches the recorded one is not downloaded again. Title and publisher are filled in by ingest.py from the
document itself (first page), then reviewed by hand.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import sys
import time
from pathlib import Path

import yaml

HERE = Path(__file__).resolve().parent
SOURCES = HERE / "sources.yaml"
UA = "Mozilla/5.0 (research prototype; knowledge-base fetch)"


def raw_dir() -> Path:
    root = os.environ.get("KV_DATA_ROOT")
    if not root:
        from dotenv import dotenv_values
        root = dotenv_values(HERE.parents[1] / ".env").get("KV_DATA_ROOT")
    if not root:
        sys.exit("KV_DATA_ROOT is not set")
    d = Path(root) / "knowledge_base" / "raw"
    d.mkdir(parents=True, exist_ok=True)
    return d


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def load_sources() -> dict:
    return yaml.safe_load(SOURCES.read_text(encoding="utf-8"))


def raw_path(entry: dict, d: Path | None = None) -> Path:
    d = d or raw_dir()
    # `format: pdf` in sources.yaml for URLs that serve a PDF without ending in .pdf (e.g. UF/IFAS EDIS .../pdf)
    ext = ".pdf" if entry.get("format") == "pdf" or entry["url"].lower().split("?")[0].endswith(".pdf") else ".html"
    return d / f"{entry['id']}{ext}"


def main():
    import requests
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--verify", action="store_true",
                    help="download missing files and require the sha256 recorded in sources.yaml; sources.yaml is "
                         "not modified (used by execution/fetch_assets.py on a fresh clone)")
    args = ap.parse_args()
    data = load_sources()
    d = raw_dir()
    header = SOURCES.read_text(encoding="utf-8").split("sources:")[0]
    for e in data["sources"]:
        p = raw_path(e, d)
        if p.exists() and not args.force and e.get("sha256") == sha256(p):
            print(f"[fetch] {e['id']}: cached ({p.stat().st_size} bytes)")
            continue
        r = requests.get(e["url"], headers={"User-Agent": UA}, timeout=120)
        r.raise_for_status()
        ctype = r.headers.get("content-type", "").split(";")[0]
        if p.suffix == ".pdf" and not r.content.startswith(b"%PDF"):
            raise SystemExit(f"{e['id']}: expected a PDF, got {ctype}")
        if args.verify:
            got = hashlib.sha256(r.content).hexdigest()
            if got != e.get("sha256"):
                raise SystemExit(f"{e['id']}: the file at {e['url']} changed since it was recorded "
                                 f"(sha256 {got[:12]}..., expected {str(e.get('sha256'))[:12]}...). The served "
                                 f"knowledge base cannot be reproduced exactly; see docs/KNOWLEDGE_BASE.md.")
            p.write_bytes(r.content)
            print(f"[fetch] {e['id']}: {len(r.content)} bytes, sha256 ok")
            time.sleep(1.0)
            continue
        p.write_bytes(r.content)
        e.update(sha256=sha256(p), bytes=p.stat().st_size, content_type=ctype,
                 date_accessed=time.strftime("%Y-%m-%d"))
        print(f"[fetch] {e['id']}: {e['bytes']} bytes {ctype}")
        time.sleep(1.0)                                    # be polite to government servers
    if args.verify:
        return
    SOURCES.write_text(header + yaml.safe_dump({"sources": data["sources"]}, sort_keys=False, allow_unicode=True,
                                               width=120), encoding="utf-8")


if __name__ == "__main__":
    main()
