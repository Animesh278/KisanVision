"""unseen_metrics (disease_model/scripts/eval_rejection.py, Phase 10): per-group answered fractions and, for known
classes in a new domain, accuracy. Synthetic arrays only; no images or models."""
import numpy as np
import pandas as pd

from disease_model.scripts.eval_rejection import unseen_metrics

CLASSES = ["apple__healthy", "apple__scab", "tomato__bacterial_spot"]


def _probs(idx):
    p = np.full((len(idx), len(CLASSES)), 0.05)
    p[np.arange(len(idx)), idx] = 0.9
    return p


def test_groups_answered_fractions_and_known_accuracy():
    df = pd.DataFrame({
        "group": ["unseen_disease_supported_crop"] * 4 + ["known_class_new_domain"] * 4,
        "original_label": ["Mosaic"] * 4 + ["Healthy"] * 4,
        "canonical_label": [""] * 4 + ["apple__healthy"] * 4,
    })
    dec = np.array(["DISEASE_DETECTED", "UNCERTAIN", "OUT_OF_SCOPE", "UNCERTAIN",
                    "HEALTHY", "HEALTHY", "UNCERTAIN", "DISEASE_DETECTED"])
    crop_dec = np.array(["UNCERTAIN"] * 4 + ["HEALTHY"] * 4)
    p = _probs([1, 1, 0, 0, 0, 0, 0, 1])                  # last known row answered with the wrong class
    out = unseen_metrics(df, dec, crop_dec, p, CLASSES)["by_group"]

    u = out["unseen_disease_supported_crop"]
    assert u["n"] == 4 and u["answered_no_crop"] == 0.25 and u["answered_crop_stated"] == 0.0
    assert u["by_class"]["Mosaic"]["top1_if_answered_no_crop"] == {"apple__scab": 1}
    assert "accuracy_no_rejection" not in u["by_class"]["Mosaic"]

    k = out["known_class_new_domain"]["by_class"]["Healthy"]
    assert k["answered_no_crop"] == 0.75 and k["answered_crop_stated"] == 1.0
    assert k["accuracy_no_rejection"] == 0.75                # 3 of 4 argmax = apple__healthy
    assert abs(k["accuracy_on_answered_no_crop"] - 2 / 3) < 1e-9   # answered rows 0,1,3 -> 2 correct


def test_known_class_nothing_answered_gives_none():
    df = pd.DataFrame({"group": ["known_class_new_domain"] * 2, "original_label": ["Healthy"] * 2,
                       "canonical_label": ["apple__healthy"] * 2})
    dec = np.array(["UNCERTAIN", "NOT_PLANT"])
    out = unseen_metrics(df, dec, dec, _probs([0, 0]), CLASSES)
    assert out["by_group"]["known_class_new_domain"]["by_class"]["Healthy"]["accuracy_on_answered_no_crop"] is None
