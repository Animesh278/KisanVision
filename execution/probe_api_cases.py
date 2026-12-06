"""
Probe a running Crop Doctor backend with real images and record what it returns (rebuild Phase 6).

For each probe it posts one case (image + optional context), then optionally one follow-up question, and writes
decision, top-1, retrieval status / reason and the cited chunk ids to a JSON file. Nothing is invented: every value
in the output comes from the HTTP response.

  python execution/probe_api_cases.py --api-url http://127.0.0.1:8000 --out .tmp/phase6/live_api_probe.json \
      --case "samples/field/field_tomato_potato_disease.jpg|crop=potato" --case "D:/.../Tomato___Leaf_Mold/x.JPG|crop=tomato" \
      --question "How do I manage this?"

A --case is `<image path>[|key=value|key=value...]`; keys are the form fields crop, growth_stage, symptoms,
location. --samples also probes every sample of GET /crop-doctor/samples by sample_id (with its crop).
--save-raw DIR writes each full response body to DIR/<name>.json (Grad-CAM image bytes replaced by "" to keep the
files small), e.g. as frontend test fixtures. Exit code 1 if the backend is not healthy.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import httpx


def parse_case(spec: str) -> tuple[Path, dict]:
    path, *kv = spec.split("|")
    return Path(path), dict(p.split("=", 1) for p in kv)


def summarise_case(body: dict) -> dict:
    top = body.get("top_k") or [{}]
    return {"decision": body.get("decision"), "reasons": body.get("reasons"),
            "top1": top[0].get("label"), "top1_probability": top[0].get("probability"),
            "retrieval": body.get("retrieval"), "genai": body.get("genai"),
            "evidence": [{"chunk_id": e["chunk_id"], "page": e.get("page"), "section": e.get("section")}
                         for e in body.get("evidence", [])],
            "model_versions": body.get("model_versions"), "latency_ms": body.get("latency_ms"),
            "assessment": _assessment_summary(body.get("assessment"))}


def _assessment_summary(a: dict | None) -> dict | None:
    """Validated GenAI output as returned (texts, cited chunk ids, chemicals) plus its validation report."""
    if not a:
        return None
    items = {sec: [{"type": x.get("type"), "text": x["text"], "chunk_ids": x["chunk_ids"],
                    "chemicals": [c["name"] for c in x.get("chemicals", [])]} for x in a.get(sec, [])]
             for sec in ("claims", "immediate_actions", "monitoring", "prevention")}
    return {"summary": a.get("summary"), **items, "questions_for_farmer": a.get("questions_for_farmer"),
            "uncertainty_and_limits": a.get("uncertainty_and_limits"),
            "when_to_contact_expert": a.get("when_to_contact_expert"), "validation": a.get("validation")}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api-url", default="http://127.0.0.1:8000")
    ap.add_argument("--out", required=True)
    ap.add_argument("--case", action="append", default=[])
    ap.add_argument("--question", default=None, help="one follow-up question sent for each case")
    ap.add_argument("--samples", action="store_true", help="also probe every sample from /crop-doctor/samples")
    ap.add_argument("--save-raw", type=Path, default=None, help="directory for the full response bodies")
    args = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")      # answers may be Hindi / Marathi

    base = args.api_url.rstrip("/") + "/api/v1"
    out = {"api_url": args.api_url, "probes": []}
    with httpx.Client(timeout=120) as c:
        h = c.get(base + "/health")
        out["health"] = {"http": h.status_code, **h.json()}
        if h.status_code != 200:
            print(json.dumps(out["health"], indent=2))
            return 1
        jobs = [("file", *parse_case(spec)) for spec in args.case]
        if args.samples:
            for smp in c.get(base + "/crop-doctor/samples").json()["samples"]:
                jobs.append(("sample", Path(smp["id"]), {"sample_id": smp["id"], **({"crop": smp["crop"]}
                                                                                   if smp.get("crop") else {})}))
        for kind, path, form in jobs:
            if kind == "file":
                with open(path, "rb") as f:
                    r = c.post(base + "/crop-doctor/cases", data=form, files={"file": (path.name, f, "image/jpeg")})
            else:
                r = c.post(base + "/crop-doctor/cases", data=form)
            rec = {"image": str(path), "form": form, "http": r.status_code}
            body = r.json()
            if args.save_raw:
                raw = json.loads(json.dumps(body))
                if (raw.get("gradcam") or {}).get("image_png_base64"):
                    raw["gradcam"]["image_png_base64"] = ""
                args.save_raw.mkdir(parents=True, exist_ok=True)
                (args.save_raw / f"{path.stem}.json").write_text(json.dumps({"http": r.status_code, "body": raw},
                                                                            indent=1, ensure_ascii=False),
                                                                 encoding="utf-8")
            if r.status_code == 200:
                rec.update(summarise_case(body))
                if args.question:
                    m = c.post(base + f"/crop-doctor/cases/{body['case_id']}/messages",
                               json={"question": args.question})
                    mb = m.json()
                    rec["follow_up"] = {"http": m.status_code, "question": args.question,
                                        "retrieval": mb.get("retrieval"), "genai": mb.get("genai"),
                                        "answer": mb.get("answer"),
                                        "validation": (mb.get("answer_detail") or {}).get("validation"),
                                        "evidence": [e["chunk_id"] for e in mb.get("evidence", [])]}
            else:
                rec["error"] = body
            out["probes"].append(rec)
            ev = ", ".join(e["chunk_id"] for e in rec.get("evidence", [])) or "-"
            g, v = rec.get("genai") or {}, ((rec.get("assessment") or {}).get("validation") or {})
            print(f"{path.name[:40]:40s} {rec['http']} {rec.get('decision')} {rec.get('top1')} "
                  f"retrieval={(rec.get('retrieval') or {}).get('status')} evidence=[{ev}] genai={g.get('status')} "
                  f"kept={v.get('items_kept')}/{v.get('items_returned')} validity={v.get('citation_validity')}")
            if rec.get("follow_up"):
                f = rec["follow_up"]
                print(f"   follow-up {f['http']} genai={(f.get('genai') or {}).get('status')} answer={f.get('answer')!r:.160}")
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
