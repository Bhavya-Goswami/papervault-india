"""Manual LIVE integration check against real official sources.

Usage (requires network, not part of automated tests):
  .venv/bin/python scripts/manual_integration.py "CBSE Class 10 Mathematics 2024"
  .venv/bin/python scripts/manual_integration.py "ICSE Class 10 Mathematics 2025"
  .venv/bin/python scripts/manual_integration.py "GSEB Class 12 Accountancy question bank"
Validates up to 2 discovered PDFs for real (download + PyMuPDF parse).
"""
import asyncio, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from app.config import get_settings
from app.db import init_db, get_session_factory
from app.search_service import run_search, build_live_adapters, validate_document


async def main():
    settings = get_settings()
    init_db()
    db = get_session_factory()()
    q = " ".join(sys.argv[1:]) or "CBSE Class 10 Mathematics 2024"
    adapters = build_live_adapters(settings)
    for a in adapters:
        print(f"source: {a.config.name} enabled={a.config.enabled}")
    result = await run_search(db, settings, q, {}, force_refresh=True, adapters=adapters)
    print(f"\nquery: {q}\nparsed: {result['parsed_query']}\ntotal: {result['total']}")
    for s in result["sources_attempted"]:
        print(f"  source={s['source']} status={s['status']} found={s['found']} error={s.get('error')}")
    for r in result["results"][:10]:
        print(f"- [{r.get('verification_status')}] {r.get('document_type')} | {r.get('title')}\n  {r.get('pdf_url')}")
    # validate first 1-2 real PDFs (skip zips: report magic check separately if any)
    pdfs = [r for r in result["results"] if (r.get("file_type") or "").lower() == "pdf"][:2]
    client = adapters[0].http
    from app.search_service import validate_document as vd
    for d in pdfs:
        v = await vd(d, client, settings)
        print(f"\nVALIDATE {d['pdf_url']}\n  -> {v.get('verification_status')} pages={v.get('page_count')} "
              f"scanned={v.get('is_scanned')} hash={v.get('content_hash')}")
        if v.get("extracted_text"):
            print("  text:", v["extracted_text"][:200])


if __name__ == "__main__":
    asyncio.run(main())
