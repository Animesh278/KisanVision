"""
Phase 1 / step 3: exact + near-duplicate grouping (union-find) -> group_id per image.

  * exact: identical sha256
  * near : pHash AND dHash Hamming distance <= T against any flip/rotation variant of the other image
           (configs/dedupe.yaml). Candidate pairs from T+1 pHash bands, so no pair with pHash <= T is missed.
  * groups never cross a split later (make_splits.py), which is what prevents leakage.

Input  : $KV_DATA_ROOT/derived/manifest_canonical.parquet
Output : $KV_DATA_ROOT/derived/manifest_grouped.parquet   (adds group_id, group_size, dup_reason)
         $KV_DATA_ROOT/derived/near_pairs.parquet         (pairs up to report_pairs_up_to)
         disease_model/data_reports/dedupe_report.md
Options
  --sheets N   write N random pairs per distance bin as contact sheets to .tmp/dedupe_check/ for
               the hand-check used to choose the threshold.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import (  # noqa: E402
    CONFIG_DIR, DATA_REPORTS_DIR, REPO_ROOT, base_dir, derived_dir, git_commit, load_yaml)

VARIANTS = ("orig", "hflip", "vflip", "rot90", "rot180", "rot270")


def make_bands(threshold: int) -> list[tuple[int, int]]:
    """threshold+1 contiguous bit bands over 64 bits. Pigeonhole: two hashes within Hamming
    distance <= threshold agree exactly on at least one band, so no such pair is missed."""
    k = threshold + 1
    edges = [round(i * 64 / k) for i in range(k + 1)]
    return list(zip(edges[:-1], edges[1:]))


class UnionFind:
    def __init__(self, n):
        self.p = np.arange(n)

    def find(self, x):
        p = self.p
        root = x
        while p[root] != root:
            root = p[root]
        while p[x] != root:
            p[x], x = root, p[x]
        return root

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[max(ra, rb)] = min(ra, rb)


def hex_to_u64(series) -> np.ndarray:
    return np.array([int(h, 16) for h in series], dtype=np.uint64)


def popcount(x: np.ndarray) -> np.ndarray:
    return np.bitwise_count(x).astype(np.int16)


def band(x: np.ndarray, lo: int, hi: int) -> np.ndarray:
    return ((x >> np.uint64(lo)) & np.uint64((1 << (hi - lo)) - 1)).astype(np.int64)


def near_pairs_in_block(P: dict, D: dict, max_report: int, bands, max_pairs_chunk: int = 20_000_000):
    """Return (i, j, dp, dd) arrays (block-local indices, i < j) with max(dp, dd) <= max_report."""
    import pandas as pd
    n = len(P["orig"])
    found = {}
    idx = np.arange(n)
    for v in VARIANTS:
        for lo, hi in bands:
            ko, kv = band(P["orig"], lo, hi), band(P[v], lo, hi)
            left = pd.DataFrame({"i": idx, "k": ko})
            right = pd.DataFrame({"j": idx, "k": kv})
            # chunk the left side if the join would be huge (skewed buckets)
            cl = left.k.value_counts()
            cr = right.k.value_counts()
            est = int((cl * cr.reindex(cl.index, fill_value=0)).sum())
            nchunks = max(1, est // max_pairs_chunk + 1)
            for rows in np.array_split(np.arange(len(left)), nchunks):
                m = left.iloc[rows].merge(right, on="k")
                m = m[m.i != m.j]
                if m.empty:
                    continue
                i, j = m.i.to_numpy(), m.j.to_numpy()
                dp = popcount(P["orig"][i] ^ P[v][j])
                dd = popcount(D["orig"][i] ^ D[v][j])
                keep = np.maximum(dp, dd) <= max_report
                for a, b, x, y in zip(i[keep], j[keep], dp[keep], dd[keep]):
                    key = (a, b) if a < b else (b, a)
                    cur = found.get(key)
                    if cur is None or max(x, y) < max(cur):
                        found[key] = (int(x), int(y))
    if not found:
        return (np.array([], int),) * 2 + (np.array([], np.int16),) * 2
    keys = np.array(list(found.keys()))
    vals = np.array(list(found.values()))
    return keys[:, 0], keys[:, 1], vals[:, 0], vals[:, 1]


def write_sheets(df, pairs, n_per_bin: int, out_dir: Path, seed: int = 0):
    """Side-by-side contact sheets of random pairs per distance bin (for the hand-check)."""
    from PIL import Image, ImageDraw
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    bins = [(0, 2), (3, 4), (5, 6), (7, 8), (9, 10)]
    dist = np.maximum(pairs.dp.to_numpy(), pairs.dd.to_numpy())
    for lo, hi in bins:
        sel = pairs[(dist >= lo) & (dist <= hi)]
        if sel.empty:
            continue
        sel = sel.iloc[rng.permutation(len(sel))[:n_per_bin]]
        tile = 160
        sheet = Image.new("RGB", (tile * 2 + 10, (tile + 16) * len(sel)), "white")
        d = ImageDraw.Draw(sheet)
        for k, (_, r) in enumerate(sel.iterrows()):
            for c, row_idx in enumerate((r.a, r.b)):
                rr = df.loc[row_idx]
                try:
                    im = Image.open(base_dir(rr.base) / rr.path_rel).convert("RGB").resize((tile, tile))
                except Exception:
                    im = Image.new("RGB", (tile, tile), "red")
                sheet.paste(im, (c * (tile + 10), k * (tile + 16) + 16))
            d.text((2, k * (tile + 16) + 2), f"#{k} p={r.dp} d={r.dd} {df.loc[r.a].source[:10]}/{df.loc[r.b].source[:10]}",
                   fill="black")
        p = out_dir / f"pairs_dist_{lo:02d}-{hi:02d}.png"
        sheet.save(p)
        print(f"[dedupe] sheet {p} ({len(sel)} pairs)")


def main():
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheets", type=int, default=0)
    ap.add_argument("--reuse-pairs", action="store_true",
                    help="reuse near_pairs.parquet if the manifest fingerprint and settings match")
    args = ap.parse_args()
    cfg = load_yaml(CONFIG_DIR / "dedupe.yaml")
    T, R = int(cfg["hamming_threshold"]), int(cfg["report_pairs_up_to"])
    t0 = time.time()

    df = pd.read_parquet(derived_dir() / "manifest_canonical.parquet")
    df = df[df.decodable].reset_index(drop=True)
    n = len(df)
    uf = UnionFind(n)
    reason = np.array([""] * n, dtype=object)

    # 1) exact duplicates
    for _, idxs in df.groupby("sha256").indices.items():
        if len(idxs) > 1:
            for k in idxs[1:]:
                uf.union(idxs[0], k)
            reason[idxs] = "exact"
    reps = df.drop_duplicates("sha256").index.to_numpy()   # one row per unique file

    # 2) near duplicates on unique files, blocked by crop (non-plant sources form their own block)
    block = df.crop.fillna("__" + df.domain.astype(str))
    # Pairs searched with B bands are complete for any threshold <= B-1, so they can be reused
    # for a lower T. Fingerprint = file order/content + report range + blocking.
    fp = hashlib.sha1(("|".join(df.sha256) + f"|R={R}|block").encode()).hexdigest()
    meta_p = derived_dir() / "near_pairs.meta.json"
    meta = json.loads(meta_p.read_text()) if meta_p.exists() else {}
    reuse = (args.reuse_pairs and meta.get("fingerprint") == fp
             and int(meta.get("complete_up_to", -1)) >= T)
    all_pairs = []
    if reuse:
        print("[dedupe] reusing near_pairs.parquet (fingerprint match)")
        all_pairs.append(pd.read_parquet(derived_dir() / "near_pairs.parquet")[["a", "b", "dp", "dd", "block"]])
    for b, sub in ([] if reuse else df.loc[reps].groupby(block.loc[reps])):
        P = {v: hex_to_u64(sub[f"phash_{v}"]) for v in VARIANTS}
        D = {v: hex_to_u64(sub[f"dhash_{v}"]) for v in VARIANTS}
        i, j, dp, dd = near_pairs_in_block(P, D, R, make_bands(T))
        gi, gj = sub.index.to_numpy()[i], sub.index.to_numpy()[j]
        all_pairs.append(pd.DataFrame({"a": gi, "b": gj, "dp": dp, "dd": dd, "block": b}))
        print(f"[dedupe] block {b}: {len(sub):,} unique files, {len(i):,} pairs <= {R} ({time.time()-t0:.0f} s)")
    pairs = pd.concat(all_pairs, ignore_index=True) if all_pairs else pd.DataFrame(columns=["a", "b", "dp", "dd", "block"])
    pairs["dist"] = np.maximum(pairs.dp, pairs.dd)
    for a, b in pairs.loc[pairs.dist <= T, ["a", "b"]].itertuples(index=False):
        uf.union(a, b)
        reason[a] = reason[a] or "near"
        reason[b] = reason[b] or "near"

    # 3) PlantVillage capture id (file name after '___', e.g. 'RS_Erly.B 8389') repeated within a class.
    #    IDs are photo-level, not leaf-level (54,263 of 54,305 occur once), so this only joins repeats.
    pv = df.source == "plantvillage"
    cap = df.loc[pv, "path_rel"].str.extract(r"/[^/]*?___([^/]+)\.[A-Za-z]+$")[0]
    key = df.loc[pv, "original_label"] + "|" + cap
    n_cap = 0
    for _, idxs in pd.Series(key.index, index=key.values).groupby(level=0):
        if len(idxs) > 1:
            for k in idxs.values[1:]:
                uf.union(idxs.values[0], k)
                n_cap += 1
            reason[idxs.values] = [r or "capture_id" for r in reason[idxs.values]]
    print(f"[dedupe] capture-id unions: {n_cap}")

    roots = np.array([uf.find(k) for k in range(n)])
    # deterministic group id: hash of the smallest sha256 in the group
    first_sha = df.groupby(roots).sha256.transform("min")
    df["group_id"] = first_sha.map(lambda s: "g" + hashlib.sha1(s.encode()).hexdigest()[:12])
    df["group_size"] = df.groupby("group_id").path_rel.transform("size")
    df["dup_reason"] = reason
    df.to_parquet(derived_dir() / "manifest_grouped.parquet", index=False)
    pairs.to_parquet(derived_dir() / "near_pairs.parquet", index=False)
    if not reuse:
        meta_p.write_text(json.dumps({"fingerprint": fp, "complete_up_to": T}))

    # sensitivity: number of groups among unique files at other thresholds
    def n_groups_at(t):
        u = UnionFind(n)
        for _, idxs in df.groupby("sha256").indices.items():
            for k in idxs[1:]:
                u.union(idxs[0], k)
        for a, b in pairs.loc[pairs.dist <= t, ["a", "b"]].itertuples(index=False):
            u.union(a, b)
        return len({u.find(k) for k in range(n)})

    L = ["# Dedupe report (generated by `disease_model/data_prep/dedupe.py`)\n",
         f"- git commit: `{git_commit()}` | threshold T={T} (pHash AND dHash, any flip/rotation variant) | wall {time.time()-t0:.0f} s",
         f"- Hand-check: {cfg.get('handcheck')}\n",
         f"- Decodable files: {n:,} | unique sha256: {len(reps):,} | groups: {df.group_id.nunique():,}\n",
         f"- PlantVillage capture-id unions: {n_cap}\n",
         "## Threshold sensitivity (number of groups; exact + near rules only)\n",
         "| T | groups |", "|---|---|"]
    for t in (0, 2, 4, 6, 8, 10):
        L.append(f"| {t}{' (used)' if t == T else ''} | {n_groups_at(t):,} |")
    L.append("\n## Near pairs by distance max(pHash, dHash) (unique files only)\n")
    L.append("| distance | pairs |")
    L.append("|---|---|")
    for dval, cnt in pairs.dist.value_counts().sort_index().items():
        L.append(f"| {dval} | {cnt:,} |")
    L.append("\n## Groups spanning more than one source\n")
    span = df.groupby("group_id").source.agg(lambda s: " + ".join(sorted(set(s))))
    sp = span[span.str.contains(" + ", regex=False)].value_counts()
    if sp.empty:
        L.append("None.")
    else:
        L.append("| sources | groups |")
        L.append("|---|---|")
        for k, v in sp.items():
            L.append(f"| {k} | {v:,} |")
    L.append("\n## Unique groups per canonical label (labelled, non-derived sources)\n")
    lab = df[df.canonical_label.notna() & (df.role != "derived")]
    g = lab.groupby(["canonical_label", "source"]).agg(images=("path_rel", "size"), groups=("group_id", "nunique")).unstack(fill_value=0)
    cols = list(g.columns)
    L.append("| canonical_label | " + " | ".join(f"{a} ({b})" for a, b in cols) + " |")
    L.append("|---|" + "---|" * len(cols))
    for k, r in g.iterrows():
        L.append(f"| {k} | " + " | ".join(f"{int(x):,}" for x in r.values) + " |")
    L.append("\n## Largest groups\n")
    L.append("| group_id | size | sources | labels |")
    L.append("|---|---|---|---|")
    big = df.groupby("group_id").agg(size=("path_rel", "size"), sources=("source", lambda s: ",".join(sorted(set(s)))),
                                      labels=("canonical_label", lambda s: ",".join(sorted(set(map(str, s))))))
    for gid, r in big.sort_values("size", ascending=False).head(15).iterrows():
        L.append(f"| {gid} | {r['size']} | {r.sources} | {r.labels} |")
    (DATA_REPORTS_DIR / "dedupe_report.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    print(f"[dedupe] groups={df.group_id.nunique():,} from {n:,} files; wrote manifest_grouped.parquet and dedupe_report.md")

    if args.sheets:
        write_sheets(df, pairs, args.sheets, REPO_ROOT / ".tmp" / "dedupe_check")


if __name__ == "__main__":
    main()
