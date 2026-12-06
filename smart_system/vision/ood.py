"""
Out-of-distribution score (rebuild Phase 4): energy on temperature-scaled logits (Liu et al., 2020).

in_dist_score = T * logsumexp(z / T)  (= negative energy; HIGHER means more like the training classes).
tau_energy is chosen by select_thresholds.py at 95 % TPR on in-distribution `val` images and stored in policy.json.
"""
from __future__ import annotations

import numpy as np


def softmax(z: np.ndarray, T: float = 1.0) -> np.ndarray:
    z = np.atleast_2d(z) / T
    z = z - z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def in_dist_score(z: np.ndarray, T: float = 1.0) -> np.ndarray:
    """Negative energy, T * logsumexp(z / T), computed stably. Shape (N,)."""
    z = np.atleast_2d(z) / T
    m = z.max(1, keepdims=True)
    return T * (m[:, 0] + np.log(np.exp(z - m).sum(1)))
