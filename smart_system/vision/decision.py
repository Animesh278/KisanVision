"""
Selective decision (rebuild Phase 4). Pure function: no I/O, no model calls, no hand-typed thresholds.

Order (master prompt §3): quality -> plant gate -> OOD energy -> crop consistency -> selective threshold.
All thresholds come from policy.json (see disease_model/scripts/select_thresholds.py).

Exposure refinement (Phase 10, only if policy.json has tau_gate_exposure): an image that fails quality ONLY because
it is too dark or overexposed is still scored by the plant gate; if that score is below tau_gate_exposure (chosen so
that at most 3 % of exposure-degraded validation leaves fall below it) the decision is NOT_PLANT, with the exposure
reasons kept. Blurry or too-small images stay POOR_QUALITY: the gate is not trusted on them.

Low energy on a leaf (2026-12-06b): `ood_energy_action` in policy.json says what a low in-distribution score does to
a photo that passed the plant gate. "OUT_OF_SCOPE" (the default, and the effb0-v2 / first effb0-v3 behaviour) refuses
it. "UNCERTAIN" gives the labelled best guess instead, with reason ood_energy_below_threshold. tau_energy is chosen
for 95 % TPR per domain, so about 1 in 20 field photos of SUPPORTED crops fell below it and were told they were out of
scope. Either way such a photo never gets HEALTHY or DISEASE_DETECTED, so the answered set, its accuracy and its risk
do not change. A stated crop the model does not cover is still OUT_OF_SCOPE.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

import numpy as np

from smart_system.vision.ood import in_dist_score, softmax


class Decision(str, Enum):
    INVALID_FILE = "INVALID_FILE"
    POOR_QUALITY = "POOR_QUALITY"
    NOT_PLANT = "NOT_PLANT"
    OUT_OF_SCOPE = "OUT_OF_SCOPE"
    UNCERTAIN = "UNCERTAIN"
    HEALTHY = "HEALTHY"
    DISEASE_DETECTED = "DISEASE_DETECTED"


@dataclass
class Policy:
    """Thresholds read from registry/<run>/policy.json."""
    temperature: float
    tau_gate: float
    tau_energy: float
    tau_select: float
    quality: dict
    version: str = "unknown"
    tau_gate_exposure: float | None = None
    ood_energy_action: str = "OUT_OF_SCOPE"          # or "UNCERTAIN": see the module docstring

    @classmethod
    def from_json(cls, d: dict) -> "Policy":
        t = {x["name"]: x["value"] for x in d["thresholds"]}
        q = {k[len("quality."):]: v for k, v in t.items() if k.startswith("quality.")}
        return cls(temperature=float(t["temperature"]), tau_gate=float(t["tau_gate"]),
                   tau_energy=float(t["tau_energy"]), tau_select=float(t["tau_select"]), quality=q,
                   version=d.get("policy_version", "unknown"),
                   tau_gate_exposure=float(t["tau_gate_exposure"]) if "tau_gate_exposure" in t else None,
                   ood_energy_action=d.get("ood_energy_action", "OUT_OF_SCOPE"))

    def __post_init__(self):
        if self.ood_energy_action not in ("OUT_OF_SCOPE", "UNCERTAIN"):
            raise ValueError(f"ood_energy_action must be OUT_OF_SCOPE or UNCERTAIN, not {self.ood_energy_action!r}")


@dataclass
class Outcome:
    decision: Decision
    reasons: list = field(default_factory=list)
    top_k: list = field(default_factory=list)          # [(class, calibrated prob)], up to 3
    in_dist_score: float | None = None
    crop_restricted: bool = False


EXPOSURE_REASONS = frozenset({"too_dark", "overexposed"})


def exposure_only(quality_reasons) -> bool:
    """True if the quality check failed and every reason is an exposure reason."""
    return bool(quality_reasons) and set(quality_reasons) <= EXPOSURE_REASONS


def crop_of(label: str) -> str:
    return label.split("__", 1)[0]


def decide(*, quality_passed: bool, quality_reasons: list, gate_score: float | None, logits, classes: list,
           healthy: dict, policy: Policy, stated_crop: str | None = None, k: int = 3) -> Outcome:
    """Return the Decision for one image. `healthy` maps class -> is_healthy."""
    if not quality_passed:
        if (policy.tau_gate_exposure is not None and exposure_only(quality_reasons) and gate_score is not None
                and gate_score < policy.tau_gate_exposure):
            return Outcome(Decision.NOT_PLANT, ["plant_gate_below_threshold", *quality_reasons])
        return Outcome(Decision.POOR_QUALITY, list(quality_reasons))
    if gate_score is None or gate_score < policy.tau_gate:
        return Outcome(Decision.NOT_PLANT, ["plant_gate_below_threshold"])
    z = np.asarray(logits, dtype=float).reshape(1, -1)
    s = float(in_dist_score(z, policy.temperature)[0])
    p = softmax(z, policy.temperature)[0]
    order = np.argsort(-p)
    top = [(classes[i], float(p[i])) for i in order[:k]]
    low = s < policy.tau_energy
    if low and policy.ood_energy_action == "OUT_OF_SCOPE":
        return Outcome(Decision.OUT_OF_SCOPE, ["ood_energy_below_threshold"], top, s)
    ood = ["ood_energy_below_threshold"] if low else []
    if stated_crop:
        crop = stated_crop.strip().lower()
        if crop_of(classes[order[0]]) != crop:
            idx = [i for i in order if crop_of(classes[i]) == crop]
            if not idx:
                return Outcome(Decision.OUT_OF_SCOPE, [f"stated_crop_not_supported:{crop}"], top, s)
            mass = float(p[idx].sum())
            restricted = [(classes[i], float(p[i] / mass)) for i in idx[:k]]
            return Outcome(Decision.UNCERTAIN, ["crop_conflict", *ood], restricted, s, crop_restricted=True)
    if low:                                          # a leaf, but unlike the training photos: best guess only
        return Outcome(Decision.UNCERTAIN, ood, top, s)
    if top[0][1] < policy.tau_select:
        return Outcome(Decision.UNCERTAIN, ["below_selective_threshold"], top, s)
    return Outcome(Decision.HEALTHY if healthy[top[0][0]] else Decision.DISEASE_DETECTED, [], top, s)
