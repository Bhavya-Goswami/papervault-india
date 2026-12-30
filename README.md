# PaperVault India — Live Paper Discovery Backend

Search engine backend that discovers previous-year examination papers from
**official** Indian board websites at query time, validates what it finds,
stores metadata in a database, and returns unified ranked results.

No frontend. No hardcoded/fabricated papers. Every document returned comes
from a live crawl of a registered official source (or from documents that
source previously delivered into the local DB).

## Verified live source behaviour (probed 2026-12-12)

| Source | Real structure found | Adapter behaviour |
|---|---|---|
| CBSE | `cbse.gov.in/cbsenew/question-paper.html` (~975 KB, ~1500 links). Previous papers are official **ZIP bundles**: `question-paper/2024/X/MATHEMATICS_STANDARD.zip`, compartment editions under `2024-COMPTT/`. Sample papers are direct PDFs on `cbseacademic.nic.in/SQP_CLASS(X\|XII)_2024-25.html` (`-SQP.pdf`, `-MS.pdf` marking scheme, `-PQ.pdf` practice). | QP adapter parses the archive table rows and path-encoded year/class/subject, filters before returning. SQP adapter fetches exactly the academic-year page for the query. ZIPs are recorded with `file_type="zip"` — never claimed to be PDFs. |
| GSEB | `www.gseb.org/` returns 200 but homepage has no PDF archive. `questionbank.gseb.org/` returned **HTTP 500** from the build network. | Adapter attempts the question bank, records the real failure in `/api/sources/status`, returns DB results gracefully. Bank documents are labelled `question_bank`, never previous-year papers. |
| CISCE | WordPress site. `wp-sitemap.xml → wp-sitemap-posts-page-1.xml` lists specimen pages (`/specimen-question-papers-icse-class-x-2025/` …) linking PDFs like `ICSE_2025_SPECIMEN_QP_MS_511_MAT_UPD.pdf`. | Adapter reads the **live sitemap** (no invented URLs), fetches matching pages, labels everything `sample_paper` (specimen ≠ previous year). |
| NTA | `nta.ac.in` links to per-exam portals (`jeemain.nta.nic.in`, `neet.nta.nic.in`, `cuet.nta.nic.in`). | Adapter follows the real portal link, shallow-crawls it collecting public PDFs, otherwise reports `partial` honestly. |

Verification states are kept distinct — a `.pdf` suffix proves nothing:
`discovered` → `reachable` → `validated` (real PDF parsed / ZIP magic ok) →
`verified_official` (validated **and** from an official domain).

## Architecture

```
app/
  main.py            FastAPI endpoints + logging + structured errors (no stack traces to clients)
  config.py          pydantic-settings, PAPERVAULT_ env prefix
  db.py / models.py  SQLAlchemy Paper model (SQLite default, PostgreSQL via DATABASE_URL)
  query_parser.py    board/class/subject/year/exam/medium/document-type extraction
  ranking.py         exact-match-weighted relevance ranking
  search_service.py  hybrid flow: DB → live discovery → persist → dedupe → merge → rank → paginate
  http_client.py     SSRF guard (scheme/port/DNS private-IP/metadata block), robots.txt,
                     allowlist, size limits, retries with backoff, per-host politeness
  pdf_processor.py   PyMuPDF validation/extraction; scanned PDFs flagged needs_OCR honestly
  cache.py           TTL cache for discovery results (PAPERVAULT_CACHE_TTL_SECONDS)
  discovery/
    base.py          BaseAdapter, generic polite crawler, DiscoveredDocument
    cbse.py  gseb.py  cisce.py  nta.py     one adapter per source (no universal scraper)
    registry.py      source catalog / adapter construction
tests/               offline tests (local HTML fixtures + generated PDFs, httpx.MockTransport)
scripts/manual_integration.py   optional LIVE check against real official sites
alembic/             migration scaffold (create_all fallback on startup for SQLite/dev)
```

## Setup

Requires Python 3.11+ (developed on 3.14). No paid services, no Docker needed.

```bash
cd papervault-india
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env        # optional; defaults work (SQLite)
```

PostgreSQL (optional): install the driver and point the URL at Postgres —
`PAPERVAULT_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/papervault`
(`pip install '.[postgres]'`). Tables are created on startup via SQLAlchemy;
for Alembic-managed deployments use `alembic upgrade head` (see `alembic/`).

Scrapy note: adapters are structured so a Scrapy spider can reuse the same
per-source parsing functions; the default crawler is httpx-based to keep the
dependency surface small and async-native.

## Run

```bash
.venv/bin/python -m uvicorn app.main:app --reload --port 8000
```

## API

| Endpoint | Description |
|---|---|
| `GET /api/search?q=CBSE+Class+10+Mathematics+2024` | Unified DB + live search. Optional filters: `board, class_level, subject, year, document_type, medium, examination_type, page, page_size, force_refresh` |
| `POST /api/search/refresh?q=...` | Same as search but bypasses discovery cache |
| `GET /api/papers/{id}` | One stored paper (404 structured if missing) |
| `GET /api/sources` | Source registry |
| `GET /api/sources/status` | Per-source crawl health (last success/error) |
| `GET /api/health` | App + DB health |

Example:

```bash
curl "http://localhost:8000/api/search?q=CBSE%20Class%2010%20Mathematics%202024"
```

```json
{
  "query": "CBSE Class 10 Mathematics 2024",
  "parsed_query": {"board": "CBSE", "class_level": 10, "subject": "Mathematics", "year": 2024, "...": "..."},
  "results": [
    {"id": 1, "title": "CBSE Class 10 Mathematics Standard Question Paper 2024",
     "board": "CBSE", "class_level": 10, "subject": "Mathematics Standard", "year": 2024,
     "document_type": "previous_year_question_paper", "file_type": "zip",
     "pdf_url": "https://www.cbse.gov.in/cbsenew/question-paper/2024/X/MATHEMATICS_STANDARD.zip",
     "verification_status": "discovered", "relevance_score": 82.0}
  ],
  "total": 2, "page": 1, "page_size": 20,
  "sources_attempted": [{"source": "CBSE Official Question Paper Archive", "status": "ok", "found": 2}],
  "live_discovery": true, "cache_hit": false
}
```

Document types are never conflated: `previous_year_question_paper`,
`sample_paper`, `question_bank`, `answer_key`, `marking_scheme`.

Hybrid behaviour: DB is queried first; live discovery runs concurrently per
source with a timeout (`PAPERVAULT_DISCOVERY_TIMEOUT_SECONDS`); a dead source
never fails the request. New documents are persisted and deduped by
normalized URL and content hash. PDFs are not downloaded on every search —
validation (`PAPERVAULT_VALIDATE_ON_DISCOVERY=true`, capped by
`PAPERVAULT_MAX_VALIDATE_PER_SEARCH`) or the manual script performs it.

## Tests

Automated tests are fully offline (fixtures + MockTransport, generated PDFs):

```bash
.venv/bin/python -m pytest -q
```

Live manual check (hits real cbse.gov.in / cisce.org / GSEB / NTA):

```bash
.venv/bin/python scripts/manual_integration.py "CBSE Class 10 Mathematics 2024"
.venv/bin/python scripts/manual_integration.py "ICSE Class 10 Mathematics 2025"
```

## Reliability & security

- SSRF: crawls only hit the trusted registry allowlist; DNS results are
  checked against private/loopback/link-local/reserved ranges; metadata
  endpoints blocked; http/https + standard ports only; redirects re-checked.
- robots.txt honoured (cached per host), per-host delay, visited-set loop
  prevention, page/depth caps, response-size limits, timeouts, retries with
  exponential backoff on 429/5xx.
- No auth/CAPTCHA/paywall bypass. Secrets only via env vars. API errors are
  structured JSON without stack traces; invalid inputs → 422.

## Known limitations (honest)

- CBSE previous papers are published as ZIP bundles (contain the PDFs);
  PaperVault records the official ZIP URL and validates ZIP magic when
  validation runs, but does not unzip every bundle during search.
- GSEB's question bank returned HTTP 500 at build time; until it serves
  again, GSEB live discovery reports unavailable (DB results still served).
- CISCE publishes specimen (sample) papers publicly; labelled as such.
- NTA paper availability varies by exam/portal; adapter reports `partial`
  when no public PDFs are linked.
- Scanned/image-only PDFs are flagged `is_scanned`/`requires_ocr` with empty
  extracted text rather than pretending OCR happened.
