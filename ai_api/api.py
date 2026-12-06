"""
Compatibility shim (rebuild Phase 5): keeps `uvicorn ai_api.api:app` (start_servers.bat,
execution/manage_services.py) working. The application lives in ai_api/main.py.
The previous 1,431-line API was deleted on 2026-12-06 (in git history, commit f26a073).
"""
from ai_api.main import app  # noqa: F401
