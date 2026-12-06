"""
Serve the production frontend build (frontend/build) on localhost with single-page-app fallback (rebuild Phase 10).

  python execution/serve_frontend_build.py [--port 3000]

Unknown paths without a file extension (e.g. /crop-doctor) return index.html, as a real static host configured for
React Router would. For local checks only (stdlib http.server; not for deployment).
"""
from __future__ import annotations

import argparse
import functools
import http.server
from pathlib import Path

BUILD = Path(__file__).resolve().parents[1] / "frontend" / "build"


class SPAHandler(http.server.SimpleHTTPRequestHandler):
    def send_head(self):
        path = self.path.split("?", 1)[0].split("#", 1)[0]
        if not (BUILD / path.lstrip("/")).exists() and "." not in Path(path).name:
            self.path = "/index.html"
        return super().send_head()

    def log_message(self, fmt, *args):                    # quiet
        pass


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=3000)
    args = ap.parse_args()
    if not (BUILD / "index.html").is_file():
        raise SystemExit("frontend/build/index.html not found: run `npm run build` in frontend/")
    handler = functools.partial(SPAHandler, directory=str(BUILD))
    with http.server.ThreadingHTTPServer(("127.0.0.1", args.port), handler) as srv:
        print(f"serving {BUILD} on http://localhost:{args.port}", flush=True)
        srv.serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
