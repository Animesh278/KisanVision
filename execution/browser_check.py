"""
Drive the built frontend in a real browser (headless Microsoft Edge via Playwright) against a running backend and
record what a user sees (rebuild Phase 10).

  python execution/serve_frontend_build.py --port 3000 &           (serves frontend/build with SPA fallback)
  <browser venv>/python execution/browser_check.py --out .tmp/phase10/browser

Needs `pip install playwright` in some venv (it is NOT a project dependency) and Edge installed (channel "msedge";
no browser download). For every page and every Crop Doctor case it saves a full-page screenshot and records the
decision panel text, the GenAI banner, the number of sources, console errors, failed requests and horizontal
overflow, at desktop (1366 px) and phone (390 px) width. Exit 1 if any page throws or a case shows no decision.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def main() -> int:
    from playwright.sync_api import sync_playwright
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://localhost:3000")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--upload", action="append", default=[],
                    help="extra case: <image path>|<crop or empty>|<name>, e.g. tests/fixtures/images/person.jpg||person")
    args = ap.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    report = {"base": args.base, "pages": {}, "cases": [], "problems": []}

    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge", headless=True)
        for width, tag in ((1366, "desktop"), (390, "phone")):
            ctx = browser.new_context(viewport={"width": width, "height": 900}, device_scale_factor=1)
            page = ctx.new_page()
            errors, failed = [], []
            page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            page.on("requestfailed", lambda r: failed.append(f"{r.method} {r.url} {r.failure}"))

            def overflow():
                return page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")

            for route in ("/", "/crop-doctor"):        # /how-it-works and /about were removed on 2026-12-06
                errors.clear(); failed.clear()
                page.goto(args.base + route, wait_until="networkidle")
                page.wait_for_timeout(800)
                shot = args.out / f"{tag}_page{route.replace('/', '_') or '_home'}.png"
                page.screenshot(path=str(shot), full_page=True)
                report["pages"][f"{tag}{route}"] = {"title": page.title(), "overflow_px": overflow(),
                                                    "console_errors": list(errors), "failed_requests": list(failed),
                                                    "screenshot": shot.name}
            if tag == "phone":
                ctx.close()
                continue                                   # cases only at desktop width, plus one at phone width below

            # Crop Doctor cases: every sample card, then the extra uploads
            page.goto(args.base + "/crop-doctor", wait_until="networkidle")
            samples = page.evaluate("fetch('http://127.0.0.1:8000/api/v1/crop-doctor/samples').then(r => r.json())")
            samples = samples if isinstance(samples, list) else samples.get("samples", [])
            jobs = [{"kind": "sample", "title": s["title"], "name": s["id"], "crop": s.get("crop")} for s in samples]
            for u in args.upload:
                path, crop, name = (u.split("|") + ["", ""])[:3]
                jobs.append({"kind": "upload", "path": path, "crop": crop or None, "name": name or Path(path).stem})
            for job in jobs:
                kind, name, crop = job["kind"], job["name"], job["crop"]
                errors.clear(); failed.clear()
                page.goto(args.base + "/crop-doctor", wait_until="networkidle")
                if kind == "sample":                       # the page pre-fills the sample's crop itself
                    page.get_by_text(job["title"], exact=True).first.click()
                else:
                    page.get_by_test_id("file-input").set_input_files(str(REPO / job["path"]))
                    if crop:
                        page.fill("#cd-crop", crop)
                page.get_by_role("button", name="Analyse photo").click()
                try:
                    page.get_by_test_id("decision-title").wait_for(timeout=60000)
                    page.wait_for_timeout(600)
                except Exception as e:                     # noqa: BLE001
                    report["problems"].append(f"{name}: no decision shown ({type(e).__name__})")
                shot = args.out / f"case_{name}.png"
                page.screenshot(path=str(shot), full_page=True)

                def txt(tid):
                    loc = page.get_by_test_id(tid)
                    return loc.first.inner_text() if loc.count() else None
                case = {"name": name, "kind": kind, "crop": crop, "decision_title": txt("decision-title"),
                        "decision_code": txt("decision-code"), "genai_banner": txt("genai-banner"),
                        "sources": page.get_by_test_id("sources").locator("li").count()
                        if page.get_by_test_id("sources").count() else 0,
                        "probability_shown": page.get_by_test_id("probability").count() > 0,
                        "measured_shown": page.get_by_test_id("measured").count() > 0,
                        "overflow_px": overflow(), "console_errors": list(errors), "failed_requests": list(failed),
                        "screenshot": shot.name}
                report["cases"].append(case)
                print(json.dumps({k: case[k] for k in ("name", "decision_code", "sources", "genai_banner")},
                                 ensure_ascii=False)[:300], flush=True)

            # Hindi switch on the last result
            page.locator("button:has-text('EN')").first.click()
            page.get_by_text("हिंदी").first.click()
            page.wait_for_timeout(500)
            page.screenshot(path=str(args.out / "case_last_hindi.png"), full_page=True)
            report["hindi_decision_title"] = page.get_by_test_id("decision-title").first.inner_text() \
                if page.get_by_test_id("decision-title").count() else None
            ctx.close()

        # one case at phone width
        ctx = browser.new_context(viewport={"width": 390, "height": 844})
        page = ctx.new_page()
        page.goto(args.base + "/crop-doctor", wait_until="networkidle")
        if report["cases"] and report["cases"][0]["kind"] == "sample":
            page.get_by_text(samples[0]["title"], exact=True).first.click()
            page.get_by_role("button", name="Analyse photo").click()
            page.get_by_test_id("decision-title").wait_for(timeout=60000)
            page.wait_for_timeout(600)
            page.screenshot(path=str(args.out / "phone_case_first_sample.png"), full_page=True)
            report["phone_case_overflow_px"] = page.evaluate(
                "document.documentElement.scrollWidth - document.documentElement.clientWidth")
        ctx.close()
        browser.close()

    for k, v in report["pages"].items():
        if any("pageerror" in e for e in v["console_errors"]):
            report["problems"].append(f"{k}: page error")
        if v["overflow_px"] > 0:
            report["problems"].append(f"{k}: horizontal overflow {v['overflow_px']} px")
    for c in report["cases"]:
        if c["overflow_px"] > 0:
            report["problems"].append(f"{c['name']}: horizontal overflow {c['overflow_px']} px")
        if c["console_errors"]:
            report["problems"].append(f"{c['name']}: console errors {c['console_errors'][:2]}")
    (args.out / "browser_check.json").write_text(json.dumps(report, indent=1, ensure_ascii=False), encoding="utf-8")
    print("problems:", report["problems"] or "none")
    return 1 if any("no decision" in p or "page error" in p for p in report["problems"]) else 0


if __name__ == "__main__":
    sys.exit(main())
