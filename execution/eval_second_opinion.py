"""
Measure the AI second opinion (smart_system/rag/second_opinion.py) on real photos of problems the trained model does
not know: the locked unseen set (disease_model/splits/unseen_test.csv, EVALUATION.md §6b).

  python execution/eval_second_opinion.py                  run (resumable) and write the report
  python execution/eval_second_opinion.py --per-class 5    photos per class (default 5)
  python execution/eval_second_opinion.py --dry-run        pick the photos and show them, no Gemini call

How the photos are picked (fixed before any Gemini call):
- For each of the 10 classes of unseen_test.csv, rows are shuffled with seed 42 and run through the served vision
  pipeline with no crop stated (like a photo uploaded from the web). The first --per-class photos whose decision is
  UNCERTAIN, OUT_OF_SCOPE or NOT_PLANT are used: only those get a second opinion in the app.
- Each photo is sent through the same function the API uses (second_opinion.second_opinion, GeminiClient from
  .env settings, reply cache and model fall-over included), so a rerun after a quota stop costs nothing for photos
  already answered.

How the answers are scored (keyword rules below, written before the run, not tuned afterwards):
- crop_correct: Gemini's crop contains one of the class's crop words.
- condition_correct: Gemini's condition contains one of the class's condition words.
- in_alternatives: the right condition is in condition OR other_possibilities.
- Photos whose call failed (quota, timeout) are listed as unavailable and are NOT counted as wrong.

Writes reports/second_opinion_eval_<date>.json (every photo, Gemini's answer, model used) and prints a table.
Needs KV_DATA_ROOT (the unseen images) and GEMINI_API_KEY. Uses Gemini quota: one call per photo not yet cached.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import sys
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

SEED = 42
# class (source folder name) -> (crop words, condition words). Lower-case substring match on Gemini's text.
RULES = {
    "Alternaria":            (["apple"], ["alternaria"]),
    "Apple_Mosaic":          (["apple"], ["mosaic"]),
    "Healthy":               (["apple"], ["healthy", "no disease", "no visible disease"]),
    "PowderyMildew":         (["tomato"], ["powdery mildew"]),
    "Miner":                 (["tomato"], ["miner"]),
    "WhiteFly":              (["tomato"], ["whitefly", "white fly"]),
    "BacterialSpot":         (["tomato"], ["bacterial spot"]),
    "Bacterial_leaf_blight": (["rice", "paddy"], ["bacterial leaf blight", "bacterial blight"]),
    "Brown_spot":            (["rice", "paddy"], ["brown spot"]),
    "Leaf_smut":             (["rice", "paddy"], ["smut"]),
}


def has(text: str | None, words: list[str]) -> bool:
    t = (text or "").lower()
    return any(w in t for w in words)


def pick(pipeline, rows: list[dict], per_class: int, data_root: Path) -> list[dict]:
    """The first per_class photos of each class, in seeded order, that the served model does not answer."""
    from smart_system.rag.second_opinion import TRIGGER_DECISIONS
    from smart_system.vision.pipeline import decode_image
    by_class = defaultdict(list)
    for r in rows:
        by_class[r["original_label"]].append(r)
    chosen = []
    for cls in RULES:
        cand = sorted(by_class[cls], key=lambda r: r["path_rel"])
        random.Random(SEED).shuffle(cand)
        got, tried = 0, 0
        for r in cand:
            if got == per_class:
                break
            tried += 1
            im = decode_image((data_root / r["path_rel"]).read_bytes())
            out = pipeline.analyze_image(im, None, False)
            if out["decision"] in TRIGGER_DECISIONS:
                top = out["top_k"][0] if out["top_k"] else None
                chosen.append({"class": cls, "group": r["group"], "path_rel": r["path_rel"], "sha256": r["sha256"],
                               "decision": out["decision"], "reasons": out["reasons"],
                               "model_top1": top["label"] if top else None,
                               "model_top1_p": round(top["probability"], 4) if top else None, "_image": im})
                got += 1
        print(f"[pick] {cls:22s} {got}/{per_class} after {tried} photos")
    return chosen


def score(row: dict, op: dict) -> dict:
    crops, conds = RULES[row["class"]]
    alts = " | ".join(op.get("other_possibilities") or [])
    return {"crop_correct": has(op.get("crop"), crops), "condition_correct": has(op.get("condition"), conds),
            "in_alternatives": has(op.get("condition"), conds) or has(alts, conds)}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-class", type=int, default=5)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", type=Path, default=REPO / "reports" / f"second_opinion_eval_{dt.date.today()}.json")
    args = ap.parse_args()

    from ai_api.main import default_genai_factory, default_pipeline_factory
    from ai_api.settings import get_settings
    from smart_system.rag import second_opinion as so
    import csv

    data_root = Path(os.environ.get("KV_DATA_ROOT", ""))
    if not (data_root / "unseen").is_dir():
        print("KV_DATA_ROOT must point at the data folder that holds unseen/ (the locked unseen set).")
        return 1
    settings = get_settings()
    pipeline = default_pipeline_factory(settings)
    with open(REPO / "disease_model" / "splits" / "unseen_test.csv", encoding="utf-8", newline="") as f:
        rows = list(csv.DictReader(f))
    chosen = pick(pipeline, rows, args.per_class, data_root)
    if args.dry_run:
        for c in chosen:
            print(f"  {c['class']:22s} {c['decision']:13s} {c['model_top1']} {c['model_top1_p']}  {c['path_rel']}")
        return 0
    client = default_genai_factory(settings)
    if client is None:
        print("Gemini is not configured (GEMINI_API_KEY empty or KV_GENAI=false); nothing to measure.")
        return 1

    results = []
    for i, c in enumerate(chosen, 1):
        im = c.pop("_image")
        op, status = so.second_opinion(client, c["decision"], im, {"stated_crop": None, "symptoms": None})
        rec = {**c, "status": status["status"], "gemini_model": status.get("model"), "cached": status.get("cached"),
               "reason": status.get("reason")}
        if op:
            rec["opinion"] = {k: op.get(k) for k in ("is_plant_leaf", "crop", "condition", "confidence",
                                                     "other_possibilities", "visible_signs", "next_steps",
                                                     "removed_sentences")}
            rec.update(score(c, op))
        results.append(rec)
        o = rec.get("opinion") or {}
        print(f"[{i:2d}/{len(chosen)}] {c['class']:22s} {rec['status']:8s} {o.get('crop')!s:12.12s} "
              f"{o.get('condition')!s:34.34s} {o.get('confidence')!s:6s} "
              f"crop={rec.get('crop_correct')} cond={rec.get('condition_correct')}")

    table = []
    for cls in RULES:
        rs = [r for r in results if r["class"] == cls]
        ok = [r for r in rs if r["status"] == "ok"]
        n = len(ok)
        table.append({"class": cls, "group": rs[0]["group"] if rs else None, "picked": len(rs), "answered": n,
                      "crop_correct": sum(r["crop_correct"] for r in ok),
                      "condition_correct": sum(r["condition_correct"] for r in ok),
                      "in_alternatives": sum(r["in_alternatives"] for r in ok),
                      "high_confidence_wrong": sum(1 for r in ok if r["opinion"]["confidence"] == "high"
                                                   and not r["condition_correct"])})
    ok_all = [r for r in results if r["status"] == "ok"]
    total = {k: sum(t[k] for t in table) for k in ("picked", "answered", "crop_correct", "condition_correct",
                                                   "in_alternatives", "high_confidence_wrong")}
    report = {"created": dt.datetime.now().isoformat(timespec="seconds"), "seed": SEED, "per_class": args.per_class,
              "set": "disease_model/splits/unseen_test.csv (locked, EVALUATION.md 6b)", "stated_crop": None,
              "prompt_version": so.PROMPT_VERSION, "rules": RULES,
              "gemini_models_used": sorted({r["gemini_model"] for r in ok_all if r["gemini_model"]}),
              "model_versions": pipeline.versions, "by_class": table, "total": total, "photos": results}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    print(f"\n{'class':22s} answered crop  condition  in_alternatives  high_conf_wrong")
    for t in table + [{"class": "TOTAL", **total}]:
        print(f"{t['class']:22s} {t['answered']:2d}/{t['picked']:<2d}   {t['crop_correct']:3d}  {t['condition_correct']:6d}"
              f"  {t['in_alternatives']:10d}  {t['high_confidence_wrong']:10d}")
    print(f"wrote {args.out.relative_to(REPO)}")
    return 0 if total["answered"] == total["picked"] else 2


if __name__ == "__main__":
    sys.exit(main())
