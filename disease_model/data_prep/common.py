"""
Shared helpers for the Phase 1 data pipeline (inventory -> taxonomy -> dedupe -> splits).

Path conventions
  * KV_DATA_ROOT (env var or .env): root of the raw downloads, e.g. D:\\KisanVisionData.
    Raw folders under it are NEVER modified; derived files go to KV_DATA_ROOT/derived/.
  * A source in configs/sources.yaml has `base: data_root` (default) or `base: repo`
    (paths relative to the repository, used for the legacy in-repo PlantVillage subset).
  * Manifests store `path_rel` relative to the source's base, never absolute paths.
"""
from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = REPO_ROOT / "disease_model" / "configs"
SPLITS_DIR = REPO_ROOT / "disease_model" / "splits"
DATA_REPORTS_DIR = REPO_ROOT / "disease_model" / "data_reports"   # small, git-tracked reports

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".bmp", ".webp", ".tif", ".tiff"}

# Split names that only evaluate.py / eval_rejection.py may read (see assert_split_access).
LOCKED_SPLITS = frozenset({"test", "field_test", "ood_test", "gate_pos_test", "unseen_test"})   # unseen_test: Phase 10


def _load_env() -> None:
    try:
        from dotenv import load_dotenv
        load_dotenv(REPO_ROOT / ".env")
    except ImportError:
        pass


def data_root() -> Path:
    """Return KV_DATA_ROOT as a Path; exit with a clear message if unset or missing."""
    _load_env()
    v = os.environ.get("KV_DATA_ROOT")
    if not v:
        sys.exit("KV_DATA_ROOT is not set. Put e.g. KV_DATA_ROOT=D:\\KisanVisionData in .env "
                 "(see .env.example) or export it.")
    p = Path(v)
    if not p.is_dir():
        sys.exit(f"KV_DATA_ROOT={p} does not exist.")
    return p


def derived_dir() -> Path:
    d = data_root() / "derived"
    d.mkdir(parents=True, exist_ok=True)
    return d


def base_dir(base: str) -> Path:
    if base == "repo":
        return REPO_ROOT
    if base == "data_root":
        return data_root()
    raise ValueError(f"unknown base {base!r}")


def load_yaml(path: Path) -> dict:
    import yaml
    with open(path, "r", encoding="utf-8") as f:
        return yaml.safe_load(f)


def sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(chunk), b""):
            h.update(b)
    return h.hexdigest()


def sha256_of_file_list(paths) -> str:
    """Stable hash of several files' bytes (used as the 'manifest hash' in split reports)."""
    h = hashlib.sha256()
    for p in sorted(map(str, paths)):
        h.update(p.encode())
        h.update(sha256_file(Path(p)).encode())
    return h.hexdigest()


def assert_split_access(split: str, caller: str) -> None:
    """Locked splits may only be read by the evaluation scripts."""
    allowed = {"evaluate.py", "eval_rejection.py", "compare_runs.py"}   # compare_runs: Phase 10, reads labels only
    if split in LOCKED_SPLITS and Path(caller).name not in allowed:
        raise PermissionError(f"{Path(caller).name} may not read locked split '{split}'. "
                              f"Only {sorted(allowed)} may.")


def read_split(name: str, caller: str):
    """Read a split manifest (disease_model/splits/<name>.csv or ood_<name>.csv) with the lock enforced.
    Adds an `abs_path` column resolved against the row's base."""
    import pandas as pd
    assert_split_access(name, caller)
    p = SPLITS_DIR / f"{name}.csv"
    if not p.exists():
        p = SPLITS_DIR / f"ood_{name}.csv"
    if not p.exists():
        raise FileNotFoundError(f"no manifest for split {name!r} in {SPLITS_DIR}")
    df = pd.read_csv(p)
    bases = {b: base_dir(b) for b in df["base"].unique()}
    df["abs_path"] = [str(bases[b] / r) for b, r in zip(df["base"], df["path_rel"])]
    return df


def git_commit() -> str:
    import subprocess
    try:
        head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=REPO_ROOT,
                                       text=True).strip()
        dirty = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=no"],
                                        cwd=REPO_ROOT, text=True).strip()
        return head[:10] + ("+dirty" if dirty else "")
    except Exception:
        return "unknown"
