"""
Temperature scaling (rebuild Phase 3). Fits one scalar T on the `calib` split ONLY (never test).

  python disease_model/scripts/calibrate.py --run <run_id> [--device cuda] [--workers 3]

NLL is minimised on canonical-class probabilities (softmax(z/T) summed per canonical class with the card's
`canonical_classes`), so it also works for baseline-v1, whose heads include out-of-taxonomy classes.
Writes registry/<run>/calibration.json with T and calib ECE(15)/NLL/Brier before and after.
Test-split metrics with this T come from: evaluate.py --run <run> --calibrated --out-name <run>-calibrated
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import git_commit, read_split  # noqa: E402
from disease_model.scripts.evaluate import OOT, REGISTRY, ece_and_bins, run_logits  # noqa: E402
from smart_system.vision.classifier import load_classifier  # noqa: E402


def head_to_canon_matrix(canon_of_head):
    labels = sorted({c for c in canon_of_head if c is not None})
    names = labels + ([OOT] if any(c is None for c in canon_of_head) else [])
    idx = {c: k for k, c in enumerate(names)}
    M = np.zeros((len(canon_of_head), len(names)))
    for h, c in enumerate(canon_of_head):
        M[h, idx[c if c is not None else OOT]] = 1.0
    return M, names


def metrics(z, y, M, T):
    zt = z / T
    zt = zt - zt.max(1, keepdims=True)
    p = np.exp(zt) / np.exp(zt).sum(1, keepdims=True)
    Q = p @ M
    pred = Q.argmax(1)
    ece, _ = ece_and_bins(Q.max(1), (pred == y).astype(float))
    oh = np.zeros_like(Q); oh[np.arange(len(y)), y] = 1
    return {"ece_15": ece, "nll": float(-np.mean(np.log(np.clip(Q[np.arange(len(y)), y], 1e-12, 1)))),
            "brier": float(np.mean(((Q - oh) ** 2).sum(1))), "accuracy": float((pred == y).mean())}


def fit_temperature(z, y, M, w=None):
    """Minimise the (optionally sample-weighted) NLL over log T."""
    import torch
    zt, yt, Mt = torch.tensor(z, dtype=torch.float64), torch.tensor(y), torch.tensor(M)
    wt = torch.ones(len(y), dtype=torch.float64) if w is None else torch.tensor(w, dtype=torch.float64)
    wt = wt / wt.sum()
    log_t = torch.zeros(1, dtype=torch.float64, requires_grad=True)
    opt = torch.optim.LBFGS([log_t], lr=0.1, max_iter=200, line_search_fn="strong_wolfe")

    def closure():
        opt.zero_grad()
        q = torch.softmax(zt / log_t.exp(), 1) @ Mt
        loss = -(wt * torch.log(q[torch.arange(len(yt)), yt].clamp_min(1e-12))).sum()
        loss.backward()
        return loss
    opt.step(closure)
    return float(log_t.exp().item())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--run", required=True)
    ap.add_argument("--device", default=None)
    ap.add_argument("--batch", type=int, default=64)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--weighting", choices=["auto", "none_T1", "uniform", "domain_balanced"], default="auto")
    args = ap.parse_args()
    card_path = REGISTRY / args.run / "model_card.json"
    clf = load_classifier(card_path, device=args.device)
    M, names = head_to_canon_matrix(clf.card.get("canonical_classes", clf.classes))
    df = read_split("calib", __file__)
    idx = {c: k for k, c in enumerate(names)}
    y = np.array([idx[c] for c in df.canonical_label])
    t0 = time.time()
    z = run_logits(clf, df.abs_path, args.batch, args.workers)
    dom = df.domain.to_numpy()
    counts = {d: int((dom == d).sum()) for d in sorted(set(dom))}
    weightings = {"uniform": None,   # plus the identity (T = 1) as a candidate below
                  "domain_balanced": np.array([1.0 / counts[d] for d in dom])}   # each domain gets equal total weight
    cands = {}
    for name, w in [("none_T1", "identity")] + list(weightings.items()):
        T = 1.0 if isinstance(w, str) else fit_temperature(z, y, M, w)
        per = {d: metrics(z[dom == d], y[dom == d], M, T) for d in counts}
        cands[name] = {"temperature": T, "calib_all": metrics(z, y, M, T), "calib_by_domain": per,
                       "worst_domain_ece": max(v["ece_15"] for v in per.values())}
    # selection rule (calib only): lower worst-domain ECE; serving sees field photos, calib is mostly lab
    chosen = min(cands, key=lambda k: cands[k]["worst_domain_ece"]) if args.weighting == "auto" else args.weighting
    T = cands[chosen]["temperature"]
    before, after = metrics(z, y, M, 1.0), metrics(z, y, M, T)
    out = {"run_id": args.run, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "git_commit": git_commit(),
           "method": "temperature scaling, LBFGS on log T, (weighted) NLL of canonical-class probabilities",
           "fit_split": "calib", "n": int(len(y)), "domain_counts": counts, "weighting": chosen,
           "selection_rule": "lowest worst-domain ECE(15) on calib" if args.weighting == "auto" else "--weighting",
           "temperature": T, "calib_before_T1": before,
           "calib_before_T1_by_domain": {d: metrics(z[dom == d], y[dom == d], M, 1.0) for d in counts},
           "calib_after": after, "candidates": cands, "seconds": round(time.time() - t0, 1),
           "caveat": clf.card.get("evaluation_caveat")}
    (REGISTRY / args.run / "calibration.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    for k, c in cands.items():
        print(f"[calibrate] candidate {k}: T={c['temperature']:.4f} calib ECE by domain " +
              ", ".join(f"{d} {v['ece_15']:.4f}" for d, v in c["calib_by_domain"].items()))
    print(f"[calibrate] {args.run}: chosen {chosen} T={T:.4f} | calib n={len(y)} | ECE {before['ece_15']:.4f} -> {after['ece_15']:.4f} "
          f"| NLL {before['nll']:.4f} -> {after['nll']:.4f} | Brier {before['brier']:.4f} -> {after['brier']:.4f}")


if __name__ == "__main__":
    main()
