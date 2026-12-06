"""
Evaluate a registered classifier on the LOCKED splits (only this script and eval_rejection.py may read them).

  venv/Scripts/python.exe disease_model/scripts/evaluate.py --run baseline-v1 [--splits test,field_test,ood_test]
        [--device cuda|cpu] [--temperature T | --policy] [--latency 100]

Model outputs are mapped to the canonical taxonomy with the card's `canonical_classes`: the probability of a
canonical class is the sum of its heads; heads mapped to null (e.g. rice/cassava in baseline-v1) form an extra
"__out_of_taxonomy__" column, and predicting it counts as an error.

Per labelled split (test, field_test): accuracy, balanced accuracy, macro/weighted P/R/F1, per-class table,
row-normalised confusion matrix, top-3 accuracy, macro one-vs-rest ROC-AUC, ECE (15 bins), NLL, Brier, reliability diagram.
For ood_test (non-plant): closed-set behaviour (what the model predicts and how confidently) and the separability of
in-domain test vs ood_test by max-softmax probability (MSP) and energy (AUROC, FPR at 95 % TPR).
CPU latency: batch size 1, preprocessing + forward pass, p50/p95.

Outputs: disease_model/reports/<run>/{metrics.json, summary.md, per_class_<split>.csv, confusion_<split>.{csv,png},
reliability_<split>.png, logits_<split>.npz}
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
from smart_system.vision.classifier import load_classifier  # noqa: E402
from smart_system.vision.preprocessing import eval_transform, load_rgb  # noqa: E402

REGISTRY = REPO_ROOT / "disease_model" / "models" / "registry"
REPORTS = REPO_ROOT / "disease_model" / "reports"
OOT = "__out_of_taxonomy__"
N_BINS = 15


class ImageDS:
    def __init__(self, paths):
        self.paths = list(paths)
        self.tf = eval_transform()

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        return self.tf(load_rgb(self.paths[i]))


def run_logits(clf, paths, batch: int, workers: int):
    import torch
    from torch.utils.data import DataLoader
    dl = DataLoader(ImageDS(paths), batch_size=batch, num_workers=workers, shuffle=False)
    out = []
    for x in dl:
        logits, _ = clf.forward(x)
        out.append(logits.float().cpu())
    return torch.cat(out).numpy()


def softmax(z):
    z = z - z.max(1, keepdims=True)
    e = np.exp(z)
    return e / e.sum(1, keepdims=True)


def canonical_probs(p_heads, canon_of_head):
    """(N,H) head probabilities -> (N,K+1) canonical probabilities with OOT as the last column."""
    labels = sorted({c for c in canon_of_head if c is not None})
    idx = {c: k for k, c in enumerate(labels)}
    Q = np.zeros((p_heads.shape[0], len(labels) + 1))
    for h, c in enumerate(canon_of_head):
        Q[:, idx[c] if c is not None else len(labels)] += p_heads[:, h]
    return Q, labels + [OOT]


def ece_and_bins(conf, correct, n_bins=N_BINS):
    edges = np.linspace(0, 1, n_bins + 1)
    ece, rows = 0.0, []
    for lo, hi in zip(edges[:-1], edges[1:]):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            acc, cf = correct[m].mean(), conf[m].mean()
            ece += m.mean() * abs(acc - cf)
            rows.append((float(lo), float(hi), int(m.sum()), float(acc), float(cf)))
    return float(ece), rows


def auroc(pos_scores, neg_scores):
    """P(score_pos > score_neg) with ties counted as 1/2 (Mann-Whitney)."""
    from scipy.stats import rankdata
    s = np.concatenate([pos_scores, neg_scores])
    r = rankdata(s)
    n1, n0 = len(pos_scores), len(neg_scores)
    return float((r[:n1].sum() - n1 * (n1 + 1) / 2) / (n1 * n0))


def fpr_at_tpr(pos_scores, neg_scores, tpr=0.95):
    thr = np.quantile(pos_scores, 1 - tpr)   # keep 95 % of in-distribution (higher = more in-dist)
    return float((neg_scores >= thr).mean()), float(thr)


def labelled_metrics(Q, names, y_names, out_dir: Path, split: str):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import pandas as pd
    from sklearn.metrics import (accuracy_score, balanced_accuracy_score, confusion_matrix,
                                 precision_recall_fscore_support, roc_auc_score)
    idx = {c: k for k, c in enumerate(names)}
    y = np.array([idx[c] for c in y_names])
    pred = Q.argmax(1)
    present = sorted(set(y))
    pnames = [names[k] for k in present]
    P, R, F, S = precision_recall_fscore_support(y, pred, labels=present, zero_division=0)
    per = pd.DataFrame({"class": pnames, "precision": P, "recall": R, "f1": F, "support": S}).sort_values("f1")
    per.to_csv(out_dir / f"per_class_{split}.csv", index=False)
    mp, mr, mf, _ = precision_recall_fscore_support(y, pred, labels=present, average="macro", zero_division=0)
    wp, wr, wf, _ = precision_recall_fscore_support(y, pred, labels=present, average="weighted", zero_division=0)
    top3 = float(np.mean([y[i] in np.argsort(-Q[i])[:3] for i in range(len(y))]))
    aucs = [roc_auc_score((y == k).astype(int), Q[:, k]) for k in present if 0 < (y == k).sum() < len(y)]
    conf = Q.max(1)
    correct = (pred == y).astype(float)
    ece, bins = ece_and_bins(conf, correct)
    nll = float(-np.mean(np.log(np.clip(Q[np.arange(len(y)), y], 1e-12, 1))))
    onehot = np.zeros_like(Q)
    onehot[np.arange(len(y)), y] = 1
    brier = float(np.mean(np.sum((Q - onehot) ** 2, 1)))
    # confusion matrix over true classes (rows) x all predicted columns that occur
    cols = sorted(set(present) | set(pred.tolist()))
    cm = confusion_matrix(y, pred, labels=cols)
    rows_m = [cols.index(k) for k in present]
    cmn = cm[rows_m] / np.maximum(cm[rows_m].sum(1, keepdims=True), 1)
    pd.DataFrame(cm[rows_m], index=pnames, columns=[names[k] for k in cols]).to_csv(out_dir / f"confusion_{split}.csv")
    fig, ax = plt.subplots(figsize=(max(8, len(cols) * 0.32), max(6, len(present) * 0.3)))
    ax.imshow(cmn, cmap="Blues", vmin=0, vmax=1)
    ax.set_xticks(range(len(cols)), [names[k] for k in cols], rotation=90, fontsize=6)
    ax.set_yticks(range(len(present)), pnames, fontsize=6)
    ax.set_xlabel("predicted"); ax.set_ylabel("true"); ax.set_title(f"{split}: row-normalised confusion")
    fig.tight_layout(); fig.savefig(out_dir / f"confusion_{split}.png", dpi=150); plt.close(fig)
    fig, ax = plt.subplots(figsize=(4.5, 4.5))
    ax.plot([0, 1], [0, 1], "--", color="grey")
    if bins:
        ax.plot([b[4] for b in bins], [b[3] for b in bins], "o-")
    ax.set_xlabel("mean confidence"); ax.set_ylabel("accuracy"); ax.set_title(f"{split}: reliability (ECE {ece:.3f})")
    fig.tight_layout(); fig.savefig(out_dir / f"reliability_{split}.png", dpi=150); plt.close(fig)
    return {
        "n": int(len(y)), "n_classes_present": len(present),
        "accuracy": float(accuracy_score(y, pred)), "balanced_accuracy": float(balanced_accuracy_score(y, pred)),
        "macro_precision": float(mp), "macro_recall": float(mr), "macro_f1": float(mf),
        "weighted_precision": float(wp), "weighted_recall": float(wr), "weighted_f1": float(wf),
        "top3_accuracy": top3, "macro_ovr_roc_auc": float(np.mean(aucs)) if aucs else None,
        "ece_15": ece, "nll": nll, "brier": brier,
        "predicted_out_of_taxonomy": int((pred == idx[OOT]).sum()) if OOT in idx else 0,
        "reliability_bins": [dict(zip(["lo", "hi", "n", "acc", "conf"], b)) for b in bins],
        "per_class": per.to_dict(orient="records"),
        "weak_classes_f1_below_0.80": per[per.f1 < 0.80]["class"].tolist(),
    }


def latency_cpu(card_path, paths, n):
    import torch
    clf = load_classifier(card_path, device="cpu", verify_sha=False)
    tf = eval_transform()
    torch.set_num_threads(max(1, torch.get_num_threads()))
    times = []
    for p in paths[: n + 5]:
        t0 = time.perf_counter()
        x = tf(load_rgb(p)).unsqueeze(0)
        clf.forward(x)
        times.append((time.perf_counter() - t0) * 1000)
    t = np.array(times[5:])   # drop warm-up
    return {"n": int(len(t)), "p50_ms": float(np.percentile(t, 50)), "p95_ms": float(np.percentile(t, 95)),
            "threads": torch.get_num_threads(), "scope": "load + eval transform + forward, batch 1, CPU"}


def main():
    import torch
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--splits", default="test,field_test,ood_test")
    ap.add_argument("--device", default=None)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--temperature", type=float, default=None, help="override; default 1.0 or policy.json")
    ap.add_argument("--policy", action="store_true", help="use temperature from registry/<run>/policy.json")
    ap.add_argument("--calibrated", action="store_true", help="use temperature from registry/<run>/calibration.json")
    ap.add_argument("--out-name", default=None, help="report folder name (default: the run id)")
    ap.add_argument("--latency", type=int, default=100)
    args = ap.parse_args()

    card_path = REGISTRY / args.run / "model_card.json"
    clf = load_classifier(card_path, device=args.device)
    canon_of_head = clf.card.get("canonical_classes", clf.classes)
    T, t_src = 1.0, "none (raw softmax)"
    if args.policy:
        pol = json.loads((REGISTRY / args.run / "policy.json").read_text())
        T = float(next(t["value"] for t in pol["thresholds"] if t["name"] == "temperature"))
        t_src = "policy.json"
    if args.calibrated:
        T = float(json.loads((REGISTRY / args.run / "calibration.json").read_text())["temperature"])
        t_src = "calibration.json (fit on calib)"
    if args.temperature is not None:
        T, t_src = args.temperature, "--temperature"

    out_dir = REPORTS / (args.out_name or args.run)
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics = {"run_id": args.run, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "git_commit": git_commit(),
               "device": str(clf.device), "torch": torch.__version__, "temperature": T, "temperature_source": t_src,
               "preprocessing": clf.card["preprocessing"]["name"], "tta": False, "splits": {}}
    stats = {}
    for split in [s for s in args.splits.split(",") if s]:
        df = read_split(split, __file__)
        t0 = time.time()
        z = run_logits(clf, df.abs_path, args.batch, args.workers)
        np.savez_compressed(out_dir / f"logits_{split}.npz", logits=z, path_rel=df.path_rel.to_numpy())
        Q, names = canonical_probs(softmax(z / T), canon_of_head)
        energy = -T * np.log(np.exp((z / T) - (z / T).max(1, keepdims=True)).sum(1)) - z.max(1)
        msp = Q[:, :-1].max(1) if names[-1] == OOT else Q.max(1)
        stats[split] = {"msp": msp, "neg_energy": -energy}
        if "canonical_label" in df.columns:
            m = labelled_metrics(Q, names, df.canonical_label.tolist(), out_dir, split)
            if "domain" in df.columns:
                m["n_by_source"] = df.source.value_counts().to_dict()
        else:
            pred = np.array(names)[Q.argmax(1)]
            vc = __import__("pandas").Series(pred).value_counts()
            m = {"n": int(len(df)), "kind": "non-plant images (closed-set behaviour)",
                 "top_predicted_labels": {k: int(v) for k, v in vc.head(10).items()},
                 "msp_mean": float(msp.mean()), "msp_median": float(np.median(msp)),
                 "frac_msp_ge_0.5": float((msp >= 0.5).mean()), "frac_msp_ge_0.8": float((msp >= 0.8).mean()),
                 "frac_msp_ge_0.9": float((msp >= 0.9).mean()),
                 "by_category": {c: {"n": int((df.category == c).sum()),
                                     "frac_msp_ge_0.8": float((msp[(df.category == c).to_numpy()] >= 0.8).mean())}
                                 for c in sorted(df.category.unique())}}
        m["seconds"] = round(time.time() - t0, 1)
        metrics["splits"][split] = m
        print(f"[evaluate] {args.run} {split}: n={m['n']} " +
              (f"acc={m['accuracy']:.4f} macroF1={m['macro_f1']:.4f} ECE={m['ece_15']:.4f}" if "accuracy" in m
               else f"msp>=0.8: {m['frac_msp_ge_0.8']:.3f}"))

    if "test" in stats and "ood_test" in stats:
        sep = {}
        for k in ("msp", "neg_energy"):
            pos, neg = stats["test"][k], stats["ood_test"][k]
            f, thr = fpr_at_tpr(pos, neg)
            sep[k] = {"auroc_test_vs_ood": auroc(pos, neg), "fpr_at_95tpr": f, "threshold_at_95tpr": thr}
        metrics["ood_separability"] = sep
    if args.latency:
        df = read_split("test", __file__)
        metrics["latency_cpu"] = latency_cpu(card_path, df.abs_path.tolist(), args.latency)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=1, default=float), encoding="utf-8")
    write_summary(metrics, out_dir / "summary.md", clf.card)
    print(f"[evaluate] wrote {out_dir / 'metrics.json'}")


def write_summary(m, path, card):
    L = [f"# Evaluation summary: {m['run_id']} (generated by disease_model/scripts/evaluate.py)\n",
         f"- {m['created']} | git `{m['git_commit']}` | device {m['device']} | torch {m['torch']} | "
         f"temperature {m['temperature']} ({m['temperature_source']}) | preprocessing {m['preprocessing']} | TTA off"]
    if card.get("evaluation_caveat"):
        L.append(f"- **Caveat:** {card['evaluation_caveat']}")
    L.append("\n| split | n | accuracy | balanced acc | macro F1 | weighted F1 | top-3 | macro OvR AUC | ECE(15) | NLL | Brier |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for s, r in m["splits"].items():
        if "accuracy" in r:
            L.append(f"| {s} | {r['n']} | {r['accuracy']:.4f} | {r['balanced_accuracy']:.4f} | {r['macro_f1']:.4f} | "
                     f"{r['weighted_f1']:.4f} | {r['top3_accuracy']:.4f} | {r['macro_ovr_roc_auc']:.4f} | "
                     f"{r['ece_15']:.4f} | {r['nll']:.4f} | {r['brier']:.4f} |")
    for s, r in m["splits"].items():
        if "accuracy" in r:
            L.append(f"\n**{s}: classes with F1 < 0.80 ({len(r['weak_classes_f1_below_0.80'])}):** "
                     + (", ".join(r["weak_classes_f1_below_0.80"]) or "none")
                     + (f" | predictions outside taxonomy (rice/cassava heads): {r['predicted_out_of_taxonomy']}"
                        if r.get("predicted_out_of_taxonomy") else ""))
    if "ood_test" in m["splits"]:
        r = m["splits"]["ood_test"]
        L.append(f"\n**ood_test ({r['n']} non-plant images, closed-set):** MSP ≥ 0.5: {r['frac_msp_ge_0.5']:.3f}, "
                 f"≥ 0.8: {r['frac_msp_ge_0.8']:.3f}, ≥ 0.9: {r['frac_msp_ge_0.9']:.3f}; most frequent labels: "
                 + ", ".join(f"{k} ({v})" for k, v in list(r["top_predicted_labels"].items())[:5]))
    if "ood_separability" in m:
        for k, v in m["ood_separability"].items():
            L.append(f"- test vs ood_test by {k}: AUROC {v['auroc_test_vs_ood']:.4f}, FPR@95%TPR {v['fpr_at_95tpr']:.4f}")
    if "latency_cpu" in m:
        lt = m["latency_cpu"]
        L.append(f"- CPU latency ({lt['scope']}, n={lt['n']}, {lt['threads']} threads): p50 {lt['p50_ms']:.1f} ms, p95 {lt['p95_ms']:.1f} ms")
    path.write_text("\n".join(L) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
