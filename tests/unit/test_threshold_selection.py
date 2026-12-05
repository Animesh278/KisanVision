"""Threshold selectors used by select_thresholds.py / fit_plant_gate.py (rebuild Phase 4)."""
import numpy as np

from disease_model.scripts.fit_plant_gate import tau_for_frr
from disease_model.scripts.select_thresholds import selective_threshold


def test_selective_threshold_meets_target_with_max_coverage():
    rng = np.random.default_rng(1)
    conf = rng.random(1000)
    correct = (rng.random(1000) < conf).astype(float)     # higher confidence -> more often right
    t, cov, err = selective_threshold(conf, correct, 0.10, 20)
    acc = conf >= t
    assert err <= 0.10 and abs(acc.mean() - cov) < 1e-9 and 1 - correct[acc].mean() <= 0.10
    lower = conf >= t - 0.05                                 # accepting more would break the target
    assert 1 - correct[lower].mean() > 0.10 or lower.sum() == acc.sum()


def test_selective_threshold_when_target_unreachable():
    t, cov, err = selective_threshold(np.array([0.9, 0.8, 0.7]), np.zeros(3), 0.10, 1)
    assert (t, cov, err) == (1.0, 0.0, None)


def test_gate_tau_holds_frr_on_each_domain():
    rng = np.random.default_rng(2)
    scores = np.r_[rng.uniform(0.9, 1.0, 1000), rng.uniform(0.3, 1.0, 227)]
    groups = np.array(["leaf_lab"] * 1000 + ["leaf_field"] * 227)
    tau = tau_for_frr(scores, groups, 0.03)
    for g in ("leaf_lab", "leaf_field"):
        assert (scores[groups == g] < tau).mean() <= 0.03
