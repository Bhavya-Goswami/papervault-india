from __future__ import annotations

import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from ..utils import is_document_url, normalize_url, classify_document_type, normalize_subject
from ..query_parser import ParsedQuery


@dataclass
class DiscoveredDocument:
    title: str
    board: str | None
    examination: str | None
    class_level: int | None
    subject: str | None
    year: int | None
    medium: str | None
    examination_type: str | None
    document_type: str
    source_name: str
    source_domain: str
    source_page_url: str
    pdf_url: str  # document URL (PDF, or official ZIP bundle where the board publishes ZIPs)
    file_type: str = "pdf"
    verification_status: str = "discovered"

    @property
    def normalized_url(self):
        return normalize_url(self.pdf_url)

    def to_dict(self):
        return {k: getattr(self, k) for k in self.__dataclass_fields__}


@dataclass
class SourceConfig:
    name: str
    domain: str
    website_url: str
    board: str
    supported_classes: list
    document_types: list
    enabled: bool = True
    allowed_domains: list = field(default_factory=list)  # incl. subdomains/cdn hosts in registry
    min_delay_seconds: float = 0.5


class BaseAdapter(ABC):
    config: SourceConfig

    def __init__(self, http_client, settings):
        self.http = http_client
        self.settings = settings
        self.last_status = "unknown"
        self.last_error: str | None = None
        self.last_success_at: datetime | None = None
        self.last_checked_at: datetime | None = None

    def relevant(self, p: ParsedQuery) -> bool:
        if not self.config.enabled:
            return False
        if p.board is None:
            return True
        return p.board == self.config.board

    @abstractmethod
    async def discover(self, query: ParsedQuery) -> list[DiscoveredDocument]:
        ...

    # ---- helpers ----
    async def fetch_html(self, url: str):
        if not await self.http.can_fetch(url):
            self.last_error = f"robots.txt disallows {url}"
            return None, url
        body, _ct, final, status = await self.http.get_bytes(url, self.settings.max_html_bytes)
        if status >= 400:
            raise RuntimeError(f"HTTP {status} for {url}")
        return body.decode("utf-8", errors="ignore"), final

    @staticmethod
    def soup(html: str) -> BeautifulSoup:
        return BeautifulSoup(html, "html.parser")

    @staticmethod
    def doc_links(soup, base_url: str):
        """Yield (absolute_url, link_text, row_context_text)."""
        seen = set()
        for a in soup.find_all("a", href=True):
            href = a["href"].strip()
            if not href or href.startswith(("javascript:", "mailto:", "#")):
                continue
            abs_url = urljoin(base_url, href)
            if not is_document_url(abs_url):
                continue
            if abs_url in seen:
                continue
            seen.add(abs_url)
            text = a.get_text(" ", strip=True)
            row = a.find_parent("tr")
            context = row.get_text(" ", strip=True) if row else ""
            if not context:
                parent = a.parent
                context = parent.get_text(" ", strip=True)[:300] if parent else ""
            yield abs_url, text, context

    async def crawl_generic(self, entry_urls, query: ParsedQuery, *,
                            document_type_hint=None, max_pages=None, max_depth=1):
        """Polite same-domain shallow crawl collecting document links whose
        context plausibly matches the query. Used where a board has no stable
        archive-page structure we can code to (GSEB question bank, NTA)."""
        max_pages = max_pages or self.settings.max_pages_per_source
        allowed = {d.lower() for d in (self.config.allowed_domains or [self.config.domain])}
        visited: set[str] = set()
        results: list[DiscoveredDocument] = []
        queue = [(u, 0) for u in entry_urls]
        errors = []
        while queue and len(visited) < max_pages:
            url, depth = queue.pop(0)
            norm = normalize_url(url)
            if norm in visited:
                continue
            visited.add(norm)
            host = (urlparse(url).hostname or "").lower()
            if not any(host == d or host.endswith("." + d) for d in allowed):
                continue
            try:
                html, final = await self.fetch_html(url)
            except Exception as e:  # graceful: record, continue with other pages
                errors.append(f"{url}: {type(e).__name__}: {e}")
                self.last_error = errors[-1]
                continue
            if html is None:
                continue
            soup = self.soup(html)
            for doc_url, link_text, context in self.doc_links(soup, final):
                hay = f"{context} {link_text} {doc_url}".lower()
                # keep only documents hosted on trusted domains (+ NIC S3 storage CDN)
                _host = (urlparse(doc_url).hostname or "").lower()
                if not (any(_host == d or _host.endswith("." + d) for d in allowed)
                        or _host.endswith(".s3waas.gov.in")):
                    continue
                # relevance judged on link text/context, NOT the URL path
                # (an uploads/2024/ folder must not fake a year match)
                text_hay = f"{context} {link_text}".lower()
                if query.year and str(query.year) not in text_hay \
                        and document_type_hint != "question_bank":
                    continue
                dtype = document_type_hint or classify_document_type(
                    f"{context} {link_text}", doc_url)
                if dtype == "unknown":
                    continue  # unclassifiable docs (bulletins, FAQs, notices) are not papers
                if query.subject and query.subject.lower() not in text_hay:
                    competitive_paper = query.examination_type == "competitive" \
                        and "question paper" in text_hay
                    if document_type_hint != "question_bank" and not competitive_paper \
                            and not any(k in text_hay for k in query.keywords
                                        if k not in ("jee", "neet", "cuet", "main", "nta")
                                        and not k.isdigit()):
                        continue
                title = (context[:160] or link_text or urlparse(doc_url).path.rsplit("/", 1)[-1])
                results.append(DiscoveredDocument(
                    title=re.sub(r"\s+", " ", title).strip()[:300],
                    board=self.config.board, examination=query.examination,
                    class_level=query.class_level,
                    subject=query.subject or extract_subject_from_text(hay),
                    year=query.year or extract_year(hay),
                    medium=query.medium, examination_type=query.examination_type or "board",
                    document_type=dtype, source_name=self.config.name,
                    source_domain=(urlparse(doc_url).hostname or "").lower(),
                    source_page_url=final, pdf_url=doc_url,
                    file_type="zip" if doc_url.lower().endswith(".zip") else "pdf"))
            if depth < max_depth:
                for a in soup.find_all("a", href=True):
                    href = a["href"].strip()
                    nxt = urljoin(final, href)
                    host2 = (urlparse(nxt).hostname or "").lower()
                    if any(host2 == d or host2.endswith("." + d) for d in allowed) \
                            and not is_document_url(nxt) \
                            and any(k in nxt.lower() for k in ("paper", "question", "bank", "archive", "old", "previous")):
                        queue.append((nxt, depth + 1))
        if errors and not results:
            self.last_status = "unavailable"
        return results

    def _ok(self):
        self.last_status = "ok"
        self.last_error = None
        self.last_success_at = datetime.now(timezone.utc)
        self.last_checked_at = self.last_success_at


def extract_year(text: str):
    m = re.search(r"\b(20[0-2][0-9])\b", text or "")
    return int(m.group(1)) if m else None


def extract_subject_from_text(text: str):
    for subj in ("Mathematics", "Physics", "Chemistry", "Biology", "English", "Hindi",
                 "Social Science", "Accountancy", "Economics", "History", "Geography"):
        if subj.lower() in (text or "").lower():
            return subj
    return None
