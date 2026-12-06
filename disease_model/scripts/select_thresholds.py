"""
Choose every serving threshold from data and write registry/<run>/policy.json (rebuild Phase 4).
Reads only non-locked splits: train (quality percentiles), val (energy), calib (selective), quality_val, gate val scores.

  python disease_model/scripts/select_thresholds.py --run effb0-v2 --gate plant_gate-v1 [--device cuda]

Each entry: {name, value, metric, target, split, run_id, date, achieved}. Nothing else in the code base may
hard-code these values; decision.Policy reads them from this file.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import REPO_ROOT, git_commit, read_split  # noqa: E402
from disease_model.scripts.evaluate import REGISTRY, REPORTS, run_logits  # noqa: E402
from disease_model.scripts.fit_plant_gate import tau_for_frr  # noqa: E402
from smart_system.vision.classifier import load_classifier  # noqa: E402
from smart_system.vision.ood import in_dist_score, softmax  # noqa: E402
from smart_system.vision.quality import QUALITY_SIZE, assess, quality_metrics  # noqa: E402
from smart_system.vision.preprocessing import load_rgb  # noqa: E402

CACHE = REPO_ROOT / ".tmp" / "thresholds"


def cached_logits(clf, run, split, df, workers):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"logits_{run}_{split}.npy"
    if f.exists() and np.load(f).shape[0] == len(df):
        return np.load(f)
    z = run_logits(clf, df.abs_path, 64, workers)
    np.save(f, z)
    return z


def quality_table(paths, tag):
    import pandas as pd
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / f"quality_{tag}_{QUALITY_SIZE}.csv"
    if f.exists():
        q = pd.read_csv(f)
        if len(q) == len(paths):
            return q
    q = pd.DataFrame([quality_metrics(load_rgb(p)) for p in paths])
    q.to_csv(f, index=False)
    return q


def selective_threshold(conf, correct, target, min_accepted):
    """Lowest t such that error among {conf >= t} <= target (with at least min_accepted accepted)."""
    order = np.argsort(-conf)
    c, ok = conf[order], correct[order]
    err = np.cumsum(1 - ok) / np.arange(1, len(ok) + 1)          # error when accepting the top-i
    valid = np.where((err <= target) & (np.arange(1, len(ok) + 1) >= min_accepted))[0]
    if not len(valid):
        return 1.0, 0.0, None
    i = valid.max()                                               # largest coverage meeting the target
    return float(c[i]), float((i + 1) / len(ok)), float(err[i])


def main():
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--gate", default="plant_gate-v1")
    ap.add_argument("--device", default=None)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--energy-tpr", type=float, default=0.95)
    ap.add_argument("--selective-risk", type=float, default=0.10)
    ap.add_argument("--selective-subset", choices=["each", "all", "field"], default="each",
                    help="calib rows whose selective error must meet the target (each = lab AND field)")
    ap.add_argument("--min-accepted", type=int, default=20)
    ap.add_argument("--gate-frr", type=float, default=0.03)
    ap.add_argument("--ood-energy-action", choices=["UNCERTAIN", "OUT_OF_SCOPE"], default="UNCERTAIN",
                    help="what a leaf below tau_energy gets (see smart_system/vision/decision.py)")
    ap.add_argument("--quality-pct", type=float, default=1.0)
    ap.add_argument("--quality-sample", type=int, default=4000)
    ap.add_argument("--no-exposure-gate", action="store_true",
                    help="do not add tau_gate_exposure (reproduces the effb0-v2 policy)")
    args = ap.parse_args()
    date = time.strftime("%Y-%m-%d")
    entries, report = [], {}

    def add(name, value, metric, target, split, achieved=None):
        entries.append({"name": name, "value": float(value), "metric": metric, "target": target, "split": split,
                        "run_id": args.run, "date": date, "achieved": achieved})

    # 1. temperature
    cal = json.loads((REGISTRY / args.run / "calibration.json").read_text())
    T = float(cal["temperature"])
    add("temperature", T, "NLL (temperature scaling, LBFGS)", "min NLL", "calib",
        {"ece_15_before": cal["calib_before_T1"]["ece_15"], "ece_15_after": cal["calib_after"]["ece_15"]})

    clf = load_classifier(REGISTRY / args.run / "model_card.json", device=args.device)
    canon = clf.card.get("canonical_classes", clf.classes)
    assert all(c is not None for c in canon), "policy selection expects a model whose heads are all canonical"

    # 2. tau_energy at 95 % TPR on val (in-distribution leaves)
    va = read_split("val", __file__)
    s_va = in_dist_score(cached_logits(clf, args.run, "val", va, args.workers), T)
    dom = va.domain.to_numpy()
    # TPR >= target on EACH domain (lab and field); "lower" keeps the target strict
    tau_e = float(min(np.quantile(s_va[dom == d], 1 - args.energy_tpr, method="lower") for d in sorted(set(dom))))
    tpr_by = {d: float((s_va[dom == d] >= tau_e).mean()) for d in sorted(set(dom))}
    add("tau_energy", tau_e, "in-distribution score T*logsumexp(z/T); TPR on val, each domain", args.energy_tpr, "val",
        {"tpr_all": float((s_va >= tau_e).mean()), **{f"tpr_{d}": v for d, v in tpr_by.items()}})

    # 3. tau_select on calib (rows that pass tau_energy), selective error <= target
    ca = read_split("calib", __file__)
    z_ca = cached_logits(clf, args.run, "calib", ca, args.workers)
    p = softmax(z_ca, T)
    conf, pred = p.max(1), np.array(canon)[p.argmax(1)]
    correct = (pred == ca.canonical_label.to_numpy()).astype(float)
    passed = in_dist_score(z_ca, T) >= tau_e
    sel = {}
    for subset, mask in (("all", passed), ("field", passed & (ca.domain == "field").to_numpy()),
                         ("lab", passed & (ca.domain == "lab").to_numpy())):
        t, cov, err = selective_threshold(conf[mask], correct[mask], args.selective_risk, args.min_accepted)
        sel[subset] = {"n": int(mask.sum()), "threshold": t, "coverage": cov, "selective_error": err,
                       "error_at_full_coverage": float(1 - correct[mask].mean())}
    if args.selective_subset == "each":
        chosen = {"threshold": max(sel["lab"]["threshold"], sel["field"]["threshold"])}
    else:
        chosen = sel[args.selective_subset]
    # what the chosen threshold does to each subset
    for subset, mask in (("all", passed), ("field", passed & (ca.domain == "field").to_numpy()),
                         ("lab", passed & (ca.domain == "lab").to_numpy())):
        acc = mask & (conf >= chosen["threshold"])
        sel[subset]["at_chosen_threshold"] = {"coverage": float(acc.sum() / max(mask.sum(), 1)),
                                              "selective_error": float(1 - correct[acc].mean()) if acc.any() else None}
    add("tau_select", chosen["threshold"], f"selective error on calib[{args.selective_subset}] rows passing tau_energy",
        args.selective_risk, f"calib:{args.selective_subset}", sel)
    report["selective"] = sel

    # 4. tau_gate: FRR <= target on validation leaves
    g = np.load(REGISTRY / args.gate / "val_scores.npz", allow_pickle=True)
    leaf = np.char.startswith(g["group"].astype(str), "leaf_")
    groups = g["group"].astype(str)
    tau_g = tau_for_frr(g["score"], groups, args.gate_frr)          # FRR <= target on lab AND field leaves
    neg = g["y"] == 0
    add("tau_gate", tau_g, f"plant-gate P(plant); FRR on validation leaves, each domain ({args.gate})", args.gate_frr,
        "val leaves + ood_gate_val", {"frr_leaves": float((g["score"][leaf] < tau_g).mean()),
                                      "frr_field_leaves": float((g["score"][groups == "leaf_field"] < tau_g).mean()),
                                      "frr_lab_leaves": float((g["score"][groups == "leaf_lab"] < tau_g).mean()),
                                      "frr_plantlike": float((g["score"][groups == "plantlike"] < tau_g).mean()),
                                      "far_negatives": float((g["score"][neg] >= tau_g).mean())})

    # 5. quality thresholds from train percentiles; verify on quality_val
    tr = read_split("train", __file__)
    smp = pd.concat([tr[tr.domain == "field"],
                     tr[tr.domain == "lab"].sample(max(0, args.quality_sample - (tr.domain == "field").sum()),
                                                   random_state=42)])
    qt = quality_table(smp.abs_path.tolist(), f"train{len(smp)}")
    lo, hi = args.quality_pct, 100 - args.quality_pct
    qdom = smp.domain.to_numpy()

    def pct(col, q, agg):      # per-domain percentile, then the most permissive across domains
        return float(agg(np.percentile(qt[col].to_numpy()[qdom == d], q) for d in sorted(set(qdom))))
    thr = {"min_side": pct("min_side", lo, min), "sharpness_min": pct("sharpness", lo, min),
           "brightness_min": pct("brightness", lo, min), "brightness_max": pct("brightness", hi, max),
           "frac_dark_max": pct("frac_dark", hi, max), "frac_bright_max": pct("frac_bright", hi, max)}
    qt_by_dom = {d: float(np.mean([not assess(r, thr)[0] for r in qt[qdom == d].to_dict(orient="records")]))
                 for d in sorted(set(qdom))}
    qv = read_split("quality_val", __file__)
    qq = quality_table(qv.abs_path.tolist(), "quality_val")
    verdict = [assess(r, thr) for r in qq.to_dict(orient="records")]
    qv["rejected"] = [not ok for ok, _ in verdict]
    qv["reasons"] = [",".join(r) for _, r in verdict]
    by_deg = qv.groupby("degradation").rejected.mean().to_dict()
    train_frr = float(np.mean([not assess(r, thr)[0] for r in qt.to_dict(orient="records")]))
    for k, v in thr.items():
        p_ = lo if k in ("min_side", "sharpness_min", "brightness_min") else hi
        add(f"quality.{k}", v, f"{p_}th percentile per domain of train sample (n={len(qt)}, field rows all, lab "
            f"sampled), most permissive domain", f"p{p_:g}", "train", None)
    report["quality"] = {"train_sample_rejected": train_frr, "train_sample_rejected_by_domain": qt_by_dom, "quality_val_rejection_rate": by_deg,
                         "quality_size": QUALITY_SIZE}

    # 6. tau_gate_exposure (Phase 10): images that fail quality ONLY on exposure are scored by the gate; below this
    #    value they are NOT_PLANT instead of POOR_QUALITY. Chosen on the synthetic exposure variants of VAL leaves
    #    (quality_val): at most --gate-frr of the exposure-only failures of EACH variant may fall below it.
    if not args.no_exposure_gate:
        from smart_system.vision.decision import exposure_only
        from smart_system.vision.plant_gate import PlantGate
        from disease_model.data_prep.common import data_root
        gate = PlantGate(REGISTRY / args.gate / "gate_card.json", device=args.device)
        f = CACHE / f"gate_{gate.version}_quality_val.npy"
        if f.exists() and np.load(f).shape[0] == len(qv):
            gs = np.load(f)
        else:
            paths = qv.abs_path.tolist()
            gs = np.concatenate([gate.score([load_rgb(x) for x in paths[i:i + 32]]) for i in range(0, len(paths), 32)])
            np.save(f, gs)
        qv["gate"] = gs
        qv["expo_only"] = [exposure_only(r.split(",") if r else []) for r in qv.reasons]
        variants = sorted(d for d in qv.degradation.unique() if qv[(qv.degradation == d) & qv.expo_only].shape[0]
                          >= args.min_accepted)
        per = {d: float(np.quantile(qv[(qv.degradation == d) & qv.expo_only].gate, args.gate_frr, method="lower"))
               for d in variants}
        tau_x = min(per.values())
        # what it does on real validation images (gate val set: val leaves + ood_gate_val negatives)
        vq = quality_table([str(data_root() / x) for x in g["path_rel"].astype(str)], "gate_val")
        vexp = np.array([exposure_only(assess(r, thr)[1]) for r in vq.to_dict(orient="records")])
        sc, y = g["score"], g["y"]
        ach = {"per_variant_quantile": per,
               **{f"leaves_below_{d}": float((qv[(qv.degradation == d) & qv.expo_only].gate < tau_x).mean())
                  for d in variants},
               "n_exposure_only_val_leaves": int((vexp & (y == 1)).sum()),
               "val_leaves_exposure_only_below": int((vexp & (y == 1) & (sc < tau_x)).sum()),
               "n_exposure_only_val_negatives": int((vexp & (y == 0)).sum()),
               "val_negatives_exposure_only_below": int((vexp & (y == 0) & (sc < tau_x)).sum())}
        add("tau_gate_exposure", tau_x, "plant-gate P(plant) for exposure-only quality failures; fraction of "
            "exposure-degraded val leaves below it, each variant", args.gate_frr, "quality_val (+ gate val set)", ach)
        report["exposure_gate"] = ach

    pol = {"policy_version": f"{args.run}-policy-{date}", "run_id": args.run, "gate_id": args.gate,
           "created": time.strftime("%Y-%m-%d %H:%M:%S"), "git_commit": git_commit(),
           "ood_energy_action": args.ood_energy_action, "thresholds": entries,
           "report": report}
    (REGISTRY / args.run / "policy.json").write_text(json.dumps(pol, indent=1, default=float), encoding="utf-8")
    out = REPORTS / args.run
    out.mkdir(parents=True, exist_ok=True)
    L = [f"# Thresholds for {args.run} (generated by select_thresholds.py, {pol['created']}, git `{pol['git_commit']}`)\n",
         "| name | value | metric | target | split | achieved |", "|---|---|---|---|---|---|"]
    for e in entries:
        ach = json.dumps(e["achieved"], default=float) if e["achieved"] is not None else ""
        L.append(f"| {e['name']} | {e['value']:.6g} | {e['metric']} | {e['target']} | {e['split']} | "
                 f"{ach[:300]} |")
    L.append(f"\n## Quality verification on the synthetic set (rejection rate per variant; `valid` should be low)\n")
    for k, v in sorted(by_deg.items()):
        L.append(f"- {k}: {v:.3f}")
    L.append(f"- train sample rejected (all checks combined): {train_frr:.3f}; by domain "
             + ", ".join(f"{d} {v:.3f}" for d, v in qt_by_dom.items()))
    (out / "thresholds.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print("\n".join(L))


if __name__ == "__main__":
    main()
