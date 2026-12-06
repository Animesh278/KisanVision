"""
Rejection / selective-prediction evaluation on the LOCKED sets (rebuild Phase 4).

  python disease_model/scripts/eval_rejection.py --run effb0-v2 [--openset-run effb0-v2-openset] [--device cuda]

Runs the serving decision chain (quality -> plant gate -> energy -> selective; no stated crop) with the thresholds in
registry/<run>/policy.json on: test (lab leaves), field_test (PlantDoc leaves), ood_test (non-plant), gate_pos_test
(other plants: COCO potted plant / broccoli). Reports gate FAR/FRR, OOD AUROC (energy) on non-plant images that
passed the gate, decision distribution per set, risk-coverage curves and AURC.
Open-set experiment (--openset-run): a model trained without its card's `held_out_classes`; reports how often
test images of those classes are flagged by energy (threshold at 95 % TPR on its own val) and by the selective rule.
Writes reports/<run>/rejection.json, rejection_summary.md, risk_coverage.png.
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
from disease_model.scripts.evaluate import REGISTRY, REPORTS, auroc, fpr_at_tpr, run_logits  # noqa: E402
from smart_system.vision.classifier import load_classifier  # noqa: E402
from smart_system.vision.decision import Decision, Policy, decide  # noqa: E402
from smart_system.vision.ood import in_dist_score, softmax  # noqa: E402
from smart_system.vision.preprocessing import load_rgb  # noqa: E402
from smart_system.vision.quality import QUALITY_SIZE, assess, quality_metrics  # noqa: E402

CACHE = REPO_ROOT / ".tmp" / "rejection"
SETS = ("test", "field_test", "ood_test", "gate_pos_test")
OPTIONAL_SETS = ("unseen_test",)       # Phase 10: real problems outside the taxonomy (build_unseen_set.py), if built
ANSWERED = ("HEALTHY", "DISEASE_DETECTED")


def cached(name, fn):
    CACHE.mkdir(parents=True, exist_ok=True)
    f = CACHE / name
    if f.exists():
        return np.load(f, allow_pickle=True)
    v = fn()
    np.save(f, v)
    return v


def risk_coverage(conf, correct):
    order = np.argsort(-conf)
    ok = correct[order]
    n = np.arange(1, len(ok) + 1)
    risk = np.cumsum(1 - ok) / n
    return n / len(ok), risk, float(risk.mean())        # AURC = mean selective risk over all coverages


def main():
    import pandas as pd
    from smart_system.vision.plant_gate import PlantGate
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--openset-run", default=None)
    ap.add_argument("--device", default=None)
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    t0 = time.time()

    pol_d = json.loads((REGISTRY / args.run / "policy.json").read_text())
    pol = Policy.from_json(pol_d)
    clf = load_classifier(REGISTRY / args.run / "model_card.json", device=args.device)
    classes = clf.card["canonical_classes"]
    healthy = {c: c.endswith("__healthy") for c in classes}
    gate = PlantGate(REGISTRY / pol_d["gate_id"] / "gate_card.json", device=args.device)

    res = {"run_id": args.run, "policy_version": pol.version, "gate_id": gate.version, "created": time.strftime(
        "%Y-%m-%d %H:%M:%S"), "git_commit": git_commit(), "quality_size": QUALITY_SIZE, "sets": {}}
    rc = {}
    data = {}
    from disease_model.data_prep.common import SPLITS_DIR
    sets = list(SETS) + [s for s in OPTIONAL_SETS if (SPLITS_DIR / f"{s}.csv").exists()]
    for s in sets:
        df = read_split(s, __file__)
        paths = df.abs_path.tolist()
        z = cached(f"logits_{args.run}_{s}.npy", lambda: run_logits(clf, df.abs_path, 64, args.workers))

        def gate_scores():
            out = []
            for i in range(0, len(paths), 64):
                out.append(gate.score([load_rgb(p) for p in paths[i:i + 64]]))
            return np.concatenate(out)
        g = cached(f"gate_{gate.version}_{s}.npy", gate_scores)
        q = cached(f"quality_{QUALITY_SIZE}_{s}.npy",
                   lambda: np.array([quality_metrics(load_rgb(p)) for p in paths], dtype=object))
        outs = []
        for i in range(len(df)):
            ok, reasons = assess(q[i], pol.quality)
            outs.append(decide(quality_passed=ok, quality_reasons=reasons, gate_score=float(g[i]), logits=z[i],
                               classes=classes, healthy=healthy, policy=pol))
        dec = np.array([o.decision.value for o in outs])
        p = softmax(z, pol.temperature)
        e = in_dist_score(z, pol.temperature)
        data[s] = {"df": df, "z": z, "g": g, "dec": dec, "p": p, "e": e}
        m = {"n": int(len(df)), "decisions": {d.value: int((dec == d.value).sum()) for d in Decision},
             "gate_pass_rate": float((g >= pol.tau_gate).mean())}
        m["decision_fractions"] = {k: v / len(df) for k, v in m["decisions"].items()}
        if s == "unseen_test":
            crop_dec = []
            for i in range(len(df)):
                ok, reasons = assess(q[i], pol.quality)
                crop_dec.append(decide(quality_passed=ok, quality_reasons=reasons, gate_score=float(g[i]), logits=z[i],
                                       classes=classes, healthy=healthy, policy=pol,
                                       stated_crop=df.crop.iloc[i]).decision.value)
            m.update(unseen_metrics(df, dec, np.array(crop_dec), softmax(z, pol.temperature), classes))
        elif "canonical_label" in df.columns:
            y = df.canonical_label.to_numpy()
            pred = np.array(classes)[p.argmax(1)]
            correct = (pred == y).astype(float)
            answered = np.isin(dec, ["HEALTHY", "DISEASE_DETECTED"])
            m.update({"gate_frr": float((g < pol.tau_gate).mean()),
                      "answered_coverage": float(answered.mean()),
                      "answered_accuracy": float(correct[answered].mean()) if answered.any() else None,
                      "accuracy_all_no_rejection": float(correct.mean())})
            cov, risk, aurc = risk_coverage(p.max(1), correct)
            rc[s] = (cov, risk)
            m["aurc_msp"] = aurc
            m["risk_at_coverage"] = {f"{c:.1f}": float(risk[max(0, int(c * len(risk)) - 1)]) for c in (0.5, 0.8, 0.9, 1.0)}
        else:
            m["gate_far" if s == "ood_test" else "gate_pass_rate_other_plants"] = m["gate_pass_rate"]
            if s == "ood_test" and "category" in df.columns:
                m["gate_far_by_category"] = {c: float((g[(df.category == c).to_numpy()] >= pol.tau_gate).mean())
                                             for c in sorted(df.category.unique())}
        res["sets"][s] = m
        print(f"[rejection] {s}: n={len(df)} {m['decisions']}", flush=True)

    # OOD separability (energy, MSP) between in-distribution leaves and non-plant images that PASSED the gate
    passed = data["ood_test"]["g"] >= pol.tau_gate
    res["ood_after_gate"] = {"n_ood_passed_gate": int(passed.sum())}
    if passed.sum() >= 5:
        for s in ("test", "field_test"):
            for k, pos, neg in (("energy", data[s]["e"], data["ood_test"]["e"][passed]),
                                ("msp", data[s]["p"].max(1), data["ood_test"]["p"][passed].max(1))):
                f, thr = fpr_at_tpr(pos, neg)
                res["ood_after_gate"][f"{s}_vs_ood_{k}"] = {"auroc": auroc(pos, neg), "fpr_at_95tpr": f}
    else:
        res["ood_after_gate"]["note"] = "fewer than 5 non-plant images passed the gate; AUROC not computed"

    if args.openset_run:
        res["openset"] = openset(args, read_split)

    out = REPORTS / args.run
    out.mkdir(parents=True, exist_ok=True)
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(figsize=(5, 4))
    for s, (cov, risk) in rc.items():
        ax.plot(cov, risk, label=f"{s} (AURC {res['sets'][s]['aurc_msp']:.3f})")
    ax.axhline(0.10, ls="--", color="grey", lw=0.8)
    ax.set_xlabel("coverage"); ax.set_ylabel("selective risk (error)"); ax.set_title(f"{args.run}: risk-coverage (MSP)")
    ax.legend(fontsize=7); fig.tight_layout(); fig.savefig(out / "risk_coverage.png", dpi=150); plt.close(fig)
    res["seconds"] = round(time.time() - t0, 1)
    (out / "rejection.json").write_text(json.dumps(res, indent=1, default=float), encoding="utf-8")
    write_summary(res, out / "rejection_summary.md")
    print((out / "rejection_summary.md").read_text(encoding="utf-8"))


def openset(args, read_split_fn):
    run = args.openset_run
    clf = load_classifier(REGISTRY / run / "model_card.json", device=args.device)
    held = clf.card["held_out_classes"]
    va = read_split_fn("val", __file__)
    va = va[~va.canonical_label.isin(held)]
    te = read_split_fn("test", __file__)
    z_va = cached(f"logits_{run}_val_known.npy", lambda: run_logits(clf, va.abs_path, 64, args.workers))
    z_te = cached(f"logits_{run}_test.npy", lambda: run_logits(clf, te.abs_path, 64, args.workers))
    unk = te.canonical_label.isin(held).to_numpy()
    out = {"run_id": run, "held_out_classes": held, "temperature": 1.0, "n_test_known": int((~unk).sum()),
           "n_test_held_out": int(unk.sum())}
    for k, sv, st in (("energy", in_dist_score(z_va), in_dist_score(z_te)),
                      ("msp", softmax(z_va).max(1), softmax(z_te).max(1))):
        thr = float(np.quantile(sv, 0.05))                     # 95 % TPR on known-class val
        out[k] = {"threshold_95tpr_val": thr, "auroc_known_vs_held_out": auroc(st[~unk], st[unk]),
                  "held_out_flagged": float((st[unk] < thr).mean()), "known_flagged": float((st[~unk] < thr).mean()),
                  "held_out_flagged_by_class": {c: float((st[(te.canonical_label == c).to_numpy()] < thr).mean())
                                                for c in held}}
    p = softmax(z_te)
    names = np.array(clf.card["canonical_classes"])
    pred = names[p.argmax(1)]
    out["held_out_predicted_as_top"] = {c: pd_top(pred[(te.canonical_label == c).to_numpy()]) for c in held}
    return out


def pd_top(a):
    import pandas as pd
    return {k: int(v) for k, v in pd.Series(a).value_counts().head(3).items()}


def unseen_metrics(df, dec, crop_dec, p, classes):
    """Per group: decision fractions with no stated crop and with the row's crop stated. For unseen problems the
    harmful outcome is an answer (HEALTHY / DISEASE_DETECTED); for known classes in a new domain, accuracy on answered."""
    out = {"by_group": {}}
    pred = np.array(classes)[p.argmax(1)]
    for grp in sorted(df.group.unique()):
        gm = (df.group == grp).to_numpy()
        e = {"n": int(gm.sum())}
        for tag, d in (("no_crop", dec), ("crop_stated", crop_dec)):
            e[f"decisions_{tag}"] = {k: int(v) for k, v in zip(*np.unique(d[gm], return_counts=True))}
            e[f"answered_{tag}"] = float(np.isin(d[gm], ANSWERED).mean())
        e["by_class"] = {}
        for c in sorted(df.original_label[gm].unique()):
            cm = gm & (df.original_label == c).to_numpy()
            ce = {"n": int(cm.sum()), "answered_no_crop": float(np.isin(dec[cm], ANSWERED).mean()),
                  "answered_crop_stated": float(np.isin(crop_dec[cm], ANSWERED).mean()),
                  "decisions_no_crop": {k: int(v) for k, v in zip(*np.unique(dec[cm], return_counts=True))},
                  "decisions_crop_stated": {k: int(v) for k, v in zip(*np.unique(crop_dec[cm], return_counts=True))},
                  "top1_if_answered_no_crop": pd_top(pred[cm & np.isin(dec, ANSWERED)])}
            if grp == "known_class_new_domain":
                y = df.canonical_label[cm].to_numpy()
                ok = pred[cm] == y
                ans = np.isin(dec[cm], ANSWERED)
                ce.update(accuracy_no_rejection=float(ok.mean()),
                          accuracy_on_answered_no_crop=float(ok[ans].mean()) if ans.any() else None)
            e["by_class"][c] = ce
        out["by_group"][grp] = e
    return out


def write_summary(r, path):
    L = [f"# Rejection evaluation: {r['run_id']} (generated by eval_rejection.py)\n",
         f"- {r['created']} | git `{r['git_commit']}` | policy `{r['policy_version']}` | gate `{r['gate_id']}`\n",
         "| set | n | " + " | ".join(d.value for d in Decision) + " |", "|---|---|" + "---|" * len(Decision)]
    for s, m in r["sets"].items():
        L.append(f"| {s} | {m['n']} | " + " | ".join(f"{m['decision_fractions'][d.value]:.3f}" for d in Decision) + " |")
    L.append("\n## Gate\n")
    for s, m in r["sets"].items():
        for k in ("gate_frr", "gate_far", "gate_pass_rate_other_plants"):
            if k in m:
                L.append(f"- {s}: {k} = {m[k]:.4f}")
    L.append("\n## Selective prediction (no stated crop)\n")
    for s in ("test", "field_test"):
        m = r["sets"][s]
        acc = f"{m['answered_accuracy']:.4f}" if m["answered_accuracy"] is not None else "n/a"
        L.append(f"- {s}: answered coverage {m['answered_coverage']:.4f}, accuracy on answered {acc}, "
                 f"accuracy with no rejection {m['accuracy_all_no_rejection']:.4f}, AURC(MSP) {m['aurc_msp']:.4f}, "
                 f"risk@coverage {m['risk_at_coverage']}")
    L.append(f"\n## OOD after the gate\n\n```\n{json.dumps(r['ood_after_gate'], indent=1, default=float)}\n```")
    if "openset" in r:
        L.append(f"\n## Open-set experiment\n\n```\n{json.dumps(r['openset'], indent=1, default=float)}\n```")
    if "unseen_test" in r["sets"]:
        L.append("\n## Unseen problems and new domains (`unseen_test`, locked; built by build_unseen_set.py)\n")
        L.append("Answered = HEALTHY or DISEASE_DETECTED. For unseen problems every answer is a wrong answer.\n")
        L.append("| group | class | n | answered, no crop | answered, crop stated | accuracy on answered (known classes) |")
        L.append("|---|---|---|---|---|---|")
        for grp, e in r["sets"]["unseen_test"]["by_group"].items():
            for c, ce in e["by_class"].items():
                acc = ce.get("accuracy_on_answered_no_crop")
                acc_s = "" if grp != "known_class_new_domain" else (f"{acc:.3f}" if acc is not None else "n/a")
                L.append(f"| {grp} | {c} | {ce['n']} | {ce['answered_no_crop']:.3f} | "
                         f"{ce['answered_crop_stated']:.3f} | {acc_s} |")
        L.append("\n## Not measured (blocked)\n\n- Real hard negatives (artificial plants, green fabric, painted leaves).")
    else:
        L.append("\n## Not measured (blocked)\n\n- Real unseen-disease images (outside the taxonomy).\n"
                 "- Real hard negatives (artificial plants, green fabric, painted leaves).")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
