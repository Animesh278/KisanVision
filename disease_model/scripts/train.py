"""
Config-driven classifier training (rebuild Phase 3). Reads ONLY the `train` and `val` manifests.

  D:/KisanVisionEnv/venv_cuda/Scripts/python.exe disease_model/scripts/train.py --config disease_model/configs/train_effb0.yaml
  options: --batch-size 32 | --max-epochs N | --max-steps N (timed trial) | --smoke (CPU, 2 classes, 50 images, 1 epoch)

Recipe (config): ImageNet EfficientNet-B0; head-only epochs, then all layers with AdamW (separate backbone/head LR),
linear warm-up + cosine, label smoothing, AMP on GPU, WeightedRandomSampler (1/sqrt(class count)),
early stopping on val macro-F1. Eval transform = smart_system.vision.preprocessing (written into the model card).

Optional config keys (effb0-v3, rebuild Phase 10; absent = the effb0-v2 behaviour):
  data.field_fraction: F     -> the sampler draws field-domain images with total probability F (lab 1-F); inside a
                                domain each image still gets weight 1/sqrt(its class count in that domain)
  data.augment: v2 | v3      -> smart_system.vision.preprocessing.train_transform(variant)
  schedule.early_stopping_metric: val_macro_f1 | val_domain_mean_macro_f1 (mean of lab and field val macro-F1)

Outputs: disease_model/models/registry/<run_id>/{model.pth, model_card.json, history.csv, train_log.txt}
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
import platform
import random
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import (  # noqa: E402
    CONFIG_DIR, REPO_ROOT, SPLITS_DIR, git_commit, load_yaml, read_split, sha256_file)
from smart_system.vision.preprocessing import EVAL_SPEC, eval_transform, load_rgb, train_transform  # noqa: E402

REGISTRY = REPO_ROOT / "disease_model" / "models" / "registry"


class DS:
    def __init__(self, paths, targets, tf):
        self.paths, self.targets, self.tf = list(paths), list(targets), tf

    def __len__(self):
        return len(self.paths)

    def __getitem__(self, i):
        return self.tf(load_rgb(self.paths[i])), self.targets[i]


def sampler_weights(tr, field_fraction=None):
    """Per-sample weights. Without field_fraction: 1/sqrt(class count) (effb0-v2). With it: 1/sqrt(class count within
    the domain), each domain's weights normalised so the field domain gets total probability field_fraction."""
    if field_fraction is None:
        counts = tr.canonical_label.value_counts()
        return tr.canonical_label.map(lambda c: 1.0 / math.sqrt(counts[c])).to_numpy()
    assert 0.0 < field_fraction < 1.0, field_fraction
    w = np.zeros(len(tr))
    for dom, share in (("field", field_fraction), ("lab", 1.0 - field_fraction)):
        m = (tr.domain == dom).to_numpy()
        assert m.any(), f"no {dom} rows in the training split"
        counts = tr.canonical_label[m].value_counts()
        wd = tr.canonical_label[m].map(lambda c: 1.0 / math.sqrt(counts[c])).to_numpy()
        w[m] = share * wd / wd.sum()
    return w


def seed_all(s):
    import torch
    random.seed(s); np.random.seed(s); torch.manual_seed(s); torch.cuda.manual_seed_all(s)


def build(cfg, num_classes):
    import torch.nn as nn
    from torchvision import models
    m = models.efficientnet_b0(weights=getattr(models.EfficientNet_B0_Weights, cfg["pretrained"]))
    m.classifier = nn.Sequential(nn.Dropout(cfg["head_dropout"]), nn.Linear(m.classifier[1].in_features, num_classes))
    return m


def evaluate(model, loader, device, amp):
    import torch
    from sklearn.metrics import f1_score
    model.eval()
    ys, ps, loss_sum, n = [], [], 0.0, 0
    ce = torch.nn.CrossEntropyLoss(reduction="sum")
    with torch.no_grad():
        for x, y in loader:
            x, y = x.to(device, non_blocking=True), y.to(device)
            with torch.autocast(device.type, enabled=amp):
                z = model(x)
            loss_sum += float(ce(z.float(), y)); n += len(y)
            ys.append(y.cpu().numpy()); ps.append(z.argmax(1).cpu().numpy())
    y, p = np.concatenate(ys), np.concatenate(ps)
    return {"loss": loss_sum / n, "acc": float((y == p).mean()),
            "macro_f1": float(f1_score(y, p, average="macro", labels=sorted(set(y)), zero_division=0))}, y, p


def main():
    import torch
    from torch.utils.data import DataLoader, WeightedRandomSampler

    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(CONFIG_DIR / "train_effb0.yaml"))
    ap.add_argument("--batch-size", type=int)
    ap.add_argument("--workers", type=int, help="DataLoader workers (each Windows worker is a full process; 8 ran out of commit memory here)")
    ap.add_argument("--max-epochs", type=int)
    ap.add_argument("--max-steps", type=int, help="stop after N optimisation steps (timed trial)")
    ap.add_argument("--head-only-epochs", type=int, help="override (0 = time the full fine-tune in a trial)")
    ap.add_argument("--smoke", action="store_true")
    ap.add_argument("--exclude-classes", default="", help="comma list held out of train AND val (open-set experiment)")
    ap.add_argument("--run-id")
    ap.add_argument("--resume", action="store_true", help="continue <run-id> from its last.pt (saved after every epoch)")
    args = ap.parse_args()
    cfg = load_yaml(Path(args.config))
    d, o, s = cfg["data"], cfg["optim"], cfg["schedule"]
    if args.batch_size:
        d["batch_size"] = args.batch_size
    if args.workers is not None:
        d["num_workers"] = args.workers
    if args.head_only_epochs is not None:
        o["head_only_epochs"] = args.head_only_epochs
    if args.max_epochs:
        s["max_epochs"] = args.max_epochs
    seed_all(cfg["seed"])

    tr, va = read_split(d["train_split"], __file__), read_split(d["val_split"], __file__)
    held_out = sorted(c for c in args.exclude_classes.split(",") if c)
    if held_out:
        unknown = set(held_out) - set(tr.canonical_label)
        assert not unknown, f"unknown classes to hold out: {unknown}"
        tr, va = tr[~tr.canonical_label.isin(held_out)], va[~va.canonical_label.isin(held_out)]
    classes = sorted(set(tr.canonical_label))
    if args.smoke:
        classes = classes[:2]
        tr = tr[tr.canonical_label.isin(classes)].groupby("canonical_label").head(25)
        va = va[va.canonical_label.isin(classes)].groupby("canonical_label").head(25)
        s.update(max_epochs=args.max_epochs or 1); o.update(head_only_epochs=0); d.update(num_workers=0, batch_size=8)
    missing = set(va.canonical_label) - set(classes)
    assert not missing, f"val labels absent from train: {missing}"
    cidx = {c: i for i, c in enumerate(classes)}

    device = torch.device("cuda" if torch.cuda.is_available() and not args.smoke else "cpu")
    amp = bool(o["amp"]) and device.type == "cuda"
    run_id = args.run_id or (f"{cfg['run_prefix']}-{time.strftime('%Y%m%d-%H%M')}" + ("-smoke" if args.smoke else "")
                             + ("-trial" if args.max_steps else ""))
    out = REGISTRY / run_id
    out.mkdir(parents=True, exist_ok=True)
    if not args.resume and (out / "last.pt").exists():
        sys.exit(f"{out} already has last.pt; use --resume or a new --run-id")
    log_f = open(out / "train_log.txt", "a", encoding="utf-8")

    def log(msg):
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        print(line, flush=True); log_f.write(line + "\n"); log_f.flush()

    w = sampler_weights(tr, d.get("field_fraction"))
    sampler = WeightedRandomSampler(torch.tensor(w, dtype=torch.double), num_samples=len(tr), replacement=True,
                                    generator=torch.Generator().manual_seed(cfg["seed"]))
    augment = d.get("augment", "v2")
    metric = s.get("early_stopping_metric", "val_macro_f1")
    assert metric in ("val_macro_f1", "val_domain_mean_macro_f1"), metric
    tl = DataLoader(DS(tr.abs_path, tr.canonical_label.map(cidx), train_transform(augment)), batch_size=d["batch_size"],
                    sampler=sampler, num_workers=d["num_workers"], pin_memory=device.type == "cuda",
                    persistent_workers=False, drop_last=True)
    vl = DataLoader(DS(va.abs_path, va.canonical_label.map(cidx), eval_transform()), batch_size=d["batch_size"] * 2,
                    num_workers=d["num_workers"], pin_memory=device.type == "cuda", persistent_workers=False)
    field_mask = (va.domain == "field").to_numpy()

    model = build(cfg, len(classes)).to(device)
    head = list(model.classifier.parameters())
    backbone = [p for n, p in model.named_parameters() if not n.startswith("classifier")]
    crit = torch.nn.CrossEntropyLoss(label_smoothing=o["label_smoothing"])
    scaler = torch.amp.GradScaler(device.type, enabled=amp)
    steps_per_epoch = len(tl)
    ft_epochs = max(1, s["max_epochs"] - o["head_only_epochs"])
    warm, total = o["warmup_epochs"] * steps_per_epoch, ft_epochs * steps_per_epoch

    log(f"run {run_id} | device {device} ({torch.cuda.get_device_name(0) if device.type == 'cuda' else platform.processor()}) "
        f"| torch {torch.__version__} | train {len(tr):,} val {len(va):,} classes {len(classes)} | batch {d['batch_size']} "
        f"| steps/epoch {steps_per_epoch} | amp {amp} | field_fraction {d.get('field_fraction')} | augment {augment} "
        f"| select {metric}")

    history, best, best_ep, bad, step, t_start = [], -1.0, -1, 0, 0, time.time()
    stop, start, ck = False, 0, None
    if args.resume:
        ck = torch.load(out / "last.pt", map_location=device, weights_only=False)
        model.load_state_dict(ck["model"])
        scaler.load_state_dict(ck["scaler"])
        history, best, best_ep, bad, step = ck["history"], ck["best"], ck["best_ep"], ck["bad"], ck["step"]
        start = ck["epoch"] + 1
        torch.set_rng_state(ck["torch_rng"]); np.random.set_state(ck["np_rng"]); random.setstate(ck["py_rng"])
        if device.type == "cuda":
            torch.cuda.set_rng_state_all([t.cpu() for t in ck["cuda_rng"]])
        sampler.generator.set_state(ck["sampler_rng"])
        log(f"resumed from epoch {ck['epoch']} (best {best:.4f} at epoch {best_ep}, step {step})")
    for epoch in range(start, s["max_epochs"]):
        head_only = epoch < o["head_only_epochs"]
        if epoch == start or epoch == o["head_only_epochs"]:
            for p in backbone:
                p.requires_grad = not head_only
            groups = [{"params": head, "lr": o["head_only_lr"] if head_only else o["head_lr"]}]
            if not head_only:
                groups.insert(0, {"params": backbone, "lr": o["backbone_lr"]})
            opt = torch.optim.AdamW(groups, weight_decay=o["weight_decay"])
            base_lrs = [g["lr"] for g in opt.param_groups]
            ft_step = max(0, epoch - o["head_only_epochs"]) * steps_per_epoch
            if ck is not None and epoch == start and epoch != o["head_only_epochs"]:
                opt.load_state_dict(ck["opt"])     # same phase as the checkpoint: continue its optimiser state
        model.train()
        t0, run_loss, seen = time.time(), 0.0, 0
        for x, y in tl:
            if not head_only:   # warm-up then cosine over the fine-tune phase
                f = (ft_step + 1) / max(1, warm) if ft_step < warm else \
                    0.5 * (1 + math.cos(math.pi * (ft_step - warm) / max(1, total - warm)))
                for g, b in zip(opt.param_groups, base_lrs):
                    g["lr"] = b * f
                ft_step += 1
            x, y = x.to(device, non_blocking=True), y.to(device, non_blocking=True)
            opt.zero_grad(set_to_none=True)
            with torch.autocast(device.type, enabled=amp):
                loss = crit(model(x), y)
            scaler.scale(loss).backward(); scaler.step(opt); scaler.update()
            run_loss += float(loss.detach()) * len(y); seen += len(y); step += 1
            if step % 100 == 0:
                log(f"epoch {epoch} step {step} loss {run_loss / seen:.4f} {seen / (time.time() - t0):.0f} img/s")
            if args.max_steps and step >= args.max_steps:
                stop = True
                break
        train_time = time.time() - t0
        vm, yv, pv = evaluate(model, vl, device, amp)
        from sklearn.metrics import f1_score
        fm = field_mask[: len(yv)]
        field_f1 = float(f1_score(yv[fm], pv[fm], average="macro", labels=sorted(set(yv[fm])), zero_division=0)) if fm.any() else None
        lab_f1 = float(f1_score(yv[~fm], pv[~fm], average="macro", labels=sorted(set(yv[~fm])), zero_division=0)) if (~fm).any() else None
        score = vm["macro_f1"] if metric == "val_macro_f1" else (lab_f1 + field_f1) / 2
        rec = {"epoch": epoch, "phase": "head_only" if head_only else "full", "train_loss": run_loss / max(seen, 1),
               "val_loss": vm["loss"], "val_acc": vm["acc"], "val_macro_f1": vm["macro_f1"], "val_field_macro_f1": field_f1,
               "val_lab_macro_f1": lab_f1, "selection_score": score,
               "lr_head": opt.param_groups[-1]["lr"], "train_seconds": round(train_time, 1),
               "val_seconds": round(time.time() - t0 - train_time, 1), "images": seen}
        history.append(rec)
        log(json.dumps(rec))
        if score > best:
            best, best_ep, bad = score, epoch, 0
            torch.save(model.state_dict(), out / "model.pth")
        else:
            bad += 1
        torch.save({"epoch": epoch, "model": model.state_dict(), "opt": opt.state_dict(), "scaler": scaler.state_dict(),
                    "history": history, "best": best, "best_ep": best_ep, "bad": bad, "step": step,
                    "torch_rng": torch.get_rng_state(), "np_rng": np.random.get_state(), "py_rng": random.getstate(),
                    "cuda_rng": torch.cuda.get_rng_state_all() if device.type == "cuda" else [],
                    "sampler_rng": sampler.generator.get_state()}, out / "last.pt")
        if stop or (not head_only and bad >= s["patience"]):
            if not stop:
                log(f"early stop at epoch {epoch} (best {best:.4f} at epoch {best_ep})")
            break

    with open(out / "history.csv", "w", newline="", encoding="utf-8") as f:
        wr = csv.DictWriter(f, fieldnames=list(history[0].keys()))
        wr.writeheader(); wr.writerows(history)
    card = {
        "run_id": run_id, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "git_commit": git_commit(),
        "arch": cfg["arch"], "head": {"type": "Sequential(Dropout, Linear)", "dropout": cfg["head_dropout"], "in_features": 1280},
        "classes": classes, "canonical_classes": classes, "held_out_classes": held_out,
        "weights": {"path": f"disease_model/models/registry/{run_id}/model.pth", "sha256": sha256_file(out / "model.pth")},
        "preprocessing": EVAL_SPEC, "train_augmentation": [type(t).__name__ for t in train_transform(augment).transforms],
        "augment_variant": augment, "sampler_field_fraction": d.get("field_fraction"), "selection_metric": metric,
        "config": cfg, "config_file": os.path.relpath(args.config, REPO_ROOT),
        "data": {"train_rows": len(tr), "val_rows": len(va), "split_manifest_sha256":
                 json.loads((SPLITS_DIR / "split_meta.json").read_text())["split_manifest_sha256"],
                 "smoke_subset": bool(args.smoke)},
        "training": {"epochs_run": len(history), "best_epoch": best_ep, "best_selection_score": best,
                     "best_val_macro_f1": history[best_ep - history[0]["epoch"]]["val_macro_f1"] if best_ep >= 0 else None,
                     "stopped_by_max_steps": bool(stop), "wall_seconds": round(time.time() - t_start, 1)},
        "environment": {"python": platform.python_version(), "torch": torch.__version__,
                        "cuda": torch.version.cuda, "device": str(device),
                        "gpu": torch.cuda.get_device_name(0) if device.type == "cuda" else None,
                        "os": platform.platform()},
    }
    (out / "model_card.json").write_text(json.dumps(card, indent=2), encoding="utf-8")
    log(f"done: best {metric} {best:.4f} at epoch {best_ep}; card {out / 'model_card.json'}")


if __name__ == "__main__":
    main()
