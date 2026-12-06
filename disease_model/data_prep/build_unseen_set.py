"""
Build the LOCKED `unseen_test` evaluation set (rebuild Phase 10): real photos of plant problems OUTSIDE the
38-class taxonomy, plus two known classes photographed in a new domain, from openly licensed sources.

  python disease_model/data_prep/build_unseen_set.py [--per-class 300] [--seed 42]

Writes images to $KV_DATA_ROOT/unseen/<source>/<class>/..., the manifest disease_model/splits/unseen_test.csv and
disease_model/data_reports/unseen_report.md (sources, licences, archive sha256, counts). The set is used ONLY by
disease_model/scripts/eval_rejection.py (locked in data_prep/common.py): never for training or threshold choice.

Groups (column `group`):
  unseen_disease_supported_crop   disease/pest not in the taxonomy on a crop the model covers  -> should NOT be
                                  answered (HEALTHY / DISEASE_DETECTED is a wrong answer)
  unsupported_crop                disease of a crop the model does not cover (no crop stated) -> should not be answered
  known_class_new_domain          a taxonomy class photographed elsewhere (canonical_label set) -> accuracy on answered
Sources (all CC BY 4.0, recorded per row):
  - Mendeley Data 9m2dcb5mmr v3 "Indigenous Dataset for Apple Leaf Disease Detection and Classification"
    (apple orchards of Jammu and Kashmir; Test_Set folders): Alternaria, Apple_Mosaic (unseen), Healthy (known)
  - Mendeley Data kt64b2kh89 v2 "Tomato Leaf Image Dataset (TLID/PTLID)" (greenhouse tomato, 256 px):
    PowderyMildew, Miner, WhiteFly (unseen), BacterialSpot (known: tomato__bacterial_spot)
  - UCI ML Repository 486 "Rice Leaf Diseases" (doi 10.24432/C5R013): 3 classes x 40 (unsupported crop)
Downloaded files are untrusted: archives are extracted member by member with path checks, every image is decoded
with Pillow before it is listed, and nothing from them is executed.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import random
import sys
import time
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import REPO_ROOT, SPLITS_DIR, data_root, sha256_file  # noqa: E402

UA = {"User-Agent": "Mozilla/5.0 (research prototype; dataset fetch)"}
API = "https://data.mendeley.com/public-api/datasets"
LIC = "CC BY 4.0"
APPLE = {"id": "9m2dcb5mmr", "version": 3, "title": "Indigenous Dataset for Apple Leaf Disease Detection and Classification",
         "citation": "Mendeley Data 9m2dcb5mmr v3 (published 2024-01-12), apple orchards of Jammu and Kashmir, India",
         "folders": {"Alternaria": ("80c648ae-e716-48a3-ac4d-a395c23941c7", "unseen_disease_supported_crop", "apple", None),
                     "Apple_Mosaic": ("277c3a27-c322-4823-a0e0-875fe09eb713", "unseen_disease_supported_crop", "apple", None),
                     "Healthy": ("5a1987f7-242f-484a-9391-4272d168c6ad", "known_class_new_domain", "apple", "apple__healthy")}}
TOMATO = {"id": "kt64b2kh89", "version": 2, "title": "Tomato Leaf Image Dataset (TLID/PTLID)",
          "citation": "Mendeley Data kt64b2kh89 v2 (published 2025-05-14), greenhouse tomato, TLID part",
          "folder": "6dc424ca-4ebe-4ffa-8e9d-52158ad918ac",
          "zips": {"3-PowderyMildew.zip": ("PowderyMildew", "unseen_disease_supported_crop", "tomato", None),
                   "1-Miner.zip": ("Miner", "unseen_disease_supported_crop", "tomato", None),
                   "6-WhiteFly.zip": ("WhiteFly", "unseen_disease_supported_crop", "tomato", None),
                   "2-BacterialSpot.zip": ("BacterialSpot", "known_class_new_domain", "tomato", "tomato__bacterial_spot")}}
RICE = {"url": "https://archive.ics.uci.edu/static/public/486/rice+leaf+diseases.zip", "title": "Rice Leaf Diseases",
        "citation": "Shah, Prajapati & Dabhi (2017), Rice Leaf Diseases, UCI ML Repository, doi 10.24432/C5R013"}
IMG_EXT = (".jpg", ".jpeg", ".png")


def get(url: str, timeout: int = 120) -> bytes:
    import requests
    for attempt in range(3):
        try:
            r = requests.get(url, headers=UA, timeout=timeout)
            r.raise_for_status()
            return r.content
        except Exception:                                   # noqa: BLE001  (retry network errors, then raise)
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


def decodable(b: bytes) -> bool:
    from PIL import Image
    try:
        with Image.open(io.BytesIO(b)) as im:
            im.verify()
        return True
    except Exception:                                       # noqa: BLE001
        return False


def safe_name(name: str) -> str:
    base = Path(name).name                                  # drop any directory part (no path traversal)
    return "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in base)


def apple(out: Path, per_class: int, rng: random.Random, rows: list, report: list):
    for cls, (fid, group, crop, label) in APPLE["folders"].items():
        files = json.loads(get(f"{API}/{APPLE['id']}/files?folder_id={fid}&version={APPLE['version']}"))
        files = sorted(files, key=lambda f: f["filename"])
        pick = rng.sample(files, min(per_class, len(files)))
        d = out / "apple_jk" / cls
        d.mkdir(parents=True, exist_ok=True)
        n = 0
        for f in pick:
            p = d / safe_name(f["filename"])
            if not p.exists():
                b = get(f["content_details"]["download_url"])
                if not decodable(b):
                    continue
                p.write_bytes(b)
                time.sleep(0.2)                             # polite to the public API
            rows.append(row(p, "mendeley_apple_jk", cls, group, crop, label, f"{API}/{APPLE['id']} v{APPLE['version']}"))
            n += 1
        report.append(f"| Apple (J&K), {cls} | {group} | {len(files)} in Test_Set | {n} | {APPLE['citation']} | {LIC} |")


def tomato(out: Path, per_class: int, rng: random.Random, rows: list, report: list, archives: dict):
    files = {f["filename"]: f for f in json.loads(get(f"{API}/{TOMATO['id']}/files?folder_id={TOMATO['folder']}&version={TOMATO['version']}"))}
    for zname, (cls, group, crop, label) in TOMATO["zips"].items():
        cache = out / "_archives" / zname
        cache.parent.mkdir(parents=True, exist_ok=True)
        if not cache.exists():
            cache.write_bytes(get(files[zname]["content_details"]["download_url"], timeout=600))
        archives[f"tlid/{zname}"] = sha256_file(cache)
        with zipfile.ZipFile(cache) as z:
            members = sorted(m for m in z.namelist() if m.lower().endswith(IMG_EXT) and not m.endswith("/"))
            pick = rng.sample(members, min(per_class, len(members)))
            d = out / "tomato_tlid" / cls
            d.mkdir(parents=True, exist_ok=True)
            n = 0
            for m in pick:
                p = d / safe_name(m)
                if not p.exists():
                    b = z.read(m)
                    if not decodable(b):
                        continue
                    p.write_bytes(b)
                rows.append(row(p, "mendeley_tomato_tlid", cls, group, crop, label, f"{API}/{TOMATO['id']} v{TOMATO['version']} {zname}"))
                n += 1
        report.append(f"| Tomato greenhouse (TLID), {cls} | {group} | {len(members)} in {zname} | {n} | {TOMATO['citation']} | {LIC} |")


def rice(out: Path, rows: list, report: list, archives: dict):
    cache = out / "_archives" / "uci_rice_leaf_diseases.zip"
    cache.parent.mkdir(parents=True, exist_ok=True)
    if not cache.exists():
        cache.write_bytes(get(RICE["url"]))
    archives["uci/rice_leaf_diseases.zip"] = sha256_file(cache)

    def walk(z: zipfile.ZipFile, prefix: str):                # the UCI zip may contain an inner zip
        for m in sorted(z.namelist()):
            if m.lower().endswith(".zip"):
                with zipfile.ZipFile(io.BytesIO(z.read(m))) as inner:
                    yield from walk(inner, prefix + Path(m).stem + "/")
            elif m.lower().endswith(IMG_EXT):
                yield prefix + m, z.read(m)
    counts = {}
    with zipfile.ZipFile(cache) as z:
        for name, b in walk(z, ""):
            parts = [x for x in Path(name).parts[:-1] if x]
            cls = safe_name(parts[-1]) if parts else "unknown"
            if not decodable(b):
                continue
            d = out / "rice_uci" / cls
            d.mkdir(parents=True, exist_ok=True)
            p = d / safe_name(name)
            if not p.exists():
                p.write_bytes(b)
            rows.append(row(p, "uci_rice", cls, "unsupported_crop", "rice", None, RICE["url"]))
            counts[cls] = counts.get(cls, 0) + 1
    for cls, n in sorted(counts.items()):
        report.append(f"| Rice (UCI), {cls} | unsupported_crop | {n} | {n} | {RICE['citation']} | {LIC} |")


def row(p: Path, source: str, cls: str, group: str, crop: str, label: str | None, origin: str) -> dict:
    return {"path_rel": p.relative_to(data_root()).as_posix(), "base": "data_root", "source": source,
            "original_label": cls, "group": group, "crop": crop, "canonical_label": label or "",
            "licence": LIC, "origin": origin, "sha256": sha256_file(p)}


def main() -> int:
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-class", type=int, default=300)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    out = data_root() / "unseen"
    rows, report, archives = [], [], {}
    apple(out, args.per_class, random.Random(args.seed), rows, report)
    tomato(out, args.per_class, random.Random(args.seed + 1), rows, report, archives)
    rice(out, rows, report, archives)
    df = pd.DataFrame(rows).drop_duplicates("sha256")       # byte-identical copies counted once
    df.to_csv(SPLITS_DIR / "unseen_test.csv", index=False, lineterminator="\n")
    L = ["# Unseen / new-domain evaluation set (generated by `disease_model/data_prep/build_unseen_set.py`)", "",
         f"Created {time.strftime('%Y-%m-%d %H:%M:%S')}; seed {args.seed}; at most {args.per_class} per class "
         f"(random sample of the source folder). LOCKED: read only by `eval_rejection.py`.", "",
         "| source, class | group | available | used | citation | licence |", "|---|---|---|---|---|---|", *report, "",
         f"Rows after removing byte-identical duplicates: {len(df)} "
         f"({', '.join(f'{g} {n}' for g, n in df.group.value_counts().items())}).", "",
         "Archive sha256: " + "; ".join(f"`{k}` {v}" for k, v in archives.items()), "",
         "Images are stored under `$KV_DATA_ROOT/unseen/` and are not committed. Never used for training, "
         "validation or threshold selection."]
    (REPO_ROOT / "disease_model" / "data_reports" / "unseen_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
