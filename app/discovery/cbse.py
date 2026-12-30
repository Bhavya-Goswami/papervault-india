"""CBSE adapter — real structure verified live 2026-12-12.

Previous-year papers: https://www.cbse.gov.in/cbsenew/question-paper.html
  ~975 KB page, ~1500 links. Official bundles are ZIP files, path-encoded:
  question-paper/{YEAR}[-COMPTT]/{X|XII}/{SUBJECT}.zip
  e.g. question-paper/2024/X/MATHEMATICS_STANDARD.zip
  Table rows carry subject name + file size before the Download link.
  We record the ZIP as the document URL (honest file_type='zip'); we do
  NOT claim it is a PDF and do NOT mark it verified from the extension.

Sample papers (direct PDFs): cbseacademic.nic.in SQP_CLASSX_2024-25.html
  links like web_material/SQP/ClassX_2024_25/MathsStandard-SQP.pdf (paper)
  and -MS.pdf (marking scheme), -PQ.pdf (practice questions).
"""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from .base import BaseAdapter, DiscoveredDocument, SourceConfig
from ..query_parser import ParsedQuery
from ..utils import normalize_subject

QP_ARCHIVE = "https://www.cbse.gov.in/cbsenew/question-paper.html"
SQP_BASE = "https://cbseacademic.nic.in/"
ROMAN_CLASS = {"X": 10, "XII": 12}

QP_URL_RE = re.compile(
    r"question-paper/(?P<year>\d{4})(?P<comptt>-COMPTT)?/(?P<cls>X|XII)/(?P<file>[^/]+?)\.(?P<ext>zip|pdf)$", re.I)


class CBSEAdapter(BaseAdapter):
    config = SourceConfig(
        name="CBSE Official Question Paper Archive", domain="cbse.gov.in",
        website_url="https://www.cbse.gov.in/", board="CBSE",
        supported_classes=[10, 12],
        document_types=["previous_year_question_paper", "sample_paper", "marking_scheme"],
        allowed_domains=["cbse.gov.in", "cbseacademic.nic.in"],
        min_delay_seconds=1.0)

    async def discover(self, p: ParsedQuery) -> list[DiscoveredDocument]:
        results: list[DiscoveredDocument] = []
        errors = []
        # 1) Previous-year archive (ZIP bundles + any PDFs)
        if p.document_type in (None, "previous_year_question_paper"):
            try:
                results += await self._discover_qp_archive(p)
            except Exception as e:
                errors.append(f"CBSE QP archive: {type(e).__name__}: {e}")
        # 2) Sample papers / marking schemes (direct PDFs) when asked, or always
        #    as a secondary source only if the query year/class is known so we
        #    fetch exactly one SQP page instead of guessing archives.
        if p.document_type in (None, "sample_paper", "marking_scheme") and p.class_level in (10, 12) and p.year:
            try:
                results += await self._discover_sqp(p)
            except Exception as e:
                errors.append(f"CBSE SQP: {type(e).__name__}: {e}")
        if results and errors:
            self._ok()
            self.last_status = "partial"
            self.last_error = "; ".join(errors)
        elif results:
            self._ok()
        elif errors:
            self.last_status = "unavailable"
            self.last_error = "; ".join(errors)
        # dedupe preserving order
        seen, out = set(), []
        for r in results:
            if r.normalized_url not in seen:
                seen.add(r.normalized_url)
                out.append(r)
        return out

    async def _discover_qp_archive(self, p: ParsedQuery):
        html, final = await self.fetch_html(QP_ARCHIVE)
        if html is None:
            return []
        soup = self.soup(html)
        out = []
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            m = QP_URL_RE.search(href)
            if not m:
                continue
            year = int(m.group("year"))
            comptt = bool(m.group("comptt"))
            cls = ROMAN_CLASS[m.group("cls").upper()]
            fname = m.group("file")
            # filters BEFORE emitting: search must not return 1500 rows
            if p.year and year != p.year:
                continue
            if p.class_level and cls != p.class_level:
                continue
            if p.examination_type == "compartment" and not comptt:
                continue
            if p.examination_type not in (None, "compartment") and comptt:
                continue
            subject_raw = fname.replace("_", " ").replace("%20", " ")
            if p.subject:
                hay = f"{subject_raw} {fname}".lower()
                keys = [p.subject.lower(), p.subject.lower().replace("mathematics", "math")]
                if "mathematics" in p.subject.lower():
                    keys += ["maths", "mathematics"]
                if not any(k in hay for k in keys):
                    continue
            row = a.find_parent("tr")
            row_text = row.get_text(" ", strip=True) if row else ""
            # subject cell is the text before "Download" in the row
            subject_cell = re.sub(r"\s*Download.*$", "", row_text).strip()
            subject = normalize_subject(subject_cell or subject_raw)
            abs_url = urljoin(final, href)
            out.append(DiscoveredDocument(
                title=f"CBSE Class {cls} {subject or subject_raw.title()} Question Paper {year}"
                      + (" (Compartment)" if comptt else ""),
                board="CBSE", examination=p.examination or "CBSE Board Examination",
                class_level=cls, subject=subject, year=year, medium=p.medium,
                examination_type="compartment" if comptt else "board",
                document_type="previous_year_question_paper",
                source_name=self.config.name,
                source_domain=(urlparse(abs_url).hostname or "").lower(),
                source_page_url=final, pdf_url=abs_url,
                file_type=m.group("ext").lower()))
        return out

    async def _discover_sqp(self, p: ParsedQuery):
        # academic-year slug: year 2024 -> 2024-25 page (verified pattern)
        cls_part = "CLASSX" if p.class_level == 10 else "CLASSXII"
        slug = f"SQP_{cls_part}_{p.year}-{str(p.year + 1)[-2:]}.html"
        page_url = urljoin(SQP_BASE, slug)
        html, final = await self.fetch_html(page_url)
        if html is None:
            return []
        soup = self.soup(html)
        out = []
        for doc_url, link_text, context in self.doc_links(soup, final):
            low = doc_url.lower()
            if "-sqp" in low:
                dtype = "sample_paper"
            elif "-ms" in low:
                dtype = "marking_scheme"
            elif "-pq" in low:
                dtype = "question_bank"  # practice questions, labelled as such
            else:
                continue
            if p.document_type and dtype != p.document_type:
                continue
            fname = urlparse(doc_url).path.rsplit("/", 1)[-1]
            subj_part = re.sub(r"-(sqp|ms|pq)\.pdf$", "", fname, flags=re.I)
            subj_part = re.sub(r"(?<!^)(?=[A-Z])", " ", subj_part).replace("_", " ")
            if p.subject:
                hay = f"{fname} {subj_part}".lower().replace(" ", "")
                want = p.subject.lower().replace(" ", "")
                aliases = [want]
                if "mathematics" in want:
                    aliases += ["mathsstandard", "mathsbasic", "maths"]
                if not any(a in hay for a in aliases):
                    continue
            out.append(DiscoveredDocument(
                title=f"CBSE Class {p.class_level} {p.subject or subj_part} "
                      f"{'Sample Paper' if dtype=='sample_paper' else 'Marking Scheme' if dtype=='marking_scheme' else 'Practice Questions'} {p.year}-{str(p.year+1)[-2:]}",
                board="CBSE", examination="CBSE Sample Question Paper",
                class_level=p.class_level, subject=p.subject or normalize_subject(subj_part),
                year=p.year, medium=p.medium, examination_type="board",
                document_type=dtype, source_name="CBSE Academic (SQP)",
                source_domain=(urlparse(doc_url).hostname or "").lower(),
                source_page_url=final, pdf_url=doc_url, file_type="pdf"))
        return out
