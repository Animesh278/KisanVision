"""
Register the EXISTING checkpoint (disease_model/models/disease_model.pth, never modified) as
registry/baseline-v1/model_card.json so it can be evaluated with the same code as new models.

The card references the original weights file by relative path + sha256 (no copy).
`canonical_classes[i]` maps head i into configs/label_map.yaml (null = rice/cassava heads,
which are outside the rebuild taxonomy).

Usage: venv/Scripts/python.exe disease_model/scripts/register_baseline.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import CONFIG_DIR, REPO_ROOT, git_commit, load_yaml, sha256_file  # noqa: E402
from smart_system.vision.preprocessing import EVAL_SPEC  # noqa: E402


def main():
    mdir = REPO_ROOT / "disease_model" / "models"
    classes = json.loads((mdir / "class_names.json").read_text())["class_names"]
    meta = json.loads((mdir / "model_metadata.json").read_text())
    lm = load_yaml(CONFIG_DIR / "label_map.yaml")
    mo = lm["model_outputs"]["baseline-v1"]
    base_map = lm["sources"][mo["same_as_source"]]
    canon = []
    for c in classes:
        if c in base_map:
            canon.append(base_map[c])
        elif c in (mo.get("extra") or {}):
            canon.append(mo["extra"][c])
        elif c in (mo.get("out_of_taxonomy") or []):
            canon.append(None)
        else:
            sys.exit(f"baseline head {c!r} is not mapped in label_map.model_outputs.baseline-v1")
    card = {
        "run_id": "baseline-v1",
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "registered_by": "disease_model/scripts/register_baseline.py",
        "git_commit": git_commit(),
        "arch": "efficientnet_b0",
        "head": {"type": "Sequential(Dropout, Linear)", "dropout": 0.3, "in_features": 1280},
        "classes": classes,
        "canonical_classes": canon,
        "weights": {"path": "disease_model/models/disease_model.pth",
                    "sha256": sha256_file(mdir / "disease_model.pth")},
        "preprocessing": EVAL_SPEC,
        "previous_serving": "smart_system/disease_engine.py used Resize(256)+CenterCrop(224) plus horizontal-flip "
                            "TTA (softmax average). Evaluation here uses the shared eval transform WITHOUT TTA.",
        "training_record": {
            "source": "disease_model/models/model_metadata.json (written by the legacy train_disease_model.py)",
            "best_val_accuracy_reported": meta.get("best_val_accuracy"),
            "caveat": "per-image random 80/20 split over a merged folder that included an offline-augmented copy of "
                      "PlantVillage; the same split chose the checkpoint and drove the LR scheduler. Not comparable "
                      "with rebuild metrics.",
            "train_images": meta.get("train_images"), "val_images": meta.get("val_images"),
        },
        "evaluation_caveat": "The baseline was trained on PlantVillage images (random 80 %), so it has very likely seen "
                             "images in the rebuild's PlantVillage-derived `test` split: its in-domain numbers are "
                             "optimistic. `field_test` (PlantDoc) and `ood_test` were never in its training data.",
    }
    out = mdir / "registry" / "baseline-v1" / "model_card.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(card, indent=2), encoding="utf-8")
    print(f"[baseline] wrote {out} ({len(classes)} heads, {sum(c is None for c in canon)} out of taxonomy)")


if __name__ == "__main__":
    main()
