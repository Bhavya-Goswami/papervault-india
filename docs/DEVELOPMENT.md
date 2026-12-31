# PaperVault India — developer notes

The root [README](../README.md) is the user-facing tour. This file keeps the
maintainer details: project layout, configuration, database options, and the
long-form reliability notes.

## Architecture

```text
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

## Database options

SQLite is the default and needs no setup. For PostgreSQL, install the extra
driver and point `PAPERVAULT_DATABASE_URL` at your instance:

```bash
pip install '.[postgres]'
export PAPERVAULT_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/papervault
```

Tables are created on startup via SQLAlchemy; for Alembic-managed deployments
use `alembic upgrade head` (see `alembic/`).

## Configuration

All settings use the `PAPERVAULT_` env prefix — see `.env.example` for the
full list and defaults (`live discovery`, discovery timeout, validation
on discovery, cache TTL, HTTP timeout, crawl limits, database URL).

Scrapy note: adapters are structured so a Scrapy spider can reuse the same
per-source parsing functions; the default crawler is httpx-based to keep the
dependency surface small and async-native.

## Hybrid search behaviour

DB is queried first; live discovery runs concurrently per source with a
timeout (`PAPERVAULT_DISCOVERY_TIMEOUT_SECONDS`); a dead source never fails
the request. New documents are persisted and deduped by normalized URL and
content hash. PDFs are not downloaded on every search — validation
(`PAPERVAULT_VALIDATE_ON_DISCOVERY=true`, capped by
`PAPERVAULT_MAX_VALIDATE_PER_SEARCH`) or the manual script performs it.

## Reliability & security

- SSRF: crawls only hit the trusted registry allowlist; DNS results are
  checked against private/loopback/link-local/reserved ranges; metadata
  endpoints blocked; http/https + standard ports only; redirects re-checked.
- robots.txt honoured (cached per host), per-host delay, visited-set loop
  prevention, page/depth caps, response-size limits, timeouts, retries with
  exponential backoff on 429/5xx.
- No auth/CAPTCHA/paywall bypass. Secrets only via env vars. API errors are
  structured JSON without stack traces; invalid inputs → 422.

## Tests

Automated tests are fully offline (fixtures + MockTransport, generated PDFs):

```bash
.venv/bin/python -m pytest -q
```

Live manual check (hits real cbse.gov.in / cisce.org / GSEB / NTA; not part of
the automated suite):

```bash
.venv/bin/python scripts/manual_integration.py "CBSE Class 10 Mathematics 2024"
.venv/bin/python scripts/manual_integration.py "ICSE Class 10 Mathematics 2025"
```
