"""Phase 10: domain-aware sampling and augmentation variants used by disease_model/scripts/train.py."""
import numpy as np
import pandas as pd
import pytest

from disease_model.scripts.train import sampler_weights
from smart_system.vision.preprocessing import train_transform


def _frame():
    # 90 lab rows (two classes, imbalanced) + 10 field rows
    return pd.DataFrame({"canonical_label": ["a"] * 80 + ["b"] * 10 + ["a"] * 6 + ["b"] * 4,
                         "domain": ["lab"] * 90 + ["field"] * 10})


def test_default_is_effb0_v2_inverse_sqrt():
    tr = _frame()
    w = sampler_weights(tr)
    assert w[0] == pytest.approx(1 / np.sqrt(86)) and w[85] == pytest.approx(1 / np.sqrt(14))


def test_field_fraction_sets_domain_share():
    tr = _frame()
    w = sampler_weights(tr, 0.3)
    f = (tr.domain == "field").to_numpy()
    assert w[f].sum() / w.sum() == pytest.approx(0.3)
    # inside a domain, rarer classes still get more weight per image
    assert w[f & (tr.canonical_label == "b").to_numpy()][0] > w[f & (tr.canonical_label == "a").to_numpy()][0]


def test_field_fraction_needs_both_domains():
    with pytest.raises(AssertionError):
        sampler_weights(_frame()[lambda d: d.domain == "lab"], 0.3)


def test_augmentation_variants():
    v2 = [type(t).__name__ for t in train_transform().transforms]
    v3 = [type(t).__name__ for t in train_transform("v3").transforms]
    assert v2[-1] == "Normalize" and v3[-1] == "RandomErasing" and v3[:-1] == v2
    with pytest.raises(ValueError):
        train_transform("v9")
