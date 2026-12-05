"""
Compatibility shim (rebuild Phase 5): keeps `uvicorn ai_api.api:app` (start_servers.bat,
execution/manage_services.py) working. The application lives in ai_api/main.py.
The previous 1,431-line API is archived at smart_system/legacy/ai_api_v3.py.
"""
from ai_api.main import app  # noqa: F401
