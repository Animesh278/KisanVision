"""
Fit the plant gate (rebuild Phase 4). Reads only non-locked manifests.

  python disease_model/scripts/fit_plant_gate.py [--device cuda] [--gate-id plant_gate-v1]

Positives (plant): train/val leaf images (all field rows + a class-stratified lab sample) and COCO plant-like
images (gate_pos_train / gate_pos_val). Negatives (not plant): ood_gate_train / ood_gate_val (COCO + synthetic green).
Fits (a) logistic regression on frozen CLIP ViT-B/32 embeddings (C by 5-fold CV, balanced class weights) and
(b) zero-shot CLIP prompts; keeps the one with the lower FAR at FRR <= target on validation LEAVES.
Writes registry/<gate_id>/{gate.joblib, gate_card.json, val_scores.npz}. tau_gate itself is chosen later by
select_thresholds.py from val_scores.npz.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import REPO_ROOT, git_commit, read_split  # noqa: E402
from smart_system.vision.plant_gate import (CLIP_ARCH, OTHER_PROMPTS, PLANT_PROMPTS, ClipEmbedder,  # noqa: E402
                                            logreg_scores, zeroshot_scores)
from smart_system.vision.preprocessing import load_rgb  # noqa: E402

REGISTRY = REPO_ROOT / "disease_model" / "models" / "registry"
CACHE = REPO_ROOT / ".tmp" / "plant_gate"


def leaf_sample(split, n_lab, seed):
    df = read_split(split, __file__)
    field = df[df.domain == "field"]
    lab = df[df.domain == "lab"]
    per = max(1, n_lab // lab.canonical_label.nunique())
    lab = lab.groupby("canonical_label", group_keys=False).apply(lambda g: g.sample(min(len(g), per), random_state=seed))
    return field, lab


def frame(split_name, n_lab, seed):
    """One gate dataset: path, y (1 plant / 0 not), group (leaf_field, leaf_lab, plantlike, neg:<category>)."""
    import pandas as pd
    field, lab = leaf_sample(split_name, n_lab, seed)
    gp = read_split(f"gate_pos_{'train' if split_name == 'train' else 'val'}", __file__)
    neg = read_split(f"gate_{'train' if split_name == 'train' else 'val'}", __file__)
    parts = [pd.DataFrame({"abs_path": field.abs_path, "path_rel": field.path_rel, "y": 1, "group": "leaf_field"}),
             pd.DataFrame({"abs_path": lab.abs_path, "path_rel": lab.path_rel, "y": 1, "group": "leaf_lab"}),
             pd.DataFrame({"abs_path": gp.abs_path, "path_rel": gp.path_rel, "y": 1, "group": "plantlike"}),
             pd.DataFrame({"abs_path": neg.abs_path, "path_rel": neg.path_rel, "y": 0, "group": "neg:" + neg.category})]
    return pd.concat(parts, ignore_index=True)


def embed(emb: ClipEmbedder, df, tag, batch=64):
    CACHE.mkdir(parents=True, exist_ok=True)
    key = hashlib.sha1("\n".join(df.path_rel).encode()).hexdigest()[:12]
    f = CACHE / f"emb_{tag}_{key}.npy"
    if f.exists():
        return np.load(f)
    out = []
    for i in range(0, len(df), batch):
        out.append(emb.embed_images([load_rgb(p) for p in df.abs_path.iloc[i:i + batch]]))
        if (i // batch) % 20 == 0:
            print(f"[gate] embed {tag} {i + batch}/{len(df)}", flush=True)
    E = np.concatenate(out)
    np.save(f, E)
    return E


def tau_for_frr(scores, groups, frr):
    """Highest threshold that rejects at most `frr` of the valid leaves of EACH domain (lab and field)."""
    return float(min(np.quantile(scores[groups == g], frr, method="lower") for g in ("leaf_lab", "leaf_field") if (groups == g).any()))


def far_at_frr(scores, y, groups, frr):
    tau = tau_for_frr(scores, groups, frr)
    return float((scores[y == 0] >= tau).mean()), tau


def auroc(pos, neg):
    from sklearn.metrics import roc_auc_score
    return float(roc_auc_score(np.r_[np.ones(len(pos)), np.zeros(len(neg))], np.r_[pos, neg]))


def main():
    import joblib
    from sklearn.linear_model import LogisticRegressionCV
    from sklearn.preprocessing import StandardScaler
    ap = argparse.ArgumentParser()
    ap.add_argument("--device", default=None)
    ap.add_argument("--gate-id", default="plant_gate-v1")
    ap.add_argument("--n-lab-train", type=int, default=2000)
    ap.add_argument("--n-lab-val", type=int, default=1000)
    ap.add_argument("--target-frr", type=float, default=0.03)
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    t0 = time.time()

    tr, va = frame("train", args.n_lab_train, args.seed), frame("val", args.n_lab_val, args.seed)
    emb = ClipEmbedder(args.device)
    Etr, Eva = embed(emb, tr, "train"), embed(emb, va, "val")
    ytr, yva = tr.y.to_numpy(), va.y.to_numpy()
    leaf = va.group.str.startswith("leaf_").to_numpy()

    sc = StandardScaler().fit(Etr)
    lr = LogisticRegressionCV(Cs=[0.01, 0.03, 0.1, 0.3, 1.0], cv=5, class_weight="balanced", max_iter=5000,
                              scoring="roc_auc", random_state=args.seed).fit(sc.transform(Etr), ytr)
    lr_params = {"kind": "logreg", "clip_arch": CLIP_ARCH, "mean": sc.mean_, "scale": sc.scale_,
                 "coef": lr.coef_[0], "intercept": float(lr.intercept_[0]), "C": float(lr.C_[0])}
    text = emb.embed_texts(PLANT_PROMPTS + OTHER_PROMPTS)
    zs_params = {"kind": "zeroshot", "clip_arch": CLIP_ARCH, "text_emb": text, "n_plant": len(PLANT_PROMPTS),
                 "prompts": PLANT_PROMPTS + OTHER_PROMPTS}

    results, scores = {}, {}
    for name, params, fn in (("logreg", lr_params, logreg_scores), ("zeroshot", zs_params, None)):
        s = fn(Eva, params) if fn else zeroshot_scores(Eva, text, len(PLANT_PROMPTS))
        far, tau = far_at_frr(s, yva, va.group.to_numpy(), args.target_frr)
        results[name] = {"val_auroc_leaves_vs_neg": auroc(s[leaf], s[yva == 0]),
                         "val_auroc_all_pos_vs_neg": auroc(s[yva == 1], s[yva == 0]),
                         f"val_far_at_frr{args.target_frr}": far, "tau_at_target": tau,
                         "val_frr_plantlike_at_tau": float((s[(va.group == "plantlike").to_numpy()] < tau).mean()),
                         "val_frr_lab_leaves_at_tau": float((s[(va.group == "leaf_lab").to_numpy()] < tau).mean()),
                         "val_frr_field_leaves_at_tau": float((s[(va.group == "leaf_field").to_numpy()] < tau).mean())}
        scores[name] = s
    key = f"val_far_at_frr{args.target_frr}"
    chosen = min(results, key=lambda k: (results[k][key], -results[k]["val_auroc_leaves_vs_neg"]))
    payload = lr_params if chosen == "logreg" else zs_params

    out = REGISTRY / args.gate_id
    out.mkdir(parents=True, exist_ok=True)
    joblib.dump(payload, out / "gate.joblib")
    np.savez_compressed(out / "val_scores.npz", score=scores[chosen], y=yva, group=va.group.to_numpy(),
                        path_rel=va.path_rel.to_numpy())
    card = {"gate_id": args.gate_id, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "git_commit": git_commit(),
            "file": "gate.joblib", "kind": chosen, "clip_arch": CLIP_ARCH, "clip_preprocess": "clip.load default",
            "selection": f"lower FAR at FRR<={args.target_frr} on validation leaves of EACH domain (tie: AUROC)",
            "train_counts": tr.group.str.split(":").str[0].value_counts().to_dict(),
            "val_counts": va.group.str.split(":").str[0].value_counts().to_dict(),
            "comparison_on_gate_val": results, "logreg_C": lr_params["C"],
            "note": "tau_gate is chosen by select_thresholds.py and stored in the classifier run's policy.json",
            "blocked": "no real hard negatives (artificial plants, green fabric, painted leaves); FAR on those is unmeasured",
            "seconds": round(time.time() - t0, 1)}
    (out / "gate_card.json").write_text(json.dumps(card, indent=1), encoding="utf-8")
    print(json.dumps({"chosen": chosen, **results}, indent=1))


if __name__ == "__main__":
    main()
