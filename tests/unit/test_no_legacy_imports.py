"""The serving app must not import archived code (rebuild Phase 5)."""
import ast
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVING = [ROOT / "ai_api", ROOT / "smart_system" / "vision", ROOT / "smart_system" / "rag"]
RETIRED = ("smart_system.legacy", "smart_system.disease_engine", "smart_system.ensemble_engine",
           "smart_system.plant_doctor", "google.generativeai")


def _imports(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            yield from (a.name for a in n.names)
        elif isinstance(n, ast.ImportFrom) and n.module:
            yield n.module


def test_serving_code_has_no_retired_imports():
    files = [p for s in SERVING for p in ([s] if s.is_file() else s.rglob("*.py"))]
    bad = [(str(f.relative_to(ROOT)), m) for f in files for m in _imports(f) if m.startswith(RETIRED)]
    assert not bad, bad


def test_importing_the_app_loads_no_legacy_module():
    code = ("import sys, ai_api.main; bad=[m for m in sys.modules if m.startswith(('smart_system.legacy',"
            "'google.generativeai'))]; print(bad); "
            "sys.exit(1 if bad else 0)")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
