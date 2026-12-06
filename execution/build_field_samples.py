"""
Build the Crop Doctor demo samples and the e2e test fixtures from licensed images (rebuild Phases 8-9).

  python execution/build_field_samples.py --profile samples  --out samples/field      --url-prefix /samples/field
  python execution/build_field_samples.py --profile fixtures --out tests/fixtures/images

Sources (all under KV_DATA_ROOT, see disease_model/configs/sources.yaml and docs/DATASET_CARD.md):
- PlantDoc official test split (field / web photos, CC-BY-4.0, Singh et al. 2020): leaf images.
- PlantVillage, locked test split (disease_model/splits/test.csv; licence not stated by the repository, so these
  are used only as local test fixtures and never redistributed): fixtures profile only.
- COCO val2017 (Flickr images): person / animal / object images, only those whose per-image licence allows reuse
  with attribution (CC BY 2.0, CC BY-SA 2.0, "no known copyright restrictions", US Government work).
- Generated: a blurred copy of a chosen leaf, a synthetic text "document".

Two ways of choosing a leaf, and the output says which was used:
- `select: decision` (samples profile): the first image (sorted by path) on which the real pipeline gives the wanted
  decision. The demo then shows each UI state; the sample is labelled with the decision recorded at build time.
- `select: label` (fixtures profile): the first image of a ground-truth label, chosen WITHOUT looking at the model's
  output, so the e2e tests that assert decisions on it are not circular.

Every image is resized so its longer side is at most 1024 px, saved as JPEG, read back and run through the same
checks as the API (decode, minimum side, then VisionPipeline.analyze with the stated crop). The decision recorded in
the manifest is the one for the saved file. Writes <out>/manifest.json and <out>/SOURCES.md; with --url-prefix also
the API's samples.json next to <out> (samples/samples.json). Output images are not committed (.gitignore).
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
from datetime import date
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from PIL import Image, ImageDraw, ImageFilter  # noqa: E402

PLANTDOC = {"name": "PlantDoc (official test split)", "licence": "CC-BY-4.0",
            "licence_url": "https://creativecommons.org/licenses/by/4.0/",
            "repo": "https://github.com/pratikkayal/PlantDoc-Dataset",
            "citation": "Singh et al. 2020, PlantDoc: A Dataset for Visual Plant Disease Detection, arXiv:1911.10317"}
COCO_OK_LICENCES = {4, 5, 7, 8}             # BY, BY-SA, no known copyright restrictions, US Government work
COCO_CATS = {"person": 1, "dog": 18, "cat": 17, "laptop": 73, "chair": 62, "car": 3}
MAX_SIDE = 1024
# PlantDoc images were collected from the web, so its CC BY 4.0 label does not prove the photographer's rights. Files
# found by eye to carry a stock-photo watermark are never used (they would be published with the samples).
# Add to this list when a check finds another; paths are relative to PlantDoc's test/ folder.
EXCLUDE_PLANTDOC = {
    # "alamy stock photo" watermark, Alamy image id X91XJE (found 2026-12-06 in the browser check)
    "Potato leaf early blight/early-blight-alternaria-alternata-leaf-spotting-on-potato-leaf-X91XJE.jpg",
    # "SCIENCEPHOTOLIBRARY" watermark (seen 2026-12-06 on the rebuilt sample)
    "Potato leaf late blight/B2750109-Late_blight_on_a_potato_plant-SPL.jpg",
    # EPPO Global Database credit line; EPPO's reuse terms were not confirmed (2026-12-06)
    "Potato leaf early blight/3023.jpg",
}
# File names of stock-photo agencies (2026-12-06 scan of the 236 PlantDoc test names): 'stock', Depositphotos, SPL,
# and Alamy's '<at least 3 hyphenated words>-<6-character id>.jpg'. Over-matching only skips an image.
STOCK_NAME = re.compile(r"stock|depositphotos|shutterstock|dreamstime|alamy|[-_]SPL\.|(?:[a-z]+-){3,}[a-z0-9]{6}\.jpe?g$",
                        re.I)


def excluded_plantdoc(path_rel: str) -> bool:
    name = path_rel.split("/")[-1]
    return any(path_rel.endswith("/" + e) for e in EXCLUDE_PLANTDOC) or bool(STOCK_NAME.search(name))

PROFILES = {
    "samples": [
        {"id": "field_tomato_potato_disease", "kind": "plantdoc", "select": "decision", "want": "DISEASE_DETECTED",
         "crops": ["tomato", "potato"]},
        {"id": "field_other_crop_disease", "kind": "plantdoc", "select": "decision", "want": "DISEASE_DETECTED",
         "crops": ["maize", "apple", "grape", "squash"]},
        {"id": "field_healthy", "kind": "plantdoc", "select": "decision", "want": "HEALTHY", "crops": None},
        {"id": "field_uncertain", "kind": "plantdoc", "select": "decision", "want": "UNCERTAIN",
         "want_reason": "below_selective_threshold", "crops": ["tomato", "potato"]},
        # A leaf unlike the training photos. Policy effb0-v3-policy-2026-12-06b answers it UNCERTAIN (reason
        # ood_energy_below_threshold) instead of OUT_OF_SCOPE; the id keeps its old name so the released image
        # (samples-field.zip) and the demo links stay the same, and the selection picks the same photo.
        {"id": "field_out_of_scope", "kind": "plantdoc", "select": "decision", "want": "UNCERTAIN",
         "want_reason": "ood_energy_below_threshold", "crops": None},
        {"id": "field_unseen_disease", "kind": "plantdoc_unmapped", "original_label": "Bell_pepper leaf spot",
         "stated_crop": "pepper_bell"},
        {"id": "blurred_leaf", "kind": "blur", "of": "field_tomato_potato_disease", "radius": 8},
        {"id": "person", "kind": "coco", "category": "person"},
    ],
    "fixtures": [
        {"id": "known_disease_lab", "kind": "plantvillage_test", "label": "tomato__early_blight"},
        {"id": "healthy_leaf_lab", "kind": "plantvillage_test", "label": "tomato__healthy"},
        {"id": "known_disease_field", "kind": "plantdoc", "select": "label", "label": "tomato__early_blight"},
        {"id": "known_disease_field_2", "kind": "plantdoc", "select": "label", "label": "potato__late_blight"},
        {"id": "healthy_leaf_field", "kind": "plantdoc", "select": "label", "label": "tomato__healthy"},
        {"id": "unseen_disease", "kind": "plantdoc_unmapped", "original_label": "Bell_pepper leaf spot",
         "stated_crop": "pepper_bell"},
        {"id": "blurred_leaf", "kind": "blur", "of": "known_disease_field", "radius": 8},
        {"id": "person", "kind": "coco", "category": "person"},
        {"id": "animal", "kind": "coco", "category": "dog"},
        {"id": "object", "kind": "coco", "category": "laptop"},
        {"id": "document", "kind": "document"},
    ],
}


def resized_jpeg(im: Image.Image) -> bytes:
    im = im.convert("RGB")
    if max(im.size) > MAX_SIDE:
        s = MAX_SIDE / max(im.size)
        im = im.resize((round(im.width * s), round(im.height * s)), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "JPEG", quality=90)
    return buf.getvalue()


def run_api_checks(pipe, data: bytes, stated_crop: str | None) -> dict:
    """The decision the API would return for these bytes (same order as POST /cases)."""
    from smart_system.vision.pipeline import decode_image
    try:
        im = decode_image(data)
    except ValueError as e:
        return {"decision": "INVALID_FILE", "reasons": [str(e)], "top_k": []}
    if min(im.size) < pipe.min_side:
        return {"decision": "POOR_QUALITY", "reasons": ["too_small"], "top_k": []}
    r = pipe.analyze_image(im, stated_crop, False)
    return {"decision": r["decision"], "reasons": r["reasons"],
            "top_k": [{"label": t["label"], "probability": round(float(t["probability"]), 4)} for t in r["top_k"]]}


def plantdoc_rows(data_root: Path):
    import pandas as pd
    m = pd.read_parquet(data_root / "derived" / "manifest_canonical.parquet")
    t = m[(m.source == "plantdoc_test") & m.decodable].sort_values("path_rel")
    excluded = t.path_rel.map(excluded_plantdoc)
    if excluded.any():
        print(f"[samples] {int(excluded.sum())} PlantDoc file(s) excluded (watermark list / stock-photo names)")
    return t[~excluded]


def plantdoc_path(data_root: Path, path_rel: str) -> Path:
    p = data_root / path_rel
    if p.is_file():
        return p
    # path_rel is relative to the data root, PlantDoc files live in plantdoc_files/ (Windows-safe names)
    alt = data_root / "plantdoc_files" / Path(*Path(path_rel).parts[1:])
    return alt


def coco_pick(data_root: Path, category: str, used: set):
    ann = json.loads((data_root / "coco" / "annotations" / "instances_val2017.json").read_text(encoding="utf-8"))
    lic = {l["id"]: l for l in ann["licenses"]}
    cat = COCO_CATS[category]
    area = {}
    for a in ann["annotations"]:
        if a["category_id"] == cat and not a.get("iscrowd"):
            area[a["image_id"]] = max(area.get(a["image_id"], 0), a["area"])
    for im in sorted(ann["images"], key=lambda x: x["id"]):
        if im["license"] not in COCO_OK_LICENCES or im["id"] not in area or im["file_name"] in used:
            continue
        if area[im["id"]] / (im["width"] * im["height"]) < 0.3:       # the subject must dominate the photo
            continue
        src = data_root / "coco" / "val2017" / im["file_name"]
        if not src.is_file():
            continue
        l = lic[im["license"]]
        meta = {"source": "COCO val2017", "file": im["file_name"], "flickr_url": im.get("flickr_url"),
                "coco_url": im.get("coco_url"), "licence": l["name"], "licence_url": l["url"],
                "selection": f"first COCO val2017 image (by id) with a reusable licence whose largest '{category}' "
                             f"instance covers >= 30 % of the image"}
        return Image.open(src), meta
    raise SystemExit(f"no COCO image found for {category}")


def document_image() -> tuple[Image.Image, dict]:
    im = Image.new("RGB", (900, 1200), "white")
    d = ImageDraw.Draw(im)
    d.text((60, 60), "Generated test page (not a plant)", fill="black")
    for i in range(40):
        d.line((60, 120 + i * 26, 840 - (i * 37) % 300, 120 + i * 26), fill=(40, 40, 40), width=3)
    return im, {"source": "generated by execution/build_field_samples.py", "licence": "none (generated)",
                "selection": "synthetic printed page: lines of 'text' on white"}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--profile", choices=sorted(PROFILES), required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--url-prefix", help="write the API's samples.json next to --out, with urls under this prefix")
    ap.add_argument("--data-root", type=Path, default=os.environ.get("KV_DATA_ROOT"))
    args = ap.parse_args()
    if not args.data_root:
        raise SystemExit("set KV_DATA_ROOT or pass --data-root")
    if args.url_prefix and (":" in args.url_prefix or not args.url_prefix.startswith("/")):
        # Git Bash rewrites '/samples/field' into 'C:/Program Files/Git/samples/field' (MSYS path conversion)
        raise SystemExit(f"--url-prefix must be a URL path such as /samples/field, got {args.url_prefix!r}. "
                         f"In Git Bash run with MSYS_NO_PATHCONV=1.")
    from ai_api.settings import get_settings
    from smart_system.vision.pipeline import VisionPipeline
    s = get_settings()
    pipe = VisionPipeline(s.run_dir, registry=s.kv_model_dir, device=s.kv_device)
    rows = plantdoc_rows(args.data_root)
    args.out.mkdir(parents=True, exist_ok=True)

    built, images, used = [], {}, set()
    for spec in PROFILES[args.profile]:
        kind, stated, meta = spec["kind"], None, {}
        if kind == "plantdoc":
            cand = rows[rows.canonical_label.notna()]
            if spec["select"] == "label":
                cand = cand[cand.canonical_label == spec["label"]]
            elif spec.get("crops"):
                cand = cand[cand.crop.isin(spec["crops"])]
            im = None
            for _, r in cand.iterrows():
                if r.path_rel in used:
                    continue
                src = plantdoc_path(args.data_root, r.path_rel)
                data = resized_jpeg(Image.open(src))
                res = run_api_checks(pipe, data, r.crop)
                if spec["select"] == "label" or (res["decision"] == spec["want"] and (
                        "want_reason" not in spec or spec["want_reason"] in res["reasons"])):
                    im, stated = Image.open(io.BytesIO(data)), r.crop
                    used.add(r.path_rel)
                    meta = {**PLANTDOC, "file": r.path_rel.split("/", 1)[1], "dataset_label": r.original_label,
                            "canonical_label": r.canonical_label,
                            "selection": (f"first PlantDoc test image (sorted by path) labelled {r.canonical_label}"
                                          if spec["select"] == "label" else
                                          f"first PlantDoc test image (sorted by path, crops {spec.get('crops')}) on "
                                          f"which the pipeline returns {spec['want']}"
                                          + (f" with reason {spec['want_reason']}" if "want_reason" in spec else ""))}
                    break
            if im is None:
                print(f"[samples] {spec['id']}: no image found, skipped")
                continue
        elif kind == "plantvillage_test":
            import pandas as pd
            t = pd.read_csv(REPO / "disease_model" / "splits" / "test.csv").sort_values("path_rel")
            r = t[t.canonical_label == spec["label"]].iloc[0]
            im, stated = Image.open(args.data_root / r.path_rel), r.crop
            meta = {"name": "PlantVillage (locked test split)", "licence": "not stated by the repository; local test "
                    "use only, not redistributed", "repo": "https://github.com/spMohanty/PlantVillage-Dataset",
                    "file": r.path_rel, "dataset_label": r.original_label, "canonical_label": r.canonical_label,
                    "selection": f"first image (sorted by path) labelled {r.canonical_label} in "
                                 f"disease_model/splits/test.csv"}
        elif kind == "plantdoc_unmapped":
            cand = rows[rows.original_label == spec["original_label"]]
            r = next(r for _, r in cand.iterrows() if r.path_rel not in used)
            used.add(r.path_rel)
            im, stated = Image.open(plantdoc_path(args.data_root, r.path_rel)), spec["stated_crop"]
            meta = {**PLANTDOC, "file": r.path_rel.split("/", 1)[1], "dataset_label": r.original_label,
                    "canonical_label": None,
                    "selection": f"first PlantDoc test image labelled '{spec['original_label']}', a condition with "
                                 f"no class in this model's taxonomy (docs/DATASET_CARD.md)"}
        elif kind == "blur":
            base = images.get(spec["of"])
            if base is None:
                print(f"[samples] {spec['id']}: base {spec['of']} missing, skipped")
                continue
            im = base["image"].filter(ImageFilter.GaussianBlur(spec["radius"]))
            stated = base["stated_crop"]
            meta = {**{k: v for k, v in base["meta"].items() if k != "selection"},
                    "selection": f"{spec['of']} with a Gaussian blur of radius {spec['radius']} px "
                                 f"(generated by this script)"}
        elif kind == "coco":
            im, meta = coco_pick(args.data_root, spec["category"], used)
            used.add(meta["file"])
        elif kind == "document":
            im, meta = document_image()
        else:
            raise ValueError(kind)

        data = resized_jpeg(im)
        out_path = args.out / f"{spec['id']}.jpg"
        out_path.write_bytes(data)
        res = run_api_checks(pipe, data, stated)
        images[spec["id"]] = {"image": Image.open(io.BytesIO(data)), "stated_crop": stated, "meta": meta}
        built.append({"id": spec["id"], "filename": out_path.name, "stated_crop": stated, "source": meta,
                      "decision_at_build": res["decision"], "reasons_at_build": res["reasons"],
                      "top_k_at_build": res["top_k"]})
        print(f"[samples] {spec['id']:30s} {res['decision']:17s} {res['top_k'][:1]}")

    stamp = {"built": date.today().isoformat(), "policy": pipe.versions["policy"], "classifier": pipe.versions["model"],
             "gate": pipe.versions["gate"], "profile": args.profile}
    (args.out / "manifest.json").write_text(json.dumps({**stamp, "images": built}, indent=1, ensure_ascii=False),
                                            encoding="utf-8")
    lines = [f"# Image sources ({args.profile})", "",
             f"Generated by `execution/build_field_samples.py --profile {args.profile}` on {stamp['built']} "
             f"(classifier {stamp['classifier']}, policy {stamp['policy']}). The images are not committed; run the "
             f"script with KV_DATA_ROOT set to rebuild them.", "",
             "| file | source | original file / URL | licence | selection | decision at build |", "|---|---|---|---|---|---|"]
    for b in built:
        m = b["source"]
        orig = m.get("flickr_url") or m.get("file", "")
        lines.append(f"| {b['filename']} | {m['source'] if 'source' in m else m['name']} | {orig} | "
                     f"{m['licence']} | {m['selection']} | {b['decision_at_build']} |")
    lines += ["", f"PlantDoc: {PLANTDOC['citation']}, {PLANTDOC['repo']}, licence {PLANTDOC['licence']}.",
              "COCO: Lin et al. 2014, images from Flickr under the per-image licence listed."]
    (args.out / "SOURCES.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    if args.url_prefix:
        titles = {"DISEASE_DETECTED": "Field photo: disease", "HEALTHY": "Field photo: healthy leaf",
                  "UNCERTAIN": "Field photo: uncertain", "OUT_OF_SCOPE": "Field photo: out of scope",
                  "POOR_QUALITY": "Blurred photo", "NOT_PLANT": "Not a plant"}
        def title(b):
            if "ood_energy_below_threshold" in b["reasons_at_build"]:
                return "Field photo: unusual leaf"
            return titles.get(b["decision_at_build"], b["decision_at_build"])
        samples = [{"id": b["id"], "title": f"{title(b)}"
                                            f" ({(b['stated_crop'] or 'no crop').replace('_', ' ')})",
                    "crop": b["stated_crop"] or "", "filename": f"{args.out.name}/{b['filename']}",
                    "url": f"{args.url_prefix}/{b['filename']}", "decision_at_build": b["decision_at_build"],
                    "source": b["source"].get("name") or b["source"].get("source"),
                    "licence": b["source"]["licence"], "attribution": b["source"].get("flickr_url")
                    or b["source"].get("repo") or b["source"].get("source"),
                    "original_file": b["source"].get("file")} for b in built]
        (args.out.parent / "samples.json").write_text(json.dumps(samples, indent=1, ensure_ascii=False) + "\n",
                                                      encoding="utf-8")
        print(f"[samples] wrote {args.out.parent / 'samples.json'}")
    print(f"[samples] wrote {len(built)} images, {args.out / 'manifest.json'}, {args.out / 'SOURCES.md'}")


if __name__ == "__main__":
    main()
