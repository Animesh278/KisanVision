"""
Data-integrity tests for the Phase 1 split manifests (disease_model/splits/*.csv).

Run: venv/Scripts/python.exe -m pytest tests/data -q
Tests that need the derived parquet files ($KV_DATA_ROOT/derived) skip with a clear message
when the data is not on this machine; the CSV-only tests run anywhere the repo is cloned.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
SPLITS = REPO / "disease_model" / "splits"
CONFIGS = REPO / "disease_model" / "configs"
MAIN_SPLITS = ["train", "val", "calib", "test", "field_test"]

pd = pytest.importorskip("pandas")
yaml = pytest.importorskip("yaml")


def _need_splits():
    missing = [s for s in MAIN_SPLITS if not (SPLITS / f"{s}.csv").exists()]
    if missing:
        pytest.skip(f"split manifests missing ({missing}); run disease_model/data_prep/make_splits.py")


@pytest.fixture(scope="module")
def splits():
    _need_splits()
    return {s: pd.read_csv(SPLITS / f"{s}.csv") for s in MAIN_SPLITS}


@pytest.fixture(scope="module")
def label_map():
    return yaml.safe_load((CONFIGS / "label_map.yaml").read_text(encoding="utf-8"))


def _derived_dir() -> Path | None:
    try:
        from dotenv import load_dotenv
        load_dotenv(REPO / ".env")
    except ImportError:
        pass
    root = os.environ.get("KV_DATA_ROOT")
    d = Path(root) / "derived" if root else None
    return d if d and d.is_dir() else None


def test_no_group_in_two_splits(splits):
    owner = {}
    for s, df in splits.items():
        for g in df.group_id.unique():
            assert g not in owner, f"group {g} is in both {owner[g]} and {s}"
            owner[g] = s


def test_no_file_in_two_splits(splits):
    seen = {}
    for s, df in splits.items():
        for h in df.sha256:
            assert h not in seen or seen[h] == s, f"identical file in {seen[h]} and {s}"
            seen[h] = s


def test_all_labels_canonical(splits, label_map):
    canon = set(label_map["canonical"])
    for s, df in splits.items():
        bad = set(df.canonical_label) - canon
        assert not bad, f"{s}: labels not in label_map.canonical: {bad}"
        assert df.canonical_label.notna().all(), f"{s}: unlabelled rows"


def test_paths_are_relative(splits):
    for s, df in splits.items():
        assert not df.path_rel.str.match(r"^([A-Za-z]:|/|\\)").any(), f"{s}: absolute path in manifest"


def test_field_test_is_only_plantdoc_test(splits):
    assert set(splits["field_test"].source) == {"plantdoc_test"}
    for s in ["train", "val", "calib", "test"]:
        assert "plantdoc_test" not in set(splits[s].source), f"plantdoc_test rows leaked into {s}"


def test_derived_sources_not_in_splits(splits):
    for s, df in splits.items():
        assert not df.source.isin(["pv_local_subset", "pv_local_subset_nested"]).any(), \
            f"derived source rows in {s}"


def test_locked_split_guard():
    from disease_model.data_prep.common import assert_split_access
    with pytest.raises(PermissionError):
        assert_split_access("test", "train.py")
    assert_split_access("test", "evaluate.py")       # allowed
    assert_split_access("val", "train.py")           # unlocked split


def test_split_meta_matches_files(splits):
    meta = json.loads((SPLITS / "split_meta.json").read_text(encoding="utf-8"))
    for s in MAIN_SPLITS:
        assert meta["counts"][s] == len(splits[s]), f"split_meta count mismatch for {s}"


def test_no_cross_split_near_duplicates(splits):
    """No pair of images in different splits within the dedupe threshold (pHash AND dHash, any variant)."""
    d = _derived_dir()
    if d is None or not (d / "near_pairs.parquet").exists():
        pytest.skip("KV_DATA_ROOT/derived/near_pairs.parquet not available on this machine")
    cfg = yaml.safe_load((CONFIGS / "dedupe.yaml").read_text(encoding="utf-8"))
    T = int(cfg["hamming_threshold"])
    grouped = pd.read_parquet(d / "manifest_grouped.parquet", columns=["path_rel", "source", "decodable"])
    grouped = grouped[grouped.decodable].reset_index(drop=True)
    split_of = {}
    for s, df in splits.items():
        for p, src in zip(df.path_rel, df.source):
            split_of[(src, p)] = s
    keys = list(zip(grouped.source, grouped.path_rel))
    pairs = pd.read_parquet(d / "near_pairs.parquet")
    pairs = pairs[np.maximum(pairs.dp, pairs.dd) <= T]
    bad = []
    for a, b in zip(pairs.a, pairs.b):
        sa, sb = split_of.get(keys[a]), split_of.get(keys[b])
        if sa and sb and sa != sb:
            bad.append((keys[a], keys[b], sa, sb))
    assert not bad, f"{len(bad)} near-duplicate pairs cross splits, e.g. {bad[:3]}"


def test_class_index_consistency_with_model_card():
    """Every registered model card's classes must be canonical labels and unique (Phase 2+)."""
    reg = REPO / "disease_model" / "models" / "registry"
    cards = list(reg.glob("*/model_card.json")) if reg.is_dir() else []
    if not cards:
        pytest.skip("no model cards in disease_model/models/registry yet (created in Phase 2)")
    lm = yaml.safe_load((CONFIGS / "label_map.yaml").read_text(encoding="utf-8"))
    canon = set(lm["canonical"])
    for c in cards:
        card = json.loads(c.read_text(encoding="utf-8"))
        classes = card["classes"]
        assert len(classes) == len(set(classes)), f"{c}: duplicate class names"
        mapped = card.get("canonical_classes", classes)
        unknown = {x for x in mapped if x is not None and x not in canon}
        assert not unknown, f"{c}: classes not in taxonomy: {unknown}"


def test_ood_sets_disjoint():
    names = ("gate_train", "gate_val", "ood_test", "gate_pos_train", "gate_pos_val", "gate_pos_test")
    files = {s: SPLITS / f"ood_{s}.csv" for s in names}
    if not all(p.exists() for p in files.values()):
        pytest.skip("OOD manifests missing; run disease_model/data_prep/build_ood_sets.py")
    sets = {s: set(pd.read_csv(p).path_rel) for s, p in files.items()}
    for i, a in enumerate(names):          # every pair of OOD / gate manifests is disjoint
        for b in names[i + 1:]:
            assert not sets[a] & sets[b], f"{a} overlaps {b}"


def test_gate_positive_test_split_is_locked():
    from disease_model.data_prep.common import assert_split_access
    with pytest.raises(PermissionError):
        assert_split_access("gate_pos_test", "fit_plant_gate.py")
