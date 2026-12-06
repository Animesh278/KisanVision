"""
Phase 1 / step 5: non-plant (OOD) sets and a synthetic image-quality set.

1. COCO 2017 val (non-plant photos, per-image Flickr licence recorded)
   * images whose annotations contain a plant-like category (potted plant, broccoli, vase) are
     EXCLUDED as ambiguous; images without annotations are excluded too.
   * category = supercategory of the largest annotated object (person, animal, vehicle, food, ...).
     Note: background vegetation (trees, grass) is not annotated in COCO instances and remains.
   * deterministic split by sha1(image file name): gate_train 50 % | gate_val 20 % | ood_test 30 % (LOCKED).
     gate_train/gate_val are disjoint from ood_test by construction.
2. Synthetic green hard negatives (solid colours, gradients, noise, blurred blobs; generated here, no licence
   issue). Same hash split. These are weak stand-ins for real hard negatives (artificial plants, green fabric),
   which are still missing (see CHANGELOG "Blocked").
3. Synthetic quality set from the `val` split (NOT a locked split): for N sampled val images write
   blur (Gaussian r=4 and r=8), dark (x0.15), overexposed (x3.0), tiny (longest side 96 px).

Outputs
  disease_model/splits/ood_{gate_train,gate_val,ood_test}.csv, disease_model/splits/quality_val.csv
  $KV_DATA_ROOT/derived/synthetic_green/*.png, $KV_DATA_ROOT/derived/quality_val/*.jpg
  disease_model/data_reports/ood_report.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import (  # noqa: E402
    DATA_REPORTS_DIR, SPLITS_DIR, base_dir, data_root, derived_dir, git_commit)

PLANT_LIKE = {"potted plant", "broccoli", "vase"}
PLANT_POSITIVE = {"potted plant", "broccoli"}   # "other plants" positives for the plant gate (Phase 4)
COLS = ["path_rel", "base", "source", "category", "licence", "licence_url", "origin_url", "split"]


def hash_split(key: str) -> str:
    h = int(hashlib.sha1(key.encode()).hexdigest()[:8], 16) % 100
    return "gate_train" if h < 50 else ("gate_val" if h < 70 else "ood_test")


def coco_rows():
    ann = json.loads((data_root() / "coco/annotations/instances_val2017.json").read_text(encoding="utf-8"))
    cats = {c["id"]: c for c in ann["categories"]}
    lic = {l["id"]: l for l in ann["licenses"]}
    by_img: dict[int, list] = {}
    for a in ann["annotations"]:
        by_img.setdefault(a["image_id"], []).append(a)
    rows, plant_rows, excluded = [], [], {"plant_like": 0, "no_annotations": 0}
    for im in ann["images"]:
        anns = by_img.get(im["id"], [])
        if not anns:
            excluded["no_annotations"] += 1
            continue
        names = {cats[a["category_id"]]["name"] for a in anns}
        L = lic.get(im["license"], {})
        if names & PLANT_LIKE:
            excluded["plant_like"] += 1
            if names & PLANT_POSITIVE:   # vase-only images are ambiguous (often empty) -> used nowhere
                plant_rows.append({"path_rel": f"coco/val2017/{im['file_name']}", "base": "data_root",
                                   "source": "coco_val2017_plantlike",
                                   "category": "potted_plant" if "potted plant" in names else "broccoli",
                                   "licence": L.get("name", ""), "licence_url": L.get("url", ""),
                                   "origin_url": im.get("flickr_url") or im.get("coco_url", ""),
                                   "split": hash_split(im["file_name"]).replace("gate_", "gate_pos_")
                                   .replace("ood_test", "gate_pos_test")})
            continue
        top = max(anns, key=lambda a: a["area"])
        rows.append({"path_rel": f"coco/val2017/{im['file_name']}", "base": "data_root",
                     "source": "coco_val2017", "category": cats[top["category_id"]]["supercategory"],
                     "licence": L.get("name", ""), "licence_url": L.get("url", ""),
                     "origin_url": im.get("flickr_url") or im.get("coco_url", ""),
                     "split": hash_split(im["file_name"])})
    return rows, plant_rows, excluded


def synthetic_green(n: int, seed: int = 7):
    from PIL import Image, ImageFilter
    out = derived_dir() / "synthetic_green"
    out.mkdir(exist_ok=True)
    rng = np.random.default_rng(seed)
    rows = []
    for k in range(n):
        kind = ("solid", "gradient", "noise", "blobs")[k % 4]
        g = int(rng.integers(90, 200)); r = int(rng.integers(20, 110)); b = int(rng.integers(20, 110))
        if kind == "solid":
            arr = np.full((256, 256, 3), (r, g, b), np.uint8)
        elif kind == "gradient":
            t = np.linspace(0.4, 1.2, 256)[None, :, None]
            arr = np.clip(np.full((256, 256, 3), (r, g, b)) * t, 0, 255).astype(np.uint8)
        elif kind == "noise":
            arr = np.clip(rng.normal((r, g, b), 35, (256, 256, 3)), 0, 255).astype(np.uint8)
        else:
            arr = np.full((256, 256, 3), (rng.integers(150, 255),) * 3, np.uint8)
            for _ in range(6):
                cy, cx, rad = rng.integers(30, 226, 2).tolist() + [int(rng.integers(15, 60))]
                yy, xx = np.ogrid[:256, :256]
                arr[(yy - cy) ** 2 + (xx - cx) ** 2 <= rad ** 2] = (r, g, b)
        im = Image.fromarray(arr)
        if kind == "blobs":
            im = im.filter(ImageFilter.GaussianBlur(3))
        name = f"green_{kind}_{k:04d}.png"
        im.save(out / name)
        rows.append({"path_rel": f"derived/synthetic_green/{name}", "base": "data_root",
                     "source": "synthetic_green", "category": f"synthetic_green_{kind}",
                     "licence": "generated by build_ood_sets.py", "licence_url": "", "origin_url": "",
                     "split": hash_split(name)})
    return rows


def quality_set(n: int, seed: int = 11):
    import pandas as pd
    from PIL import Image, ImageEnhance, ImageFilter
    val = pd.read_csv(SPLITS_DIR / "val.csv")
    val = val[val.domain == "lab"]
    pick = val.sample(n=min(n, len(val)), random_state=seed)
    out = derived_dir() / "quality_val"
    out.mkdir(exist_ok=True)
    rows = []
    for _, r in pick.iterrows():
        im = Image.open(base_dir(r.base) / r.path_rel).convert("RGB")
        stem = hashlib.sha1(r.path_rel.encode()).hexdigest()[:12]
        variants = {
            "valid": im,
            "blur_r4": im.filter(ImageFilter.GaussianBlur(4)),
            "blur_r8": im.filter(ImageFilter.GaussianBlur(8)),
            "dark_x0.15": ImageEnhance.Brightness(im).enhance(0.15),
            "overexposed_x3": ImageEnhance.Brightness(im).enhance(3.0),
            "tiny_96px": im.copy(),
        }
        variants["tiny_96px"].thumbnail((96, 96))
        for kind, v in variants.items():
            name = f"{stem}_{kind}.jpg"
            v.save(out / name, quality=92)
            rows.append({"path_rel": f"derived/quality_val/{name}", "base": "data_root",
                         "source_path_rel": r.path_rel, "canonical_label": r.canonical_label,
                         "degradation": kind, "expected": "pass" if kind == "valid" else "reject"})
    return rows


def main():
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-green", type=int, default=200)
    ap.add_argument("--n-quality", type=int, default=300)
    ap.add_argument("--plantlike-only", action="store_true", help="only (re)write the gate_pos_* manifests")
    args = ap.parse_args()

    coco, plant, excl = coco_rows()
    pdf = pd.DataFrame(plant)[COLS]
    for s in ("gate_pos_train", "gate_pos_val", "gate_pos_test"):
        pdf[pdf.split == s].drop(columns="split").to_csv(SPLITS_DIR / f"ood_{s}.csv", index=False, lineterminator="\n")
    print(f"[ood] plant-like gate positives: {pdf.split.value_counts().to_dict()}")
    if args.plantlike_only:
        return
    green = synthetic_green(args.n_green)
    df = pd.DataFrame(coco + green)[COLS]
    for s in ("gate_train", "gate_val", "ood_test"):
        df[df.split == s].drop(columns="split").to_csv(SPLITS_DIR / f"ood_{s}.csv", index=False, lineterminator="\n")
    q = pd.DataFrame(quality_set(args.n_quality))
    q.to_csv(SPLITS_DIR / "quality_val.csv", index=False, lineterminator="\n")

    L = ["# OOD and quality sets (generated by `disease_model/data_prep/build_ood_sets.py`)\n",
         f"- git commit `{git_commit()}`",
         f"- COCO val2017: {len(coco):,} kept; excluded plant-like ({', '.join(sorted(PLANT_LIKE))}): "
         f"{excl['plant_like']:,}; excluded without annotations: {excl['no_annotations']:,}",
         f"- Synthetic green hard negatives: {len(green)}",
         "- Split rule: sha1(file name) mod 100: <50 gate_train, <70 gate_val, else ood_test (LOCKED)",
         "- Plant-like COCO images used as plant-gate POSITIVES ('other plants'; images with potted plant or "
         "broccoli; vase-only dropped): " + ", ".join(f"{k} {v}" for k, v in sorted(pdf.split.value_counts().items()))
         + " (gate_pos_test is LOCKED)\n",
         "## Images per split and category\n"]
    piv = df.pivot_table(index="category", columns="split", values="path_rel", aggfunc="count", fill_value=0)
    L.append("| category | " + " | ".join(piv.columns) + " |")
    L.append("|---|" + "---|" * len(piv.columns))
    for c, r in piv.iterrows():
        L.append(f"| {c} | " + " | ".join(f"{int(v):,}" for v in r.values) + " |")
    L.append("\n## COCO licences (all splits)\n")
    for l, n in df[df.source == "coco_val2017"].licence.value_counts().items():
        L.append(f"- {l}: {n:,}")
    L.append(f"\n## Synthetic quality set (from `val`, not locked)\n\n{len(q):,} images = "
             f"{q.source_path_rel.nunique()} val images x {q.degradation.nunique()} variants "
             f"({', '.join(sorted(q.degradation.unique()))}).")
    L.append("\n## Not covered (blocked)\n\n- Real hard negatives (artificial plants, green fabric, painted leaves).\n"
             "- Real unseen-disease images (diseases outside the taxonomy). Until provided, unseen-disease "
             "behaviour is measured only by the held-out-classes open-set experiment (Phase 4).")
    (DATA_REPORTS_DIR / "ood_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"[ood] {df.split.value_counts().to_dict()} | quality rows {len(q)} | excluded {excl}")


if __name__ == "__main__":
    main()
