"""
Parse the CIB&RC "Major uses of pesticides" PDFs into smart_system/rag/cibrc_uses.csv (rebuild Phase 6).

  python -m smart_system.rag.cibrc

Each table in those PDFs is a sequence of product rows (formulation as registered, e.g. "Azoxystrobin 23% SC",
other cells empty) followed by use rows (crop, disease/pest, dose of a.i., dose of formulation, dilution,
waiting period). An empty crop cell continues the previous crop. Output columns:
  source_id, page, product, active_ingredients (';'-separated, lower case), crop (as printed), crop_id (our crop id
  when the printed crop is exactly one of ours, else empty), target (disease or pest as printed), dose_ai,
  dose_formulation, dilution_l, waiting_period_days
Used by Phase 7 safety checks (registered active ingredients per crop). Parsing is heuristic; rows whose product
could not be determined are dropped and counted in the summary.
"""
from __future__ import annotations

import csv
import re
from collections import Counter
from pathlib import Path

from smart_system.rag.fetch_sources import load_sources, raw_dir, raw_path, sha256

HERE = Path(__file__).resolve().parent
OUT = HERE / "cibrc_uses.csv"
CROP_IDS = {"tomato": "tomato", "potato": "potato", "apple": "apple", "grape": "grape", "grapes": "grape",
            "maize": "maize", "corn": "maize", "capsicum": "pepper_bell", "bell pepper": "pepper_bell",
            "citrus": "orange", "orange": "orange", "sweet orange": "orange", "cherry": "cherry", "peach": "peach",
            "strawberry": "strawberry", "raspberry": "raspberry", "soybean": "soybean", "soyabean": "soybean",
            "squash": "squash", "blueberry": "blueberry"}
FORM_CODES = r"(?:sc|ec|wp|wg|wdg|sl|sp|ws|ds|dp|gr|cs|od|se|ew|me|fs|zc|dc|df|ul|ol|as|wsc|wt|tb|tab|ss)"


def active_ingredients(product: str) -> list[str]:
    """'Azoxystrobin 18.2% w/w + Cyproconazole 7.3% w/w SC' -> ['azoxystrobin', 'cyproconazole']."""
    out = []
    for part in re.split(r"\+", product):
        p = part.lower()
        p = re.sub(r"\(.*?\)", " ", p)
        p = re.split(r"\d", p, maxsplit=1)[0]                      # name ends where the concentration starts
        p = re.sub(rf"\b{FORM_CODES}\b", " ", p)
        p = re.sub(r"[^a-z\- ]", " ", p)
        p = re.sub(r"\s+", " ", p).strip(" -")
        if len(p) >= 3:
            out.append(p)
    return out


def is_product_row(row: list[str]) -> bool:
    first = (row[0] or "").strip()
    rest = [c for c in row[1:] if c and c.strip()]
    return bool(first) and not rest and bool(re.search(r"\d+(\.\d+)?\s*%|\b[A-Z]{2,3}\b|\d+\s*g/l", first))


def clean(c) -> str:
    return re.sub(r"\s+", " ", (c or "")).strip()


def parse(source_id: str, path: Path) -> tuple[list[dict], Counter]:
    import pymupdf
    doc = pymupdf.open(path)
    rows, stats = [], Counter()
    product, crop = None, None
    for pn in range(doc.page_count):
        for t in doc[pn].find_tables().tables:
            for raw in t.extract():
                r = [clean(c) for c in raw]
                if not any(r):
                    continue
                if re.match(r"(crop|common name|a\.\s*i\.|s\.?\s*no)", r[0].lower()) or "dosage" in " ".join(r).lower():
                    stats["header"] += 1
                    continue
                if is_product_row(r):
                    product, crop = r[0], None
                    stats["products"] += 1
                    continue
                if product is None:
                    stats["dropped_no_product"] += 1
                    continue
                crop = r[0] or crop
                target = r[1] if len(r) > 1 else ""
                if not crop or not target:
                    stats["dropped_incomplete"] += 1
                    continue
                cells = r + [""] * (7 - len(r))
                rows.append({"source_id": source_id, "page": pn + 1, "product": product,
                             "active_ingredients": ";".join(active_ingredients(product)), "crop": crop,
                             "crop_id": CROP_IDS.get(crop.lower().strip(), ""), "target": target,
                             "dose_ai": cells[2], "dose_formulation": cells[3], "dilution_l": cells[4] or cells[5],
                             "waiting_period_days": cells[-1]})
                stats["uses"] += 1
    return rows, stats


def main():
    srcs = [s for s in load_sources()["sources"] if s["role"] == "cibrc_registry"]
    rd, all_rows = raw_dir(), []
    for s in srcs:
        p = raw_path(s, rd)
        if not p.exists() or sha256(p) != s["sha256"]:
            raise SystemExit(f"{s['id']}: raw file missing or sha256 mismatch; run fetch_sources")
        rows, st = parse(s["id"], p)
        all_rows += rows
        print(f"[cibrc] {s['id']}: {dict(st)}")
    with open(OUT, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(all_rows[0]))
        w.writeheader()
        w.writerows(all_rows)
    ours = Counter(r["crop_id"] for r in all_rows if r["crop_id"])
    ais = {a for r in all_rows for a in r["active_ingredients"].split(";") if a}
    print(f"[cibrc] {len(all_rows)} use rows, {len(ais)} distinct active ingredients; rows for our crops: {dict(ours)}")


if __name__ == "__main__":
    main()
