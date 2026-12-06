"""Decision branches with stubbed scores, energy score, and quality metrics (rebuild Phase 4)."""
import numpy as np
import pytest
from PIL import Image, ImageFilter

from smart_system.vision.decision import Decision, Policy, decide
from smart_system.vision.ood import in_dist_score
from smart_system.vision.quality import assess, quality_metrics

CLASSES = ["tomato__early_blight", "tomato__healthy", "potato__late_blight", "potato__healthy"]
HEALTHY = {c: c.endswith("healthy") for c in CLASSES}
# Thresholds below are TEST FIXTURES for the branch logic, not the served policy (that comes from policy.json).
POL = Policy(temperature=1.0, tau_gate=0.5, tau_energy=2.0, tau_select=0.6,
             quality={"min_side": 100, "sharpness_min": 10, "brightness_min": 30, "brightness_max": 230,
                      "frac_dark_max": 0.5, "frac_bright_max": 0.5})


def run(logits, gate=0.9, q=True, crop=None):
    return decide(quality_passed=q, quality_reasons=[] if q else ["blurry"], gate_score=gate, logits=logits,
                  classes=CLASSES, healthy=HEALTHY, policy=POL, stated_crop=crop)


def test_poor_quality_first():
    o = run([9, 0, 0, 0], q=False)
    assert o.decision == Decision.POOR_QUALITY and o.reasons == ["blurry"]


def test_not_plant():
    assert run([9, 0, 0, 0], gate=0.1).decision == Decision.NOT_PLANT
    assert run([9, 0, 0, 0], gate=None).decision == Decision.NOT_PLANT


def test_out_of_scope_low_energy():
    o = run([0.1, 0.0, 0.0, 0.0])            # logsumexp ~ 1.41 < tau_energy 2.0
    assert o.decision == Decision.OUT_OF_SCOPE and o.in_dist_score < 2.0


# ---- 2026-12-06b: ood_energy_action = UNCERTAIN (the served effb0-v3 policy) keeps low-energy leaves as a best guess
POLU = Policy(temperature=1.0, tau_gate=0.5, tau_energy=2.0, tau_select=0.6, quality=POL.quality,
              ood_energy_action="UNCERTAIN")


def runu(logits, crop=None):
    return decide(quality_passed=True, quality_reasons=[], gate_score=0.9, logits=logits, classes=CLASSES,
                  healthy=HEALTHY, policy=POLU, stated_crop=crop)


def test_low_energy_leaf_is_uncertain_with_best_guess():
    o = runu([0.1, 0.0, 0.0, 0.0])
    assert o.decision == Decision.UNCERTAIN and o.reasons == ["ood_energy_below_threshold"]
    assert o.top_k[0][0] == "tomato__early_blight" and len(o.top_k) == 3 and o.in_dist_score < 2.0


def test_low_energy_is_never_answered():
    # confident top-1 (p > tau_select) but low energy: still not HEALTHY / DISEASE_DETECTED
    o = runu([1.5, -3, -3, -3])
    assert o.top_k[0][1] > 0.6 and o.in_dist_score < 2.0
    assert o.decision == Decision.UNCERTAIN


def test_low_energy_crop_checks():
    assert runu([0.1, 0, 0, 0], crop="coffee").decision == Decision.OUT_OF_SCOPE     # crop not covered
    o = runu([0.1, 0, 0.05, 0], crop="potato")
    assert o.decision == Decision.UNCERTAIN and o.crop_restricted
    assert o.reasons == ["crop_conflict", "ood_energy_below_threshold"]


def test_high_energy_unchanged_by_action():
    for logits, crop in (([9, 0, 0, 0], None), ([0, 9, 0, 0], None), ([5, 4.8, 0, 0], None), ([9, 0, 3, 1], "potato")):
        a, b = run(logits, crop=crop), runu(logits, crop=crop)
        assert (a.decision, a.reasons, a.top_k) == (b.decision, b.reasons, b.top_k)


def test_ood_energy_action_from_json_and_validated():
    d = {"ood_energy_action": "UNCERTAIN", "thresholds": [
        {"name": "temperature", "value": 1}, {"name": "tau_gate", "value": 0.9},
        {"name": "tau_energy", "value": 4}, {"name": "tau_select", "value": 0.8}]}
    assert Policy.from_json(d).ood_energy_action == "UNCERTAIN"
    del d["ood_energy_action"]
    assert Policy.from_json(d).ood_energy_action == "OUT_OF_SCOPE"           # older policies keep refusing
    with pytest.raises(ValueError):
        Policy(temperature=1, tau_gate=0.5, tau_energy=2, tau_select=0.6, quality={}, ood_energy_action="HEALTHY")


def test_disease_and_healthy():
    assert run([9, 0, 0, 0]).decision == Decision.DISEASE_DETECTED
    assert run([0, 9, 0, 0]).decision == Decision.HEALTHY


def test_uncertain_below_selective_threshold():
    o = run([5, 4.8, 0, 0])
    assert o.decision == Decision.UNCERTAIN and len(o.top_k) == 3 and o.top_k[0][1] < 0.6


def test_crop_conflict_gives_crop_restricted_top3():
    o = run([9, 0, 3, 1], crop="Potato")
    assert o.decision == Decision.UNCERTAIN and o.crop_restricted
    assert [c for c, _ in o.top_k] == ["potato__late_blight", "potato__healthy"]
    assert abs(sum(p for _, p in o.top_k) - 1) < 1e-9


def test_unsupported_stated_crop_is_out_of_scope():
    assert run([9, 0, 0, 0], crop="coffee").decision == Decision.OUT_OF_SCOPE


def test_matching_crop_keeps_decision():
    assert run([9, 0, 0, 0], crop="tomato").decision == Decision.DISEASE_DETECTED


def test_energy_matches_logsumexp():
    z = np.array([[1.0, 2.0, 3.0]])
    assert np.isclose(in_dist_score(z, 1.0)[0], np.log(np.exp(z).sum()))
    assert np.isclose(in_dist_score(z, 2.0)[0], 2 * np.log(np.exp(z / 2).sum()))


def _texture(size=300, seed=0):
    rng = np.random.default_rng(seed)
    a = (rng.random((size // 10, size // 10, 3)) * 255).astype(np.uint8)
    return Image.fromarray(a).resize((size, size), Image.NEAREST)


def test_quality_metrics_move_the_right_way():
    im = _texture()
    base = quality_metrics(im)
    assert quality_metrics(im.filter(ImageFilter.GaussianBlur(6)))["sharpness"] < base["sharpness"] / 5
    dark = Image.fromarray((np.asarray(im) * 0.1).astype(np.uint8))
    assert quality_metrics(dark)["brightness"] < base["brightness"] / 5
    assert quality_metrics(im.resize((80, 80)))["min_side"] == 80


def test_assess_reports_each_reason():
    m = {"min_side": 50, "sharpness": 1, "brightness": 10, "frac_dark": 0.9, "frac_bright": 0.0}
    ok, r = assess(m, POL.quality)
    assert not ok and set(r) == {"too_small", "blurry", "too_dark"}
    m = {"min_side": 500, "sharpness": 100, "brightness": 250, "frac_dark": 0.0, "frac_bright": 0.9}
    assert assess(m, POL.quality) == (False, ["overexposed"])
    m = {"min_side": 500, "sharpness": 100, "brightness": 120, "frac_dark": 0.0, "frac_bright": 0.0}
    assert assess(m, POL.quality) == (True, [])


def test_policy_from_json_roundtrip():
    d = {"policy_version": "x", "thresholds": [
        {"name": "temperature", "value": 1.5}, {"name": "tau_gate", "value": 0.4}, {"name": "tau_energy", "value": 7},
        {"name": "tau_select", "value": 0.7}, {"name": "quality.min_side", "value": 128}]}
    p = Policy.from_json(d)
    assert (p.temperature, p.tau_gate, p.tau_energy, p.tau_select, p.quality) == (1.5, 0.4, 7.0, 0.7, {"min_side": 128})
    assert p.tau_gate_exposure is None                      # a policy without it keeps the effb0-v2 behaviour


# ---- Phase 10: exposure-only quality failures consult the plant gate (fixture thresholds, not the served policy)
POLX = Policy(temperature=1.0, tau_gate=0.5, tau_energy=2.0, tau_select=0.6, quality=POL.quality, tau_gate_exposure=0.05)


def _q(reasons, gate, pol=POLX):
    return decide(quality_passed=False, quality_reasons=reasons, gate_score=gate, logits=[9, 0, 0, 0],
                  classes=CLASSES, healthy=HEALTHY, policy=pol)


def test_dark_non_plant_is_not_plant():
    o = _q(["too_dark"], 0.01)
    assert o.decision == Decision.NOT_PLANT and o.reasons == ["plant_gate_below_threshold", "too_dark"]
    assert _q(["overexposed"], 0.01).decision == Decision.NOT_PLANT
    assert o.top_k == []                                    # no classifier output is exposed for a non-plant


def test_dark_leaf_stays_poor_quality():
    assert _q(["too_dark"], 0.30).decision == Decision.POOR_QUALITY      # gate not sure it is not a leaf
    assert _q(["too_dark"], 0.05).decision == Decision.POOR_QUALITY      # threshold is strict "below"
    assert _q(["too_dark"], None).decision == Decision.POOR_QUALITY      # gate not run


def test_blur_or_small_never_uses_the_gate():
    for r in (["blurry"], ["too_small"], ["blurry", "too_dark"], ["too_small", "overexposed"]):
        assert _q(r, 0.0).decision == Decision.POOR_QUALITY


def test_without_tau_gate_exposure_quality_wins():
    assert _q(["too_dark"], 0.0, pol=POL).decision == Decision.POOR_QUALITY


def test_policy_from_json_reads_tau_gate_exposure():
    d = {"thresholds": [{"name": "temperature", "value": 1}, {"name": "tau_gate", "value": 0.9},
                        {"name": "tau_energy", "value": 4}, {"name": "tau_select", "value": 0.8},
                        {"name": "tau_gate_exposure", "value": 0.037}]}
    assert Policy.from_json(d).tau_gate_exposure == 0.037
