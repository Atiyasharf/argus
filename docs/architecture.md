# Architecture

Status: Phase 2 (Core Engine MVP). Covers `engine/`, `api/`, `policies/`, and `deploy/` as of commit `49b2453`.

## Overview

Argus scans a piece of text — submitted directly, extracted from an uploaded file, or read from a
database table — and returns two things for it:

1. **Matches**: spans of text that look like a Pakistan-specific identifier or generic PII, each with a
   detector type, its location, and a confidence level.
2. **Classification**: a sensitivity tier (`public` / `internal` / `confidential` / `restricted`) derived
   from those matches, both per-match and rolled up to a single overall tier for the whole input.

Three pipeline stages, each a separate package under `engine/`, composed by a thin FastAPI layer:

```
   source                detect                 classify              respond
┌───────────┐      ┌──────────────────┐    ┌───────────────────┐   ┌─────────────┐
│  raw text │─────▶│ engine/detectors │───▶│   engine/policy    │──▶│  api/main   │
│ uploaded  │      │  (regex + check- │    │ (detector → tier,  │   │  (FastAPI   │
│  file     │─────▶│   sum/context →  │    │  per-match, then   │   │  request/   │
│ DB table  │      │   confidence)     │    │  overall rollup)   │   │  response)  │
└───────────┘      └──────────────────┘    └───────────────────┘   └─────────────┘
        ▲
        │
 engine/connectors
 (file.py, db.py — turn a source into plain text or row/column values)
```

## Repo layout

```
engine/
  detectors/      cnic.py, iban_pk.py, ntn.py, mobile.py, base.py
  connectors/      file.py, db.py
  policy/           engine.py (Tier, load_policy_pack, classify_matches, overall_tier)
  tests/            one test file per detector/connector/policy module
api/
  main.py           FastAPI app: /health, /scan, /scan/file, /scan/db
  tests/
policies/
  default.yaml      the only pack that exists today
deploy/
  docker-compose.dev.yml   api + postgres + redis
  api.Dockerfile
scripts/
  check_licenses.py  fails the build on a GPL/AGPL dependency
```

`dashboard/` (React admin UI) and Helm/K8s deploy manifests are placeholders — explicitly out of scope
until a later phase.

## Detectors (`engine/detectors/`)

Each detector is a standalone module exposing `detect(text: str) -> list[Match]`. A `Match`
(`engine/detectors/base.py`) carries `detector`, `text`, `start`, `end`, `confidence`, and a free-form
`metadata` dict. Detectors run independently and are never deduplicated against each other — if two
detectors both match overlapping spans of the same text, both matches are returned (see
[Known behaviors](#known-behaviors) below).

| Detector | Format | Validation | High confidence requires |
|---|---|---|---|
| `CNIC` | `XXXXX-XXXXXXX-X` | No single digit repeated 13x, region code (first digit) ≠ 0 | "CNIC" / "identity card" nearby |
| `IBAN_PK` | `PK` + 2 + 4 letters + 16 digits | Real ISO 13616 mod-97 checksum | "IBAN" / "account number" nearby |
| `NTN` | 7 digits [+ check digit] | Weighted check-digit (heuristic — FBR publishes no official algorithm) | "NTN" / "FBR" nearby |
| `MOBILE_PK` | `03XX-XXXXXXX` / `+923XX-XXXXXXX` | PTA operator prefix in range 300–349 | "mobile" / "call" / "WhatsApp" nearby |

**Confidence** is always one of `low` / `medium` / `high`, assigned by the same three-tier rule across
all four detectors:

- format match only → `low`
- format match + passing structural/checksum validation → `medium`
- a context keyword (e.g. "CNIC", "IBAN") appears within a 40-character window of the match → `high`,
  regardless of whether validation passed

`engine/detectors/__init__.py` exposes `detect_all(text) -> list[Match]`, which runs every detector and
merges the results, sorted by start offset. This is what `api/main.py` calls for every scan.

## Connectors (`engine/connectors/`)

Connectors turn a source into something `detect_all` can run on; they contain no detection logic
themselves.

- **`file.py`** — `extract_text(filename, content: bytes) -> str`. Supports `.txt` and `.csv` only
  (plain-text-extractable formats); raises `ValueError` for anything else or for undecodable bytes. PDF/
  DOCX/image extraction is a later-phase connector.
- **`db.py`** — Postgres via `asyncpg`.
  - `validate_identifier(name)` — the actual SQL-injection guard. asyncpg can parameterize query
    *values* but not table/column *identifiers*, so every identifier is checked against
    `^[A-Za-z_][A-Za-z0-9_]*$` before it's ever interpolated into a query string.
  - `discover_text_columns(conn, table)` — if the caller doesn't specify columns, queries
    `information_schema.columns` for `text`/`character varying`/`character` columns.
  - `fetch_rows` / `scan_rows` — deliberately split: `fetch_rows` does the I/O (asyncpg), `scan_rows` is
    a pure function over plain dicts (`row.get(column)` → `detect_all(str(value))`), so the actual
    matching logic is unit-testable without a live database.
  - `scan_table` glues the two together and is what `api/main.py` calls.

## Policy engine (`engine/policy/`)

Maps each match's detector type to a sensitivity tier, using a "policy pack" — a YAML file under
`policies/`.

```yaml
# policies/default.yaml
tiers:
  CNIC: restricted
  IBAN_PK: restricted
  NTN: confidential
  MOBILE_PK: internal
```

- `load_policy_pack(name="default")` reads and validates a pack, cached with `functools.lru_cache` so the
  YAML is only parsed once per process.
- `classify_matches(matches, policy="default") -> list[Tier]` — one tier per match, **independent of
  confidence**. This was a deliberate choice: a detector type's sensitivity doesn't change just because a
  given match is less certain — confidence and sensitivity are orthogonal signals.
- A detector type the pack doesn't mention (e.g. a new detector nobody has classified yet) **fails closed
  to `restricted`**, not `public` — an unclassified match is treated as maximally sensitive by default.
- `overall_tier(tiers) -> Tier` — the document-level rollup: the single highest tier among all matches,
  or `public` if there were none.

Only one pack (`default`) exists today. The pack format is designed to support one file per industry
(banking, telecom, healthcare, government) in `policies/`, but the API does not yet expose a way to
select anything other than `default`.

## API (`api/main.py`)

FastAPI app, synchronous scanning (no job queue — see [Not yet built](#not-yet-built)).

| Endpoint | Input | Behavior |
|---|---|---|
| `GET /health` | — | Liveness check |
| `POST /scan` | `{"text": str}` | Runs `detect_all` directly on the given text |
| `POST /scan/file` | multipart file upload | `file_connector.extract_text` → `detect_all`; 400 on unsupported type |
| `POST /scan/db` | `{"dsn", "table", "columns"?, "limit"?}` | Validates identifiers → connects via asyncpg → `db_connector.scan_table` → 400 on connection/scan failure |

Every response shape (`ScanResponse`, `FileScanResponse`, `DbScanResponse`) includes a top-level
`classification` field and a per-match `sensitivity` field, computed by the shared `_classify()` helper
that wraps `classify_matches` + `overall_tier`.

`POST /scan/db` error handling is deliberately asymmetric: a **connection failure** returns a generic
"could not connect" message (asyncpg's own exception text isn't forwarded, since the DSN embeds
credentials and shouldn't leak into an API response), but a **post-connection scan failure** (e.g. table
doesn't exist) echoes the driver's message, since schema errors don't carry credentials and the detail is
genuinely useful for debugging a typo'd table/column name.

## Deployment (`deploy/`)

`docker-compose.dev.yml` runs three services: `api` (built from `api.Dockerfile`, port 8000), `postgres`
(16-alpine, port 5432 — used both as Argus's own metadata store target and, in dev, as a convenient
target to scan against), and `redis` (7-alpine, port 6379 — provisioned but currently unused by any
application code). `engine/`, `api/`, and `policies/` are bind-mounted into the `api` container for live
reload during development; the Dockerfile's own `COPY` of those directories only matters for the built
image used outside `docker compose up` with mounts.

## Licensing (`scripts/check_licenses.py`)

Argus ships Apache-2.0, so no dependency may be GPL or AGPL licensed (LGPL is allowed — it permits
dynamic linking). `make check-licenses` runs a script that inspects every installed package's
`importlib.metadata` license/classifier fields and fails the build if `GPL` appears without `LGPL` also
present, or if `AGPL` appears at all. This is why `asyncpg` (Apache-2.0) was chosen over `psycopg`
(LGPL) for the Postgres driver, even though LGPL would have passed the check too.

## Known behaviors

- **Detectors overlap.** A single piece of text can trigger multiple detectors on overlapping spans —
  e.g. the tail of a CNIC (`...-1234567-1`) also matches the bare-7-digits NTN pattern. This is expected,
  not deduplicated: each detector answers "does this look like *my* type of data," independently.
- **Confidence-independent classification compounds with detector overlap.** Because tier assignment
  ignores confidence, a spurious *Low*-confidence NTN-shaped substring inside an unrelated number (like a
  phone number) is enough to pull a document's overall classification up to at least `confidential`. This
  is a deliberate tradeoff (fail toward over-classifying, not under-classifying) rather than a bug — but
  it means `confidential`/`restricted` results should be read as "worth a human look," not "definitely
  contains that exact data type."

## Not yet built

- **Async job queue.** Redis + Celery are provisioned in `docker-compose.dev.yml` but unwired; all
  scanning is synchronous today. Large file/DB scans will need this before they can return a job ID
  instead of blocking the request.
- **Additional policy packs.** `policies/default.yaml` is the only pack; banking/telecom/healthcare/
  government packs (per the original repo structure) don't exist yet, and there's no API-level way to
  select a non-default pack even once they do.
- **Cloud storage connectors.** `engine/connectors/` only covers direct file upload and Postgres; S3/Blob-
  style sources are not implemented.
- **Dashboard.** The React + Tailwind admin UI (`dashboard/`) hasn't been started.
