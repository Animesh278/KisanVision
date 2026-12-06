"""
KisanVision knowledge base, retrieval, GenAI orchestration and case store.

Submodules are imported explicitly (e.g. `from smart_system.rag.case_store import CaseStore`); this package
init imports nothing, so loading the case store does not load the retriever or the Gemini client.
retriever.py / advisor.py / ingest.py here are the pre-rebuild versions (project-written corpus); they are
replaced in Phases 6 and 7 and are not used by ai_api.main.
"""
