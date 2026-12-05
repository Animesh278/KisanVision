"""
Phase 1 / step 4: leak-free splits by duplicate group.

Pools and rules (decision recorded in docs/CHANGELOG_REBUILD.md):
  * lab   (role=primary, PlantVillage)  -> StratifiedGroupKFold(10): 7 train / 1 val / 1 calib / 1 test
  * field (role=field_train, PlantDoc train) -> StratifiedGroupKFold(10): 8 train / 1 val / 1 calib (never test,
    field data is scarce and the official PlantDoc test split is the field test)
  * role=field_test (PlantDoc official test) -> 'field_test' (LOCKED)
  * any image in the same duplicate group as a field_test image -> 'excluded' (reason recorded)
  * field images whose group already received a lab split follow that split (groups never straddle splits)
  * role=derived -> 'excluded' (duplicate matching only)
  * classes with < label_map.min_unique_images unique groups in train-eligible pools are flagged 'insufficient'

Input  : $KV_DATA_ROOT/derived/manifest_grouped.parquet
Output : disease_model/splits/{train,val,calib,test,field_test,excluded}.csv  (relative paths, tracked in git)
         disease_model/splits/split_meta.json, disease_model/data_reports/split_report.md
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import warnings
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import (  # noqa: E402
    CONFIG_DIR, DATA_REPORTS_DIR, SPLITS_DIR, derived_dir, git_commit, load_yaml,
    sha256_of_file_list)

COLUMNS = ["path_rel", "base", "source", "domain", "original_label", "canonical_label", "crop",
           "is_healthy", "group_id", "sha256", "width", "height"]
SPLITS = ["train", "val", "calib", "test", "field_test"]


def sgkf_assign(df, fold_to_split: dict, seed: int, n_splits: int = 10):
    """StratifiedGroupKFold over (canonical_label, group_id); returns split name per row."""
    from sklearn.model_selection import StratifiedGroupKFold
    out = np.empty(len(df), dtype=object)
    if df.empty:
        return out
    sgkf = StratifiedGroupKFold(n_splits=n_splits, shuffle=True, random_state=seed)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")  # classes with < n_splits groups trigger a sklearn warning
        for k, (_, te) in enumerate(sgkf.split(np.zeros(len(df)), df.canonical_label, df.group_id)):
            out[te] = fold_to_split[k]
    return out


def main():
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=42)
    args = ap.parse_args()
    t0 = time.time()
    lm = load_yaml(CONFIG_DIR / "label_map.yaml")
    min_unique = int(lm.get("min_unique_images", 100))

    src_path = derived_dir() / "manifest_grouped.parquet"
    df = pd.read_parquet(src_path)
    df = df[df.decodable].reset_index(drop=True)
    df["split"] = None
    df["exclude_reason"] = None

    # derived sources and unlabeled rows never enter a split here (OOD sets: build_ood_sets.py)
    m = df.role == "derived"
    df.loc[m, ["split", "exclude_reason"]] = ["excluded", "derived source (duplicate matching only)"]
    df = df[(df.role != "ood")].reset_index(drop=True)
    # labels deliberately left unmapped in label_map (`excluded`), e.g. PlantDoc 'Bell_pepper leaf spot'
    m = df.canonical_label.isna() & df.split.isna()
    df.loc[m, ["split", "exclude_reason"]] = ["excluded", "label excluded in label_map.yaml"]

    # locked field test
    ft = (df.role == "field_test") & df.split.isna()
    df.loc[ft, "split"] = "field_test"
    ft_groups = set(df.loc[ft, "group_id"])
    leak = ~ft & df.group_id.isin(ft_groups) & df.split.isna()
    df.loc[leak, ["split", "exclude_reason"]] = ["excluded", "same duplicate group as a field_test image"]

    # lab pool: 70/10/10/10
    lab = (df.role == "primary") & df.split.isna()
    lab_map = {k: "train" for k in range(10)}
    lab_map.update({0: "test", 1: "calib", 2: "val"})
    df.loc[lab, "split"] = sgkf_assign(df[lab].reset_index(drop=True), lab_map, args.seed)

    # field-train pool: groups already placed via the lab pool keep that split
    group_split = df[df.split.isin(SPLITS)].drop_duplicates("group_id").set_index("group_id").split
    fld = (df.role == "field_train") & df.split.isna()
    follow = fld & df.group_id.isin(group_split.index)
    df.loc[follow, "split"] = df.loc[follow, "group_id"].map(group_split)
    fld = (df.role == "field_train") & df.split.isna()
    fmap = {k: "train" for k in range(10)}
    fmap.update({0: "val", 1: "calib"})
    df.loc[fld, "split"] = sgkf_assign(df[fld].reset_index(drop=True), fmap, args.seed)

    assert df.split.notna().all(), "unassigned rows"
    # invariant: a group never appears in two different splits
    per_group = df[df.split != "excluded"].groupby("group_id").split.nunique()
    assert (per_group <= 1).all(), f"{int((per_group > 1).sum())} groups straddle splits"

    SPLITS_DIR.mkdir(parents=True, exist_ok=True)
    for s in SPLITS + ["excluded"]:
        cols = COLUMNS + (["exclude_reason"] if s == "excluded" else [])
        part = df[df.split == s]
        if s == "excluded":   # derived local copies are only counted in the report (keeps git small)
            part = part[part.role != "derived"]
        part[cols].sort_values(["canonical_label", "path_rel"], na_position="last").to_csv(
            SPLITS_DIR / f"{s}.csv", index=False, lineterminator="\n")

    # insufficient classes (unique groups in train-eligible pools)
    elig = df[df.split.isin(["train", "val", "calib", "test"])]
    ug = elig.groupby("canonical_label").group_id.nunique()
    insufficient = sorted(ug[ug < min_unique].index)
    absent = sorted(set(lm["canonical"]) - set(ug.index))

    csvs = [SPLITS_DIR / f"{s}.csv" for s in SPLITS + ["excluded"]]
    meta = {
        "created": time.strftime("%Y-%m-%d %H:%M:%S"),
        "git_commit": git_commit(),
        "seed": args.seed,
        "method": "sklearn StratifiedGroupKFold(n_splits=10, shuffle=True); lab 7/1/1/1 (train/val/calib/test); field_train 8/1/1 (train/val/calib)",
        "dedupe_config": load_yaml(CONFIG_DIR / "dedupe.yaml"),
        "input_manifest": src_path.name,
        "split_manifest_sha256": sha256_of_file_list(csvs),
        "label_map_sha256": sha256_of_file_list([CONFIG_DIR / "label_map.yaml"]),
        "counts": {s: int((df.split == s).sum()) for s in SPLITS + ["excluded"]},
        "excluded_csv_rows": int(((df.split == "excluded") & (df.role != "derived")).sum()),
        "insufficient_classes": insufficient,
        "classes_without_trainable_images": absent,
        "min_unique_images": min_unique,
    }
    (SPLITS_DIR / "split_meta.json").write_text(json.dumps(meta, indent=2, default=str), encoding="utf-8")

    L = ["# Split report (generated by `disease_model/data_prep/make_splits.py`)\n",
         f"- git commit `{meta['git_commit']}` | seed {args.seed} | split manifest sha256 `{meta['split_manifest_sha256'][:16]}`",
         f"- Method: {meta['method']}",
         f"- Near-duplicate threshold: T={meta['dedupe_config']['hamming_threshold']} (see dedupe_report.md)\n",
         "## Totals\n", "| split | images | groups |", "|---|---|---|"]
    for s in SPLITS + ["excluded"]:
        d = df[df.split == s]
        L.append(f"| {s} | {len(d):,} | {d.group_id.nunique():,} |")
    L.append("\n## Exclusions\n")
    ex = df[df.split == "excluded"].groupby(["source", "exclude_reason"]).size()
    L += [f"- {s}: {r}: {n:,}" for (s, r), n in ex.items()] or ["None."]
    L.append("\n## Images per class and split\n")
    piv = df[df.split.isin(SPLITS)].pivot_table(index="canonical_label", columns="split", values="path_rel",
                                               aggfunc="count", fill_value=0).reindex(columns=SPLITS, fill_value=0)
    L.append("| canonical_label | " + " | ".join(SPLITS) + " | unique groups (train-eligible) | status |")
    L.append("|---|" + "---|" * (len(SPLITS) + 2))
    for lab_, r in piv.iterrows():
        st = "insufficient" if lab_ in insufficient else ("no lab/field-train images" if lab_ in absent else "ok")
        L.append(f"| {lab_} | " + " | ".join(f"{int(v):,}" for v in r.values) + f" | {int(ug.get(lab_, 0)):,} | {st} |")
    L.append("\n## Images per source and split\n")
    ps = df.pivot_table(index="source", columns="split", values="path_rel", aggfunc="count", fill_value=0)
    L.append("| source | " + " | ".join(ps.columns) + " |")
    L.append("|---|" + "---|" * len(ps.columns))
    for s, r in ps.iterrows():
        L.append(f"| {s} | " + " | ".join(f"{int(v):,}" for v in r.values) + " |")
    L.append(f"\nInsufficient classes (< {min_unique} unique groups): {', '.join(insufficient) or 'none'}")
    L.append(f"\nCanonical classes with no train-eligible images: {', '.join(absent) or 'none'}")
    (DATA_REPORTS_DIR / "split_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"[splits] {meta['counts']} | insufficient={insufficient} | {time.time()-t0:.0f} s")


if __name__ == "__main__":
    main()
