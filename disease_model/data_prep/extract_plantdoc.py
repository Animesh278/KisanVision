"""
Extract the PlantDoc git clone into Windows-safe file names.

Why: many PlantDoc files were scraped from URLs and contain characters Windows cannot store
(e.g. 'IMG_1629.JPG?1507122477.jpg'), so `git checkout` fails on Windows. The clone's object
database is complete, so this script writes every blob under train/ and test/ to
$KV_DATA_ROOT/plantdoc_files/<split>/<class>/<sanitized name> and records the mapping in
$KV_DATA_ROOT/plantdoc_files/path_map.csv (original_path, sanitized_path, blob_sha1).
The raw clone ($KV_DATA_ROOT/plantdoc) is not modified.

Usage: venv/Scripts/python.exe disease_model/data_prep/extract_plantdoc.py
"""
from __future__ import annotations

import csv
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from disease_model.data_prep.common import data_root  # noqa: E402

BAD = re.compile(r'[<>:"\\|?*\x00-\x1f]')


def sanitize(name: str, blob: str) -> str:
    s = BAD.sub("_", name).rstrip(" .")
    if len(s) > 120:                       # keep paths well under MAX_PATH
        s = s[:100] + "_" + blob[:8]
    if not re.search(r"\.(jpe?g|png|bmp|webp|tiff?)$", s, re.I):
        s += ".jpg"
    return s


def main():
    root = data_root()
    repo = root / "plantdoc"
    out = root / "plantdoc_files"
    out.mkdir(exist_ok=True)
    ls = subprocess.check_output(["git", "-C", str(repo), "ls-tree", "-r", "-z", "HEAD"])
    entries = []
    for rec in ls.split(b"\0"):
        if not rec:
            continue
        meta, path = rec.split(b"\t", 1)
        _, typ, sha = meta.decode().split()
        path = path.decode("utf-8")
        parts = path.split("/")
        if typ == "blob" and len(parts) == 3 and parts[0] in ("train", "test"):
            entries.append((path, sha))

    used: set[str] = set()
    rows = []
    proc = subprocess.Popen(["git", "-C", str(repo), "cat-file", "--batch"],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    for path, sha in entries:
        split, cls, name = path.split("/")
        new = sanitize(name, sha)
        rel = f"{split}/{cls}/{new}"
        if rel.lower() in used:            # case-insensitive filesystem collision
            stem, dot, ext = new.rpartition(".")
            new = f"{stem}_{sha[:8]}.{ext}"
            rel = f"{split}/{cls}/{new}"
        used.add(rel.lower())
        proc.stdin.write(sha.encode() + b"\n")
        proc.stdin.flush()
        header = proc.stdout.readline().split()
        size = int(header[2])
        data = proc.stdout.read(size)
        proc.stdout.read(1)                # trailing newline
        dest = out / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        rows.append((path, rel, sha))
    proc.stdin.close()
    proc.wait()
    with open(out / "path_map.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["original_path", "sanitized_path", "blob_sha1"])
        w.writerows(rows)
    renamed = sum(1 for o, n, _ in rows if o != n)
    print(f"[plantdoc] extracted {len(rows)} files ({renamed} renamed) to {out}")


if __name__ == "__main__":
    main()
