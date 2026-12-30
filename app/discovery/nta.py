"""NTA adapter (extensible) — real structure verified live 2026-12-12.

Portals (linked from nta.ac.in): jeemain.nta.nic.in, neet.nta.nic.in,
cuet.nta.nic.in. WordPress-based. Verified patterns:
- JEE: homepage links /question-papers-2025/ (table of B Tech/B Arch
  shift PDFs) and /2026-archive/; /document-category/archive/ paginates
  older notices incl. "Display of Provisional Answer Keys and Question
  Paper with Recorded Responses …" PDFs. Archive pages repeat a sticky
  latest-papers block, so entries are deduped by URL.
- CUET: /document-category/2025-archive/ style year categories.
- JEE Advanced: jeeadv.ac.in/archive.html lists past_qps/{TYPE}-{YEAR}.pdf.

Strategy: harvest URL *patterns* from the live portal homepage, instantiate
them for the query year, and only use pages that actually return 200 and
parse into real paper links. Notices/bulletins/FAQs are dropped — never
mislabelled as papers. Papers stay `partial` (honest) when a portal simply
does not publish that year.
"""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from .base import BaseAdapter, DiscoveredDocument, SourceConfig
from ..query_parser import ParsedQuery

EXAM_HOSTS = {
    "JEE": "jeemain.nta.nic.in", "JEE Main": "jeemain.nta.nic.in",
    "JEE Advanced": "jeeadv.ac.in",
    "NEET": "neet.nta.nic.in", "CUET": "cuet.nta.nic.in",
}
NOTICE_WORDS = ("application form", "advisory", "information bulletin", "faq",
                "correction in particulars", "timetable", "registration",
                "inviting online", "extension", "city intimation",
                "admit card", "re-opening", "public notice")


class NTAAdapter(BaseAdapter):
    config = SourceConfig(
        name="NTA Official", domain="nta.ac.in",
        website_url="https://nta.ac.in/", board="NTA",
        supported_classes=[],
        document_types=["previous_year_question_paper", "answer_key"],
        allowed_domains=["nta.ac.in", "nta.nic.in", "jeemain.nta.nic.in",
                         "neet.nta.nic.in", "cuet.nta.nic.in", "exams.nta.ac.in",
                         "jeeadv.ac.in", "s3waas.gov.in"],
        min_delay_seconds=1.0)

    def relevant(self, p: ParsedQuery) -> bool:
        if not self.config.enabled:
            return False
        return p.board == "NTA" or (p.examination or "") in EXAM_HOSTS

    async def discover(self, p: ParsedQuery):
        exam = p.examination if p.examination in EXAM_HOSTS else "JEE Main"
        host = EXAM_HOSTS[exam]
        base = f"https://{host}/"
        if exam == "JEE Advanced":
            results = await self._discover_jeeadv(p)
        else:
            results = await self._discover_portal(p, exam, host, base)
        for r in results:
            r.examination = exam
            r.class_level = None
        if results:
            self._ok()
        else:
            self.last_status = "partial"
            self.last_error = (f"NTA: no publicly linked {exam} paper PDFs for "
                               f"{p.year or 'any year'} found on {base} at crawl time "
                               f"(portals publish inconsistently).")
        return results

    # ---------- generic portal (JEE Main / NEET / CUET) ----------
    async def _discover_portal(self, p, exam, host, base):
        results: list[DiscoveredDocument] = []
        seen_urls: set[str] = set()
        patterns: set[str] = set()
        archive_urls: list[str] = []
        # 1) homepage: harvest paper/archive URL patterns + latest-papers block
        try:
            html, final = await self.fetch_html(base)
        except Exception:
            html, final = None, base
        if html:
            soup = self.soup(html)
            results += self._parse_paper_links(soup, final, p, exam, seen_urls)
            for a in soup.find_all("a", href=True):
                href = a["href"].strip()
                if not href or href.startswith("#"):
                    continue
                abs_url = urljoin(final, href)
                if (urlparse(abs_url).hostname or "").lower() != host:
                    continue
                path = urlparse(abs_url).path
                if re.search(r"question-papers-\d{4}", path):
                    patterns.add(re.sub(r"\d{4}", "{year}", path))
                if re.search(r"/\d{4}-archive", path):
                    patterns.add(re.sub(r"\d{4}", "{year}", path))
                if re.search(r"document-category/\d{4}-archive", path):
                    patterns.add(re.sub(r"\d{4}", "{year}", path))
                if re.search(r"/archive/?$", path) or "document-category/archive" in path:
                    if abs_url not in archive_urls:
                        archive_urls.append(abs_url)
        # 2) year-specific pages instantiated from harvested patterns
        if p.year:
            for pat in sorted(patterns):
                url = base.rstrip("/") + pat.format(year=p.year)
                try:
                    page_html, page_final = await self.fetch_html(url)
                except Exception:
                    continue  # pattern only used if the page really exists
                if page_html:
                    results += self._parse_paper_links(
                        self.soup(page_html), page_final, p, exam, seen_urls)
        # 3) archive pagination only if year pages found nothing (older years
        #    live here; bounded and stops after 2 stagnant pages)
        if not results:
            for arch in archive_urls[:1]:
                page_url = arch if arch.endswith("/") else arch + "/"
                stale = 0
                for pg in range(1, 7):
                    url = page_url if pg == 1 else f"{page_url}page/{pg}/"
                    try:
                        page_html, page_final = await self.fetch_html(url)
                    except Exception:
                        break
                    if not page_html:
                        break
                    before = len(results)
                    results += self._parse_paper_links(
                        self.soup(page_html), page_final, p, exam, seen_urls)
                    if len(results) == before:
                        stale += 1
                        if stale >= 2:
                            break
                    else:
                        stale = 0
                    if results and not p.year:
                        break
        return results

    def _parse_paper_links(self, soup, page_url, p, exam, seen_urls):
        out = []
        for doc_url, link_text, context in self.doc_links(soup, page_url):
            if doc_url in seen_urls:
                continue
            title = re.sub(r"\s+", " ", (link_text or "").strip())
            if title.lower() in ("view", "download", "click here", "view pdf", "") or len(title) < 4:
                # table rows: link says "View", paper name is in the row text
                cand = re.sub(r"^\d+\s+", "", context)
                cand = re.sub(r"\s+(View|Download|Click here)\s*$", "", cand, flags=re.I).strip()
                if cand:
                    title = cand
            low = f"{title} {context}".lower()
            # classify from the actual link text / row text, never the URL alone
            if re.search(r"b\.?\s?tech|b\.?\s?arch|b\.?\s?planning", title, re.I):
                dtype = "previous_year_question_paper"
            elif "question paper" in low and "answer key" not in low:
                dtype = "previous_year_question_paper"
            elif "question paper" in low and "answer key" in low:
                dtype = "previous_year_question_paper"  # QP-with-recorded-responses PDF; title preserved verbatim
            elif "answer key" in low:
                dtype = "answer_key"
            else:
                continue
            if any(w in low for w in NOTICE_WORDS) and dtype == "previous_year_question_paper" \
                    and "recorded response" not in low and not re.search(r"b\.?\s?tech|b\.?\s?arch", title, re.I):
                continue
            year_m = re.search(r"\b(20\d\d)\b", f"{title} {context}")
            year = int(year_m.group(1)) if year_m else p.year
            if p.year and year_m and int(year_m.group(1)) != p.year:
                continue
            if p.year and not year_m and exam != "JEE Main":
                continue
            subject = None
            if re.search(r"b\.?\s?tech", title, re.I):
                subject = "Physics, Chemistry and Mathematics (combined)"
            seen_urls.add(doc_url)
            out.append(DiscoveredDocument(
                title=f"{exam} {title}".strip() if title else f"{exam} Question Paper {year or ''}",
                board="NTA", examination=exam, class_level=None,
                subject=subject, year=year, medium=None,
                examination_type="competitive", document_type=dtype,
                source_name=self.config.name,
                source_domain=(urlparse(doc_url).hostname or "").lower(),
                source_page_url=page_url, pdf_url=doc_url, file_type="pdf"))
        return out

    # ---------- JEE Advanced (IIT) ----------
    async def _discover_jeeadv(self, p):
        try:
            html, final = await self.fetch_html("https://jeeadv.ac.in/archive.html")
        except Exception:
            return []
        if not html:
            return []
        out, seen = [], set()
        for doc_url, link_text, context in self.doc_links(self.soup(html), final):
            # verified patterns: past_qps/2024_1.pdf, 2019_1_English.pdf, AAT-2024.pdf
            m = re.search(r"/past_qps/(?P<year>\d{4})_(?P<paper>\d)(?:_[A-Za-z]+)?\.pdf$", doc_url, re.I)
            m2 = re.search(r"/past_qps/(?P<kind>[A-Za-z]+)-(?P<year>\d{4})\.pdf$", doc_url, re.I)
            if not m and not m2:
                continue
            if m:
                year, label = int(m.group("year")), f"Paper {m.group('paper')}"
            else:
                year, label = int(m2.group("year")), m2.group("kind").upper()
            if p.year and year != p.year:
                continue
            if doc_url in seen:
                continue
            seen.add(doc_url)
            out.append(DiscoveredDocument(
                title=f"JEE Advanced {label} Question Paper {year}",
                board="NTA", examination="JEE Advanced", class_level=None,
                subject=None, year=year, medium=None, examination_type="competitive",
                document_type="previous_year_question_paper",
                source_name="JEE Advanced (IIT) Official Archive",
                source_domain="jeeadv.ac.in", source_page_url=final,
                pdf_url=doc_url, file_type="pdf"))
        return out
