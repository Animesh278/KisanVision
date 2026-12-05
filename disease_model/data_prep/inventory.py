"""
Phase 1 / step 1: inventory every image of every source in configs/sources.yaml.

For each file: source, path_rel (relative to the source base), original_label, bytes, sha256,
decodable (+ error), width, height, mode, format, exif_orientation, and perceptual hashes
(pHash and dHash, 64-bit hex) of the image and of 5 flipped/rotated variants
(hflip, vflip, rot90, rot180, rot270), so dedupe.py can match augmented copies.

Outputs
  $KV_DATA_ROOT/derived/manifest_raw.parquet      (one row per file; not in git)
  disease_model/data_reports/inventory_report.md  (counts, corrupt files, exact duplicates,
                                                   size stats, which repo scripts reference each source)
Usage
  venv/Scripts/python.exe disease_model/data_prep/inventory.py [--workers 10] [--sources a,b]
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import (  # noqa: E402
    CONFIG_DIR, DATA_REPORTS_DIR, IMAGE_EXTS, REPO_ROOT, base_dir, derived_dir, git_commit,
    load_yaml, sha256_file)

VARIANTS = ("orig", "hflip", "vflip", "rot90", "rot180", "rot270")


def _variants(img):
    from PIL import Image
    T = Image.Transpose
    return {
        "orig": img,
        "hflip": img.transpose(T.FLIP_LEFT_RIGHT),
        "vflip": img.transpose(T.FLIP_TOP_BOTTOM),
        "rot90": img.transpose(T.ROTATE_90),
        "rot180": img.transpose(T.ROTATE_180),
        "rot270": img.transpose(T.ROTATE_270),
    }


def process_file(args: tuple[str, str, str, str, str]) -> dict:
    """Worker: hash + decode one file. Never raises; failures are recorded in the row."""
    abs_path, source, base, path_rel, label = args
    import imagehash
    from PIL import Image, ImageOps

    row = {"source": source, "base": base, "path_rel": path_rel, "original_label": label,
           "bytes": None, "sha256": None, "decodable": False, "error": None,
           "width": None, "height": None, "mode": None, "format": None, "exif_orientation": None}
    for v in VARIANTS:
        row[f"phash_{v}"] = None
        row[f"dhash_{v}"] = None
    try:
        p = Path(abs_path)
        row["bytes"] = p.stat().st_size
        row["sha256"] = sha256_file(p)
        with Image.open(p) as im:
            row["format"] = im.format
            row["mode"] = im.mode
            row["width"], row["height"] = im.size
            try:
                row["exif_orientation"] = im.getexif().get(274)
            except Exception:
                row["exif_orientation"] = None
            im.load()  # full decode: catches truncated files
            im = ImageOps.exif_transpose(im)
            # Hash on a fixed-size grayscale copy so variants are cheap and consistent.
            small = im.convert("L").resize((128, 128), Image.Resampling.BILINEAR)
        for name, v in _variants(small).items():
            row[f"phash_{name}"] = str(imagehash.phash(v))
            row[f"dhash_{name}"] = str(imagehash.dhash(v))
        row["decodable"] = True
    except Exception as e:  # corrupt / unreadable
        row["error"] = f"{type(e).__name__}: {e}"[:300]
    return row


def list_files(name: str, cfg: dict) -> list[tuple[str, str, str, str, str]]:
    base = cfg.get("base", "data_root")
    bdir = base_dir(base)
    root = bdir / cfg["root"]
    if not root.is_dir():
        print(f"[inventory] WARNING source '{name}': {root} not found, skipped")
        return []
    out = []
    if cfg["layout"] == "class_folders":
        for label_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            for f in sorted(label_dir.iterdir()):
                if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                    out.append((str(f), name, base, f.relative_to(bdir).as_posix(), label_dir.name))
    elif cfg["layout"] == "flat":
        for f in sorted(root.iterdir()):
            if f.is_file() and f.suffix.lower() in IMAGE_EXTS:
                out.append((str(f), name, base, f.relative_to(bdir).as_posix(), ""))
    else:
        raise ValueError(f"unknown layout {cfg['layout']}")
    return out


def grep_references(keywords: list[str]) -> list[str]:
    """Repo .py files (excluding venvs, node_modules, the new pipeline itself) mentioning a keyword."""
    skip = {"venv", "node_modules", ".git", ".tmp", "__pycache__", "frontend"}
    # letter-bounded so 'PlantDoc' does not match 'PlantDoctor' (underscores/digits still allowed)
    pat = re.compile("|".join(rf"(?<![A-Za-z]){re.escape(k)}(?![a-z])" for k in keywords))
    hits = []
    for p in REPO_ROOT.rglob("*.py"):
        rel = p.relative_to(REPO_ROOT)
        if set(rel.parts) & skip or any(part.startswith("_backup_") for part in rel.parts):
            continue
        if rel.parts[:2] == ("disease_model", "data_prep") and p.name not in {
                "merge_datasets.py", "merge_plantdoc.py", "merge_cassava.py"}:
            continue  # the new pipeline references every source by design
        try:
            if pat.search(p.read_text(encoding="utf-8", errors="ignore")):
                hits.append(rel.as_posix())
        except OSError:
            pass
    return sorted(hits)


def write_report(df, sources: dict, elapsed: float, out_path: Path, manifest_path: Path) -> None:
    import pandas as pd
    L = []
    L.append("# Inventory report (generated by `disease_model/data_prep/inventory.py`)\n")
    L.append(f"- Generated: {time.strftime('%Y-%m-%d %H:%M:%S')}  |  git commit: `{git_commit()}`"
             f"  |  wall time: {elapsed:.0f} s")
    L.append(f"- Manifest: `{manifest_path.name}` in `$KV_DATA_ROOT/derived/` ({len(df):,} rows)\n")

    L.append("## Per source\n")
    L.append("| source | role | files | labels | undecodable | exact-dup rows within source | median W×H | min side | referenced by (legacy scripts) |")
    L.append("|---|---|---|---|---|---|---|---|---|")
    for s, cfg in sources.items():
        d = df[df.source == s]
        if d.empty:
            L.append(f"| {s} | {cfg['role']} | 0 (not found) | | | | | | |")
            continue
        ok = d[d.decodable]
        dup_within = int(d.sha256.duplicated(keep="first").sum())
        med = f"{int(ok.width.median())}×{int(ok.height.median())}" if len(ok) else "-"
        mins = int(ok[["width", "height"]].min(axis=1).min()) if len(ok) else "-"
        refs = ", ".join(f"`{r}`" for r in grep_references(cfg.get("keywords", []))) or "none"
        L.append(f"| {s} | {cfg['role']} | {len(d):,} | {d.original_label.nunique() if cfg['layout']=='class_folders' else '-'} "
                 f"| {int((~d.decodable).sum())} | {dup_within} | {med} | {mins} | {refs} |")

    L.append("\n## Exact duplicates across sources (identical sha256)\n")
    first = df.dropna(subset=["sha256"]).groupby("sha256").source.agg(lambda x: tuple(sorted(set(x))))
    multi = first[first.map(len) > 1]
    if multi.empty:
        L.append("None.")
    else:
        L.append("| sources sharing identical files | distinct files |")
        L.append("|---|---|")
        for combo, n in multi.value_counts().items():
            L.append(f"| {' + '.join(combo)} | {n:,} |")

    bad = df[~df.decodable]
    L.append(f"\n## Undecodable files ({len(bad)})\n")
    if len(bad):
        L.append("| source | path_rel | error |")
        L.append("|---|---|---|")
        for _, r in bad.head(50).iterrows():
            L.append(f"| {r.source} | `{r.path_rel}` | {r.error} |")
        if len(bad) > 50:
            L.append(f"\n({len(bad) - 50} more in the manifest)")
    else:
        L.append("None.")

    L.append("\n## Counts per source and original label\n")
    for s, cfg in sources.items():
        d = df[df.source == s]
        if d.empty or cfg["layout"] != "class_folders":
            continue
        L.append(f"\n### {s}\n")
        L.append("| original_label | files | undecodable | unique sha256 |")
        L.append("|---|---|---|---|")
        g = d.groupby("original_label").agg(files=("path_rel", "size"),
                                           bad=("decodable", lambda x: int((~x).sum())),
                                           uniq=("sha256", "nunique"))
        for lab, r in g.iterrows():
            L.append(f"| {lab} | {r.files:,} | {r.bad} | {r.uniq:,} |")

    L.append("\n## File size (bytes)\n")
    L.append("| source | min | median | max |")
    L.append("|---|---|---|---|")
    for s, d in df.groupby("source"):
        L.append(f"| {s} | {int(d.bytes.min()):,} | {int(d.bytes.median()):,} | {int(d.bytes.max()):,} |")
    out_path.write_text("\n".join(L) + "\n", encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workers", type=int, default=max(1, (os.cpu_count() or 2) - 2))
    ap.add_argument("--sources", default="", help="comma-separated subset of source names")
    ap.add_argument("--report-only", action="store_true", help="rebuild the report from the existing manifest")
    args = ap.parse_args()
    if args.report_only:
        import pandas as pd
        cfg = load_yaml(CONFIG_DIR / "sources.yaml")["sources"]
        out = derived_dir() / "manifest_raw.parquet"
        df = pd.read_parquet(out)
        write_report(df, cfg, float("nan"), DATA_REPORTS_DIR / "inventory_report.md", out)
        print("[inventory] report rebuilt from existing manifest")
        return

    import pandas as pd
    cfg = load_yaml(CONFIG_DIR / "sources.yaml")["sources"]
    if args.sources:
        keep = set(args.sources.split(","))
        cfg = {k: v for k, v in cfg.items() if k in keep}

    t0 = time.time()
    jobs = []
    for name, c in cfg.items():
        files = list_files(name, c)
        print(f"[inventory] {name}: {len(files):,} files")
        jobs.extend(files)

    rows = []
    with ProcessPoolExecutor(max_workers=args.workers) as ex:
        for i, row in enumerate(ex.map(process_file, jobs, chunksize=64), 1):
            rows.append(row)
            if i % 5000 == 0:
                print(f"[inventory] {i:,}/{len(jobs):,} ({time.time() - t0:.0f} s)", flush=True)

    df = pd.DataFrame(rows)
    out = derived_dir() / "manifest_raw.parquet"
    df.to_parquet(out, index=False)
    DATA_REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    rep = DATA_REPORTS_DIR / "inventory_report.md"
    write_report(df, cfg, time.time() - t0, rep, out)
    print(f"[inventory] wrote {out} ({len(df):,} rows) and {rep}")
    print(f"[inventory] undecodable: {int((~df.decodable).sum())}")


if __name__ == "__main__":
    main()
