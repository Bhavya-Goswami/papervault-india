<p align="center">
  <img src="assets/readme/hero.webp" width="100%" alt="PaperVault India — live exam-paper discovery API for CBSE, CISCE, GSEB and NTA">
</p>

PaperVault India is a search backend for Indian board exam papers. Ask in plain
words — `CBSE Class 10 Mathematics 2024` — and it searches its database, crawls
the official board websites for fresh results, validates what it finds, stores
the metadata, and returns one ranked list.

No frontend. No hardcoded or fabricated papers: every result traces back to a
live crawl of a registered official source (or to documents that source
previously delivered into the local database).

## Quick start

Requires Python 3.11+ (developed on 3.14). SQLite by default, no paid services,
no Docker needed.

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
cp .env.example .env        # optional; defaults work (SQLite)
.venv/bin/python -m uvicorn app.main:app --reload --port 8000
```

```bash
curl "http://localhost:8000/api/search?q=CBSE%20Class%2010%20Mathematics%202024"
```

## What a search returns

A real response from the live server (probed 2026-12-31, trimmed to one of
the ten results):

```json
{
  "query": "CBSE Class 10 Mathematics 2024",
  "parsed_query": {"board": "CBSE", "class_level": 10, "subject": "Mathematics", "year": 2024, "examination_type": "board"},
  "results": [
    {
      "title": "CBSE Class 10 Mathematics Standard Question Paper 2024",
      "document_type": "previous_year_question_paper",
      "file_type": "zip",
      "source_domain": "www.cbse.gov.in",
      "pdf_url": "https://www.cbse.gov.in/cbsenew/question-paper/2024/X/MATHEMATICS_STANDARD.zip",
      "verification_status": "discovered",
      "relevance_score": 95.45
    }
  ],
  "total": 10,
  "sources_attempted": [{"source": "CBSE Official Question Paper Archive", "status": "ok", "found": 10}],
  "live_discovery": true,
  "cache_hit": false
}
```

That query answered `200 OK` in 1.83 s with `live_discovery: true`. A second
live query, `ICSE Class 10 Mathematics 2025`, returned 1 specimen paper in
2.44 s. The test suite runs 28 offline tests (`pytest`, no network).

## Sources

| Board | What is actually there | How PaperVault handles it |
|---|---|---|
| **CBSE** | Question-paper archive of official **ZIP bundles** (`question-paper/2024/X/MATHEMATICS_STANDARD.zip`) plus sample papers and marking schemes as direct PDFs on `cbseacademic.nic.in`. | Parses archive rows and path-encoded year/class/subject before returning. ZIPs are recorded as `file_type="zip"`, never claimed to be PDFs. Live probe 2026-12-31: ok, 10 found. |
| **CISCE** | WordPress sitemap lists specimen pages linking to PDFs such as `ICSE_2025_SPECIMEN_QP_MS_511_MAT_UPD.pdf`. | Reads the live sitemap (no invented URLs), labels everything `sample_paper` — specimen ≠ previous year. Live probe 2026-12-31: ok. |
| **GSEB** | Homepage has no PDF archive; `questionbank.gseb.org` returned HTTP 500 at build time (probed 2026-12-12). | Attempts the question bank, records the real failure in `/api/sources/status`, and serves stored results gracefully. Bank documents are labelled `question_bank`. |
| **NTA** | `nta.ac.in` links to per-exam portals (`jeemain`, `neet`, `cuet`). | Follows the real portal link, shallow-crawls it for public PDFs, otherwise reports `partial` honestly. |

Verification states stay distinct — a `.pdf` suffix proves nothing:
`discovered` → `reachable` → `validated` (real PDF parsed / ZIP magic ok) →
`verified_official` (validated **and** from an official domain).

Document types are never conflated: `previous_year_question_paper`,
`sample_paper`, `question_bank`, `answer_key`, `marking_scheme`.

## API

| Endpoint | Description |
|---|---|
| `GET /api/search?q=...` | Unified DB + live search. Optional filters: `board, class_level, subject, year, document_type, medium, examination_type, page, page_size, force_refresh` |
| `POST /api/search/refresh?q=...` | Same as search but bypasses the discovery cache |
| `GET /api/papers/{id}` | One stored paper (structured 404 if missing) |
| `GET /api/sources` | Source registry |
| `GET /api/sources/status` | Per-source crawl health (last success / error) |
| `GET /api/health` | App + database health |

The database is queried first; live discovery then runs concurrently per source
with a timeout, so a dead source never fails the request. New documents are
persisted and deduped by normalized URL and content hash.

## Security

- Crawls only hit the trusted registry allowlist. DNS results are checked
  against private, loopback, link-local, and reserved ranges; metadata
  endpoints are blocked; only http/https on standard ports; redirects are
  re-checked.
- `robots.txt` is honoured, with per-host delays, loop prevention, page and
  depth caps, response-size limits, and retries with backoff on 429/5xx.
- No auth/CAPTCHA/paywall bypass. Secrets stay in env vars. Errors are
  structured JSON without stack traces; invalid input → 422.

## Known limitations

- CBSE previous papers are published as ZIP bundles (contain the PDFs);
  PaperVault records and validates the official ZIP, but does not unzip every
  bundle during search.
- GSEB live discovery reports unavailable until its question bank serves
  again (stored DB results are still returned).
- NTA paper availability varies by exam and portal; the adapter reports
  `partial` when no public PDFs are linked.
- Scanned or image-only PDFs are flagged `is_scanned` / `requires_ocr` with
  empty extracted text rather than pretending OCR happened.

## For developers

Project layout, configuration, PostgreSQL/Alembic notes, the manual live
integration script, and the full security notes live in
[docs/DEVELOPMENT.md](docs/DEVELOPMENT.md).
