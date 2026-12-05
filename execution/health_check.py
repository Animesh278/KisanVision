"""
Health Check Script for Kisan Vision (Layer 3: Execution)
Verifies:
- Python environment and required package installations
- Presence and integrity of ML model weights and encoders
- Environment variables and API keys
- Port availability for backend API and frontend
"""

import sys
import os
import json
import socket
import argparse
from pathlib import Path

# Fix Windows console encoding for Unicode/emojis
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Base directory of the repository
BASE_DIR = Path(__file__).resolve().parent.parent

# Attempt loading dotenv if installed
try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR / ".env")
except ImportError:
    pass

REQUIRED_PACKAGES = [
    "fastapi",
    "uvicorn",
    "pydantic_settings",
    "multipart",
    "torch",
    "torchvision",
    "clip",
    "sklearn",
    "joblib",
    "numpy",
    "pandas",
    "PIL",
    "cv2",
    "dotenv"
]

# Serving artifacts of the Crop Doctor (rebuild Phase 5): registry/<KV_RUN_ID>/ and the plant gate named in policy.json.
# Crop recommendation and yield models were archived (smart_system/legacy/) and are no longer checked.
REGISTRY = BASE_DIR / "disease_model" / "models" / "registry"


def expected_models() -> list:
    run = os.environ.get("KV_RUN_ID", "effb0-v3")
    run_dir = REGISTRY / run
    items = [{"name": f"Model card ({run})", "path": run_dir / "model_card.json"},
             {"name": f"Classifier weights ({run})", "path": run_dir / "model.pth"},
             {"name": f"Decision policy ({run})", "path": run_dir / "policy.json"}]
    gate_id = "plant_gate-v1"
    try:
        gate_id = json.loads((run_dir / "policy.json").read_text(encoding="utf-8"))["gate_id"]
    except Exception:
        pass
    items += [{"name": f"Plant gate card ({gate_id})", "path": REGISTRY / gate_id / "gate_card.json"},
              {"name": f"Plant gate weights ({gate_id})", "path": REGISTRY / gate_id / "gate.joblib"}]
    return items


def check_api(url: str) -> dict:
    """GET <url>/api/v1/health of a running backend (200 = all artifacts loaded, 503 = see errors)."""
    import urllib.error
    import urllib.request
    try:
        with urllib.request.urlopen(url.rstrip("/") + "/api/v1/health", timeout=5) as r:
            return {"http_status": r.status, **json.loads(r.read())}
    except urllib.error.HTTPError as e:
        return {"http_status": e.code, **json.loads(e.read() or b"{}")}
    except Exception as e:
        return {"http_status": None, "error": f"{type(e).__name__}: {e}"}

def check_package(pkg_name: str) -> dict:
    try:
        mod = __import__(pkg_name)
        ver = getattr(mod, "__version__", "installed")
        return {"package": pkg_name, "installed": True, "version": ver}
    except ImportError:
        return {"package": pkg_name, "installed": False, "version": None}

def check_file(path: Path) -> dict:
    if path.exists() and path.is_file():
        size_mb = path.stat().st_size / (1024 * 1024)
        return {"exists": True, "size_mb": round(size_mb, 2)}
    return {"exists": False, "size_mb": 0.0}

def is_port_in_use(port: int, host: str = "127.0.0.1") -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0

def run_health_check(api_url: str | None = None) -> dict:
    results = {
        "status": "healthy",
        "python_version": sys.version.split()[0],
        "packages": {},
        "models": {},
        "environment": {},
        "network": {}
    }

    # 1. Packages
    missing_packages = []
    for pkg in REQUIRED_PACKAGES:
        pkg_res = check_package(pkg)
        results["packages"][pkg] = pkg_res
        if not pkg_res["installed"]:
            missing_packages.append(pkg)

    # 2. Models
    missing_models = []
    for model in expected_models():
        m_name = model["name"]
        m_res = check_file(model["path"])
        results["models"][m_name] = {
            "path": str(model["path"].relative_to(BASE_DIR)),
            **m_res
        }
        if not m_res["exists"]:
            missing_models.append(m_name)

    # 3. Environment Variables
    gemini_key = os.environ.get("GEMINI_API_KEY")
    results["environment"]["GEMINI_API_KEY"] = {
        "configured": bool(gemini_key and len(gemini_key) > 10 and not gemini_key.startswith("your_")),
        "present": bool(gemini_key)
    }

    # 4. Port Checks
    ports_to_check = {"FastAPI (8000)": 8000, "Frontend (5173)": 5173, "Frontend (3000)": 3000}
    for label, port in ports_to_check.items():
        in_use = is_port_in_use(port)
        results["network"][label] = {
            "port": port,
            "status": "in_use" if in_use else "available"
        }

    # 5. Running backend (optional)
    if api_url:
        results["api"] = check_api(api_url)

    # Global status summary
    if missing_packages or missing_models or (api_url and results["api"].get("http_status") != 200):
        results["status"] = "degraded"
    
    return results

def print_text_summary(report: dict):
    print("=" * 60)
    print("🌾 KISAN VISION SYSTEM HEALTH REPORT")
    print(f"Overall Status: {report['status'].upper()}")
    print(f"Python: {report['python_version']}")
    print("=" * 60)

    print("\n[PACKAGES]")
    for pkg, info in report["packages"].items():
        status = f"✓ {info['version']}" if info["installed"] else "✗ MISSING"
        print(f"  - {pkg:<15}: {status}")

    print("\n[ML MODELS]")
    for name, info in report["models"].items():
        status = f"✓ Present ({info['size_mb']} MB)" if info["exists"] else "✗ MISSING"
        print(f"  - {name:<35}: {status}")

    print("\n[ENVIRONMENT]")
    env_info = report["environment"]["GEMINI_API_KEY"]
    key_status = "✓ Configured" if env_info["configured"] else ("⚠ Key present but default/short" if env_info["present"] else "✗ Missing")
    print(f"  - GEMINI_API_KEY                    : {key_status}")

    print("\n[NETWORK PORTS]")
    for label, info in report["network"].items():
        print(f"  - {label:<35}: {info['status']}")

    if "api" in report:
        print("\n[RUNNING API]")
        a = report["api"]
        print(f"  - /api/v1/health                    : HTTP {a.get('http_status')} {a.get('status', a.get('error', ''))}")
        for e in a.get("errors", []):
            print(f"      error: {e}")

    print("=" * 60)

def main():
    parser = argparse.ArgumentParser(description="Kisan Vision Health Check")
    parser.add_argument("--json", action="store_true", help="Output report in JSON format")
    parser.add_argument("--output", type=str, default=None, help="Save report to JSON file path")
    parser.add_argument("--api-url", type=str, default=None, help="Also query a running backend, e.g. http://127.0.0.1:8000")
    args = parser.parse_args()

    report = run_health_check(args.api_url)

    # Save to .tmp if requested or default
    out_path = Path(args.output) if args.output else (BASE_DIR / ".tmp" / "health_report.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=2)

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print_text_summary(report)
        print(f"\nReport written to: {out_path}")

    # Return exit code based on health
    if report["status"] != "healthy":
        sys.exit(1)
    sys.exit(0)

if __name__ == "__main__":
    main()
