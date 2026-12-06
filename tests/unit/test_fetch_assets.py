"""execution/fetch_assets.py: release files are written only when their sha256 matches; sample archives may hold
flat .jpg names only. Local folders only, no network."""
import hashlib
import importlib.util
import io
import json
import zipfile
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "fetch_assets", Path(__file__).resolve().parents[2] / "execution" / "fetch_assets.py")
fa = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fa)


def _zip(entries: dict) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for n, b in entries.items():
            z.writestr(n, b)
    return buf.getvalue()


@pytest.fixture
def repo(tmp_path, monkeypatch):
    r = tmp_path / "repo"
    (r / "samples" / "field").mkdir(parents=True)
    monkeypatch.setattr(fa, "REPO", r)
    monkeypatch.setattr(fa, "SAMPLES", r / "samples" / "field")
    return r


def _man(files: dict, src: Path) -> dict:
    assets = []
    for name, (data, extra) in files.items():
        (src / name).write_bytes(data)
        assets.append({"file": name, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), **extra})
    return {"base_url": "http://unused/", "assets": assets}


def test_matching_files_are_written_and_samples_unzipped(repo, tmp_path):
    src = tmp_path / "rel"
    src.mkdir()
    man = _man({"m.pth": (b"weights", {"dest": "models/m.pth"}),
                "s.zip": (_zip({"a.jpg": b"A", "b.jpg": b"B"}), {"unzip_to": "samples/field"})}, src)
    assert fa.get_release_files(man, src, force=False)
    assert (repo / "models" / "m.pth").read_bytes() == b"weights"
    assert (repo / "samples" / "field" / "b.jpg").read_bytes() == b"B"


def test_wrong_hash_is_refused_and_nothing_written(repo, tmp_path):
    src = tmp_path / "rel"
    src.mkdir()
    man = _man({"m.pth": (b"weights", {"dest": "models/m.pth"})}, src)
    (src / "m.pth").write_bytes(b"tampered")
    assert not fa.get_release_files(man, src, force=False)
    assert not (repo / "models" / "m.pth").exists()


def test_archive_with_a_path_is_rejected(repo, tmp_path):
    src = tmp_path / "rel"
    src.mkdir()
    man = _man({"s.zip": (_zip({"../evil.jpg": b"x"}), {"unzip_to": "samples/field"})}, src)
    with pytest.raises(SystemExit):
        fa.get_release_files(man, src, force=False)
    assert not (tmp_path / "evil.jpg").exists()


def test_tracked_manifest_is_complete():
    man = json.loads((Path(__file__).resolve().parents[2] / "execution" / "assets.json").read_text(encoding="utf-8"))
    assert man["base_url"].startswith("https://github.com/") and man["base_url"].endswith("/")
    for a in man["assets"]:
        assert a["bytes"] > 0 and len(a["sha256"]) == 64 and ("dest" in a) != ("unzip_to" in a)
