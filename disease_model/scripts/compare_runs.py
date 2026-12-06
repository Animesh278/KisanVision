"""
Paired bootstrap of two finished runs on a locked split, from the logits saved by evaluate.py (rebuild Phase 10).

  python disease_model/scripts/compare_runs.py --a effb0-v2 --b effb0-v3 [--split field_test] [--n-boot 10000]

Writes disease_model/reports/compare-<a>-<b>/<split>_bootstrap.json: closed-set accuracy of each run, the difference
b - a with a 95 % percentile interval, and how many images only one of them gets right. It reads the label column of
the locked split (allowed in data_prep/common.py) only to score predictions that already exist; it trains nothing and
chooses no threshold.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import read_split  # noqa: E402
from disease_model.scripts.evaluate import REGISTRY, REPORTS  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True)
    ap.add_argument("--b", required=True)
    ap.add_argument("--split", default="field_test")
    ap.add_argument("--n-boot", type=int, default=10000)
    ap.add_argument("--seed", type=int, default=0)
    args = ap.parse_args()
    lab = read_split(args.split, __file__).set_index("path_rel")["canonical_label"]
    correct = {}
    for run in (args.a, args.b):
        z = np.load(REPORTS / run / f"logits_{args.split}.npz", allow_pickle=True)
        classes = json.loads((REGISTRY / run / "model_card.json").read_text(encoding="utf-8"))["classes"]
        pred = np.array(classes)[z["logits"].argmax(1)]
        paths = list(z["path_rel"])
        correct[run] = dict(zip(paths, pred == lab.loc[paths].to_numpy()))
    keys = sorted(correct[args.a])
    a = np.array([correct[args.a][k] for k in keys]); b = np.array([correct[args.b][k] for k in keys])
    idx = np.random.default_rng(args.seed).integers(0, len(keys), size=(args.n_boot, len(keys)))
    diff = b[idx].mean(1) - a[idx].mean(1)
    out = {"split": args.split, "a": args.a, "b": args.b, "n_boot": args.n_boot, "seed": args.seed, "n": len(keys),
           f"acc_{args.a}": float(a.mean()), f"acc_{args.b}": float(b.mean()), "diff": float(b.mean() - a.mean()),
           "ci95": [float(np.percentile(diff, 2.5)), float(np.percentile(diff, 97.5))],
           "p_diff_le_0": float((diff <= 0).mean()),
           "b_right_a_wrong": int((b & ~a).sum()), "a_right_b_wrong": int((a & ~b).sum())}
    d = REPORTS / f"compare-{args.a}-{args.b}"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{args.split}_bootstrap.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
