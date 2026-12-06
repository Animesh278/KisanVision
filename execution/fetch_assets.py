"""
Get the files a fresh clone needs to run the Crop Doctor (they are not in git).

  python execution/fetch_assets.py                 model weights, plant gate and demo samples from the GitHub release,
                                                   then rebuild the knowledge base from the original documents
  python execution/fetch_assets.py --no-kb         release files only
  python execution/fetch_assets.py --from DIR      take the release files from a local folder instead of GitHub
  python execution/fetch_assets.py --package DIR   (maintainer) write the release files to DIR and update
                                                   execution/assets.json with their sha256

What is downloaded, and why the knowledge base is rebuilt instead:
- Release files (execution/assets.json: name, size, sha256, destination): the served classifier
  (effb0-v3 model.pth), the plant gate (gate.joblib) and the demo sample photos (samples-field.zip, PlantDoc CC BY 4.0
  and one COCO CC BY-SA photo, attribution in samples/field/SOURCES.md). Every file is checked against the sha256
  pinned in assets.json before it is written, so a changed or corrupted download is refused. (model.pth and
  gate.joblib are Python pickles: only load files whose hash matches.)
- Knowledge base: the passages are the text of government and university documents that this project may cite but
  not redistribute. So the documents are downloaded from their original URLs (smart_system/rag/sources.yaml, sha256
  checked, `fetch_sources --verify`), chunked and embedded again (`ingest`, about 5 minutes on CPU), and the result is
  accepted only if chunks.jsonl has the sha256 recorded in the tracked smart_system/rag/kb/manifest.json, i.e. it is
  the knowledge base that was evaluated. The tracked manifest and retrieval policy are never rewritten.
  Raw documents go to $KV_DATA_ROOT/knowledge_base/raw, or .tmp/data/knowledge_base/raw if KV_DATA_ROOT is not set.
  On a host that cannot reach the source sites (Render: niphm.gov.in times out from the US), set KV_KB_REPO and
  KV_KB_TOKEN: the built knowledge base is then downloaded from a private GitHub release (see get_private_kb).
- Downloaded on first use by the libraries themselves, not by this script: the CLIP ViT-B/32 weights (plant gate) and
  intfloat/multilingual-e5-small (retrieval).

Not covered: the training datasets (see docs/DATASET_CARD.md) and the e2e test images in tests/fixtures/images
(built from datasets whose images may not be redistributed; the e2e tests are optional, `pytest -m slow`).
Exit code 0 when everything is in place, 1 otherwise.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
MANIFEST = REPO / "execution" / "assets.json"
KB = REPO / "smart_system" / "rag" / "kb"
KB_FILES = ("chunks.jsonl", "e5.faiss", "label_review.tsv")
SAMPLES = REPO / "samples" / "field"

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


# ------------------------------------------------------------------ release files
def _download(url: str, expected_bytes: int | None) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "KisanVision fetch_assets"})
    with urllib.request.urlopen(req, timeout=120) as r:
        buf, done = bytearray(), 0
        while chunk := r.read(1 << 20):
            buf += chunk
            done += len(chunk)
            if expected_bytes:
                print(f"\r  {done / 1e6:6.1f} / {expected_bytes / 1e6:.1f} MB", end="", flush=True)
        print()
    return bytes(buf)


def _in_place(a: dict) -> bool:
    if "dest" in a:
        p = REPO / a["dest"]
        return p.is_file() and sha256_file(p) == a["sha256"]
    listed = SAMPLES / "manifest.json"
    if not listed.is_file():
        return False
    names = [i["filename"] for i in json.loads(listed.read_text(encoding="utf-8"))["images"]]
    return all((SAMPLES / n).is_file() for n in names)


def get_release_files(man: dict, src_dir: Path | None, force: bool) -> bool:
    ok = True
    for a in man["assets"]:
        if not force and _in_place(a):
            print(f"[assets] {a['file']}: already in place")
            continue
        print(f"[assets] {a['file']} ({a['bytes'] / 1e6:.1f} MB)")
        try:
            data = (src_dir / a["file"]).read_bytes() if src_dir else _download(man["base_url"] + a["file"], a["bytes"])
        except Exception as e:                            # network / missing file: report and go on
            print(f"[assets] {a['file']}: could not get it ({type(e).__name__}: {e})")
            ok = False
            continue
        if sha256_bytes(data) != a["sha256"]:
            print(f"[assets] {a['file']}: sha256 does not match execution/assets.json; not written")
            ok = False
            continue
        if "dest" in a:
            dest = REPO / a["dest"]
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_suffix(dest.suffix + ".part")
            tmp.write_bytes(data)
            tmp.replace(dest)
        else:
            out = REPO / a["unzip_to"]
            out.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                for n in z.namelist():                     # flat archive of image files only
                    if "/" in n or "\\" in n or n.startswith(".") or not n.lower().endswith(".jpg"):
                        raise SystemExit(f"[assets] unexpected entry in {a['file']}: {n!r}")
                    (out / n).write_bytes(z.read(n))
        print(f"[assets] {a['file']}: sha256 ok, written")
    return ok


# ------------------------------------------------------------------ knowledge base
def build_kb(force: bool) -> bool:
    tracked = json.loads((KB / "manifest.json").read_text(encoding="utf-8"))
    want_chunks = tracked["chunks_sha256"]
    want_e5 = tracked["indexes"]["e5"]["sha256"]
    if not force and all((KB / f).is_file() for f in KB_FILES) and sha256_file(KB / "chunks.jsonl") == want_chunks:
        print(f"[kb] {tracked['kb_version']}: already in place")
        return True
    env = dict(os.environ)
    if not env.get("KV_DATA_ROOT"):
        env["KV_DATA_ROOT"] = str(REPO / ".tmp" / "data")
    print(f"[kb] downloading the source documents (raw files in {env['KV_DATA_ROOT']}\\knowledge_base\\raw)")
    py = sys.executable
    if subprocess.run([py, "-m", "smart_system.rag.fetch_sources", "--verify"], cwd=REPO, env=env).returncode:
        print("[kb] a source document could not be downloaded or has changed; knowledge base not built")
        return False
    build = REPO / ".tmp" / "kb_build"
    shutil.rmtree(build, ignore_errors=True)
    print("[kb] chunking and embedding (about 5 minutes on CPU)")
    if subprocess.run([py, "-m", "smart_system.rag.ingest", "--kb-dir", str(build)], cwd=REPO, env=env).returncode:
        print("[kb] ingest failed; knowledge base not built")
        return False
    got = sha256_file(build / "chunks.jsonl")
    if got != want_chunks:
        print(f"[kb] the rebuilt passages differ from the evaluated knowledge base {tracked['kb_version']} "
              f"(chunks sha256 {got[:12]}..., expected {want_chunks[:12]}...); not installed. Built files are in "
              f"{build}")
        return False
    for f in KB_FILES:
        shutil.copy2(build / f, KB / f)
    note = "identical" if sha256_file(KB / "e5.faiss") == want_e5 else (
        "not bit-identical to the recorded index (floating-point differences between machines); same passages")
    print(f"[kb] {tracked['kb_version']}: passages identical to the evaluated knowledge base; e5 index {note}")
    return True


def get_private_kb(force: bool) -> bool:
    """Download the built knowledge base from a PRIVATE GitHub release instead of rebuilding it.

    For hosts that cannot reach the source sites (niphm.gov.in times out from Render's US servers). Needs
    KV_KB_REPO (owner/name of the private repo) and KV_KB_TOKEN (read-only token for it). The release tag is the
    tracked kb_version; chunks.jsonl and e5.faiss are installed only if both match the sha256 in the tracked
    kb/manifest.json, so this is exactly the evaluated knowledge base. The repo is private because the passages are
    text this project may cite but not redistribute. The token is never printed.
    """
    import requests                                       # follows the S3 redirect without forwarding the token
    tracked = json.loads((KB / "manifest.json").read_text(encoding="utf-8"))
    want = {"chunks.jsonl": tracked["chunks_sha256"], "e5.faiss": tracked["indexes"]["e5"]["sha256"]}
    if not force and all((KB / f).is_file() and sha256_file(KB / f) == h for f, h in want.items()):
        print(f"[kb] {tracked['kb_version']}: already in place")
        return True
    repo, tag = os.environ["KV_KB_REPO"], tracked["kb_version"]
    auth = {"Authorization": f"Bearer {os.environ['KV_KB_TOKEN']}", "User-Agent": "KisanVision fetch_assets"}
    print(f"[kb] downloading {tag} from the private release in {repo}")
    try:
        r = requests.get(f"https://api.github.com/repos/{repo}/releases/tags/{tag}", headers=auth, timeout=60)
        r.raise_for_status()
        assets = {a["name"]: a["url"] for a in r.json()["assets"]}
        got = {}
        for name in (*want, "label_review.tsv"):
            if name not in assets:
                if name in want:
                    print(f"[kb] {name} is not in the release {tag}")
                    return False
                continue
            d = requests.get(assets[name], headers={**auth, "Accept": "application/octet-stream"}, timeout=300)
            d.raise_for_status()
            got[name] = d.content
    except Exception as e:                                # report the error without the request headers
        print(f"[kb] could not download from {repo} ({type(e).__name__}: {str(e)[:200]})")
        return False
    for name, h in want.items():
        if sha256_bytes(got[name]) != h:
            print(f"[kb] {name}: sha256 does not match kb/manifest.json; knowledge base not installed")
            return False
    for name, data in got.items():
        tmp = KB / (name + ".part")
        tmp.write_bytes(data)
        tmp.replace(KB / name)
    print(f"[kb] {tag}: installed from the private release (sha256 ok)")
    return True


# ------------------------------------------------------------------ maintainer: package the release files
def package(out: Path) -> None:
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    out.mkdir(parents=True, exist_ok=True)
    for a in man["assets"]:
        if "dest" in a:
            data = (REPO / a["dest"]).read_bytes()
        else:
            names = sorted(i["filename"] for i in json.loads((SAMPLES / "manifest.json").read_text(
                encoding="utf-8"))["images"])
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:        # fixed dates: same bytes every time
                for n in names:
                    info = zipfile.ZipInfo(n, date_time=(2026, 1, 1, 0, 0, 0))
                    z.writestr(info, (SAMPLES / n).read_bytes())
            data = buf.getvalue()
        (out / a["file"]).write_bytes(data)
        a["bytes"], a["sha256"] = len(data), sha256_bytes(data)
        print(f"[package] {a['file']}: {len(data)} bytes, sha256 {a['sha256'][:12]}...")
    MANIFEST.write_text(json.dumps(man, indent=1) + "\n", encoding="utf-8")
    print(f"[package] wrote {out} and updated {MANIFEST.relative_to(REPO)}")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="src", type=Path, help="local folder with the release files")
    ap.add_argument("--no-kb", action="store_true", help="skip the knowledge-base rebuild")
    ap.add_argument("--force", action="store_true", help="fetch / rebuild even if the files are already in place")
    ap.add_argument("--package", type=Path, help="maintainer: write the release files to this folder")
    args = ap.parse_args()
    if args.package:
        package(args.package)
        return 0
    man = json.loads(MANIFEST.read_text(encoding="utf-8"))
    ok = get_release_files(man, args.src, args.force)
    if os.environ.get("KV_SKIP_KB", "").strip().lower() in ("1", "true", "yes"):     # host runs without a KB
        print("[kb] skipped (KV_SKIP_KB is set)")
    elif not args.no_kb:
        private = os.environ.get("KV_KB_REPO") and os.environ.get("KV_KB_TOKEN")
        ok = (get_private_kb(args.force) if private else build_kb(args.force)) and ok
    print("[done] all files in place; start the app with start_servers.bat" if ok else
          "[done] some files are missing (see above)")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
