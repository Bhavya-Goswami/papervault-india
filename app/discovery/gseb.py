"""GSEB adapter.

Verified live 2026-12-12: https://www.gseb.org/ returns 200 but its homepage
contains no document links (only sub-portal links). https://questionbank.gseb.org/
returned HTTP 500 from our probe network at build time — this adapter therefore
attempts the question-bank host, records the actual failure in source status,
and returns [] gracefully rather than inventing paper URLs. When the bank is
reachable, documents found there are labelled question_bank (never
previous-year papers).
"""
from __future__ import annotations

from .base import BaseAdapter, SourceConfig
from ..query_parser import ParsedQuery

QUESTION_BANK = "https://questionbank.gseb.org/"
GSEB_HOME = "https://www.gseb.org/"


class GSEBAdapter(BaseAdapter):
    config = SourceConfig(
        name="GSEB Official", domain="gseb.org",
        website_url="https://www.gseb.org/", board="GSEB",
        supported_classes=[10, 12],
        document_types=["question_bank", "previous_year_question_paper"],
        allowed_domains=["gseb.org", "questionbank.gseb.org"],
        min_delay_seconds=1.0)

    async def discover(self, p: ParsedQuery):
        results = []
        errors = []
        try:
            # Question-bank host first; homepage as fallback (in case GSEB
            # ever posts papers there — verified none as of 2026-12-12).
            results += await self.crawl_generic(
                [QUESTION_BANK, GSEB_HOME], p, document_type_hint="question_bank",
                max_depth=1, max_pages=min(self.settings.max_pages_per_source, 6))
        except Exception as e:
            errors.append(f"GSEB question bank: {type(e).__name__}: {e}")
        if results:
            self._ok()
        else:
            self.last_status = "unavailable"
            note = "; ".join(errors) or self.last_error or \
                "GSEB question bank returned no documents (HTTP error or empty listing at crawl time)"
            self.last_error = f"GSEB: {note}. Homepage https://www.gseb.org/ has no public PDF archive links."
        return results
