"""CISCE adapter — real structure verified live 2026-12-12.

cisce.org is WordPress. Its sitemap index (wp-sitemap.xml ->
wp-sitemap-posts-page-1.xml) lists specimen-paper pages such as
  /specimen-question-papers-icse-class-x-2025/
  /specimen-question-papers-isc-class-xii-2024/
Those pages link PDFs under /wp-content/uploads/... e.g.
  ICSE_2025_SPECIMEN_QP_MS_511_MAT_UPD.pdf  (QP + marking scheme combined)
We discover slugs from the LIVE sitemap (no invented URLs), fetch matching
pages only, and label everything sample_paper/specimen — never previous-year.
Subject-code mapping keeps unknown codes honest (raw code retained).
"""
from __future__ import annotations

import re
from urllib.parse import urlparse

from .base import BaseAdapter, DiscoveredDocument, SourceConfig
from ..query_parser import ParsedQuery

SITEMAP_INDEX = "https://cisce.org/wp-sitemap.xml"

CODE_SUBJECT = {
    "MAT": "Mathematics", "PHY": "Physics", "CHE": "Chemistry", "BIO": "Biology",
    "ENG1": "English Language", "ENG2": "English Literature", "HIN": "Hindi",
    "ECO": "Economics", "COM": "Commerce", "ACC": "Accountancy",
    "HCG1": "History Civics Geography (Paper 1)", "HCG2": "History Civics Geography (Paper 2)",
    "SCI1": "Physics", "SCI2": "Chemistry", "SCI3": "Biology", "CST": "Computer Science",
}


class CISCEAdapter(BaseAdapter):
    config = SourceConfig(
        name="CISCE Official (cisce.org)", domain="cisce.org",
        website_url="https://cisce.org/", board="CISCE",
        supported_classes=[9, 10, 11, 12],
        document_types=["sample_paper"],
        allowed_domains=["cisce.org"], min_delay_seconds=1.0)

    async def discover(self, p: ParsedQuery):
        errors = []
        # 1) sitemap index -> page sitemaps (bounded)
        try:
            xml, _ = await self.fetch_html(SITEMAP_INDEX)
            if xml is None:
                return []
            sitemaps = re.findall(r"<loc>(https://cisce\.org/wp-sitemap-posts-page-\d+\.xml)</loc>", xml)
            page_urls: list[str] = []
            for sm in sitemaps[:2]:
                try:
                    x, _ = await self.fetch_html(sm)
                    if x:
                        page_urls += re.findall(r"<loc>([^<]+)</loc>", x)
                except Exception as e:
                    errors.append(f"{sm}: {e}")
        except Exception as e:
            self.last_status = "unavailable"
            self.last_error = f"CISCE sitemap: {type(e).__name__}: {e}"
            return []
        # 2) pick specimen pages matching examination/class/year
        targets = []
        for u in page_urls:
            lu = u.lower()
            if "specimen" not in lu:
                continue
            if p.examination == "ICSE" and "icse" not in lu:
                continue
            if p.examination == "ISC" and "isc" not in lu and "isc-" not in lu:
                continue
            if p.class_level == 10 and "class-x" not in lu and "class-x-" not in lu and "-x-" not in lu:
                # slug ends class-x-YYYY
                if not re.search(r"class-x-\d{4}", lu):
                    continue
            if p.class_level == 12 and "class-xii" not in lu:
                continue
            if p.class_level == 11 and "class-xi" not in lu:
                continue
            if p.class_level == 9 and "class-ix" not in lu:
                continue
            if p.year and str(p.year) not in lu:
                continue
            targets.append(u)
            if len(targets) >= 2:
                break
        results = []
        for page in targets[:2]:
            try:
                results += await self._discover_page(page, p)
            except Exception as e:
                errors.append(f"{page}: {type(e).__name__}: {e}")
        if results:
            self._ok()
        elif errors:
            self.last_status = "unavailable"
            self.last_error = "; ".join(errors)
        return results

    async def _discover_page(self, page_url: str, p: ParsedQuery):
        html, final = await self.fetch_html(page_url)
        if html is None:
            return []
        soup = self.soup(html)
        yr = p.year
        m = re.search(r"-(\d{4})/?$", page_url)
        if m:
            yr = int(m.group(1))
        out = []
        for doc_url, link_text, context in self.doc_links(soup, final):
            fname = urlparse(doc_url).path.rsplit("/", 1)[-1]
            # require specimen/QP evidence in the filename or link text itself
            # (parent context can be a whole page listing many documents)
            if "specimen" not in fname.lower() and "specimen" not in link_text.lower() \
                    and "qp" not in fname.lower():
                continue
            code_match = re.search(r"_(\d{3})_([A-Z]{2,5}\d?)", fname)
            code = code_match.group(2) if code_match else None
            subject = CODE_SUBJECT.get(code) if code else None
            if p.subject:
                hay = f"{fname.lower()} {(subject or '').lower()} {(code or '').lower()}"
                aliases = [p.subject.lower()] + (
                    ["mat"] if "math" in p.subject.lower() else [])
                if not any(a in hay for a in aliases):
                    continue
            title = link_text if link_text and link_text.lower() not in ("download", "click here") else \
                f"CISCE {p.examination or 'ICSE/ISC'} {yr or ''} Specimen Question Paper" \
                + (f" — {subject}" if subject else f" ({fname})")
            out.append(DiscoveredDocument(
                title=title,
                board="CISCE", examination=p.examination,
                class_level=p.class_level, subject=subject or (f"Subject code {code}" if code else p.subject),
                year=yr, medium=p.medium, examination_type="board",
                document_type="sample_paper", source_name=self.config.name,
                source_domain="cisce.org", source_page_url=final,
                pdf_url=doc_url, file_type="pdf"))
        return out
