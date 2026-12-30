import httpx
import pytest

from app.discovery.cbse import CBSEAdapter
from app.discovery.cisce import CISCEAdapter
from app.discovery.gseb import GSEBAdapter
from app.query_parser import parse_query
from tests.conftest import fixture, make_settings, mock_client


@pytest.mark.asyncio
async def test_cbse_qp_archive_filters():
    client = mock_client({
        "https://www.cbse.gov.in/cbsenew/question-paper.html": (200, fixture("cbse_qp_archive.html")),
    })
    ad = CBSEAdapter(client, make_settings())
    docs = await ad.discover(parse_query("CBSE Class 10 Mathematics 2024"))
    urls = [d.pdf_url for d in docs]
    assert "https://www.cbse.gov.in/cbsenew/question-paper/2024/X/MATHEMATICS_STANDARD.zip" in urls
    assert "https://www.cbse.gov.in/cbsenew/question-paper/2024/X/MATHEMATICS_BASIC.zip" in urls
    assert all(d.document_type == "previous_year_question_paper" for d in docs)
    assert all(d.file_type == "zip" for d in docs)
    assert all(d.class_level == 10 and d.year == 2024 for d in docs)


@pytest.mark.asyncio
async def test_cbse_sqp_sample_vs_marking_scheme():
    client = mock_client({
        "https://cbseacademic.nic.in/SQP_CLASSX_2024-25.html": (200, fixture("cbse_sqp_classx.html")),
        "https://www.cbse.gov.in/cbsenew/question-paper.html": (200, fixture("cbse_qp_archive.html")),
    })
    ad = CBSEAdapter(client, make_settings())
    # explicit sample-paper query returns sample papers only (never conflated)
    docs = await ad.discover(parse_query("CBSE Class 10 Mathematics sample paper 2024"))
    types = {(d.document_type, d.pdf_url.rsplit("/", 1)[-1]) for d in docs}
    assert ("sample_paper", "MathsStandard-SQP.pdf") in types
    assert not any("Science" in d.pdf_url for d in docs)
    # explicit marking-scheme query returns the -MS.pdf, classified correctly
    docs2 = await ad.discover(parse_query("CBSE Class 10 Mathematics marking scheme 2024"))
    types2 = {(d.document_type, d.pdf_url.rsplit("/", 1)[-1]) for d in docs2}
    assert ("marking_scheme", "MathsStandard-MS.pdf") in types2


@pytest.mark.asyncio
async def test_cisce_sitemap_discovery_labels_specimen():
    client = mock_client({
        "https://cisce.org/wp-sitemap.xml": (200, fixture("cisce_sitemap_index.xml")),
        "https://cisce.org/wp-sitemap-posts-page-1.xml": (200, fixture("cisce_sitemap_pages.xml")),
        "https://cisce.org/specimen-question-papers-icse-class-x-2025/": (200, fixture("cisce_page.html")),
    })
    ad = CISCEAdapter(client, make_settings())
    docs = await ad.discover(parse_query("ICSE Class 10 Mathematics specimen 2025"))
    assert len(docs) == 1
    d = docs[0]
    assert d.document_type == "sample_paper"  # never previous-year
    assert d.subject == "Mathematics"
    assert d.year == 2025 and d.class_level == 10


@pytest.mark.asyncio
async def test_jee_main_year_page_discovery():
    from app.discovery.nta import NTAAdapter
    client = mock_client({
        "https://jeemain.nta.nic.in/": (200, fixture("jee_home.html")),
        "https://jeemain.nta.nic.in/question-papers-2025/": (200, fixture("jee_qp_2025.html")),
    })
    ad = NTAAdapter(client, make_settings())
    docs = await ad.discover(parse_query("JEE Main 2025"))
    titles = [d.title for d in docs]
    assert any("B Tech 28th Jan 2025" in t for t in titles)
    assert not any("Bulletin" in t for t in titles)  # notices dropped
    assert all(d.examination == "JEE Main" and d.year == 2025 for d in docs)


@pytest.mark.asyncio
async def test_jee_advanced_archive_discovery():
    from app.discovery.nta import NTAAdapter
    client = mock_client({
        "https://jeeadv.ac.in/archive.html": (200, fixture("jeeadv_archive.html")),
    })
    ad = NTAAdapter(client, make_settings())
    docs = await ad.discover(parse_query("JEE Advanced 2024"))
    assert len(docs) == 3  # 2024_1, 2024_2, AAT-2024 (2023 excluded by year)
    assert all(d.year == 2024 and d.document_type == "previous_year_question_paper" for d in docs)


@pytest.mark.asyncio
async def test_gseb_unavailable_is_graceful():
    client = mock_client({
        "https://questionbank.gseb.org/": (500, "Internal Server Error"),
    })
    ad = GSEBAdapter(client, make_settings())
    docs = await ad.discover(parse_query("GSEB Class 12 Accountancy question bank"))
    assert docs == []
    assert ad.last_status == "unavailable"
    assert ad.last_error  # honest reason recorded


@pytest.mark.asyncio
async def test_cbse_network_failure_graceful():
    def boom(request):
        raise httpx.ConnectError("refused", request=request)
    client = mock_client({"https://www.cbse.gov.in/": boom})
    ad = CBSEAdapter(client, make_settings())
    docs = await ad.discover(parse_query("CBSE Class 10 Mathematics 2024"))
    assert docs == []
    assert ad.last_status == "unavailable"
