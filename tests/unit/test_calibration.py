"""Temperature scaling recovers a known temperature and maps heads to canonical classes (rebuild Phase 3)."""
import numpy as np
import pytest

pytest.importorskip("torch")
from disease_model.scripts.calibrate import fit_temperature, head_to_canon_matrix, metrics  # noqa: E402


def test_recovers_known_temperature():
    rng = np.random.default_rng(0)
    z_true = rng.normal(0, 2, size=(4000, 5))
    p = np.exp(z_true) / np.exp(z_true).sum(1, keepdims=True)
    y = np.array([rng.choice(5, p=r) for r in p])
    M, _ = head_to_canon_matrix([f"c{i}" for i in range(5)])
    T = fit_temperature(z_true * 3.0, y, M)          # over-confident logits -> T close to 3
    assert 2.6 < T < 3.4
    assert metrics(z_true * 3.0, y, M, T)["nll"] < metrics(z_true * 3.0, y, M, 1.0)["nll"]


def test_out_of_taxonomy_heads_pool_into_one_column():
    M, names = head_to_canon_matrix(["a", None, "b", "a", None])
    assert names == ["a", "b", "__out_of_taxonomy__"]
    assert M.sum(0).tolist() == [2, 1, 2] and M.sum(1).tolist() == [1] * 5
