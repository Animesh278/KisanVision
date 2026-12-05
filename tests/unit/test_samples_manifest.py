"""samples/samples.json (built by execution/build_field_samples.py) must be usable by the API and the UI."""
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SAMPLES = REPO / "samples" / "samples.json"


def test_sample_manifest_has_url_paths_sources_and_licences():
    samples = json.loads(SAMPLES.read_text(encoding="utf-8"))
    assert samples, "no samples"
    for s in samples:
        # a URL path served by the API's /samples mount, never a filesystem path (Git Bash path conversion bug)
        assert s["url"].startswith("/samples/") and ":" not in s["url"], s["url"]
        assert s["url"].endswith("/" + Path(s["filename"]).name)
        assert s["source"] and s["licence"] and s["decision_at_build"]
        img = REPO / "samples" / s["filename"]
        if img.exists():                       # images are rebuilt from KV_DATA_ROOT, not committed
            assert img.stat().st_size > 0
