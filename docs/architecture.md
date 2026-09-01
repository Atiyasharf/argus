# Architecture

Status: Phase 2 (Core Engine MVP). Covers `engine/`, `api/`, `policies/`, `dashboard/`, and `deploy/` as of
commit `23ba8ad`.

## Overview

Argus scans a piece of text — submitted directly, extracted from an uploaded file, read from a database
table, or fetched from an S3-compatible object — and returns two things for it:

1. **Matches**: spans of text that look like a Pakistan-specific identifier or generic PII, each with a
   detector type, its location, and a confidence level.
2. **Classification**: a sensitivity tier (`public` / `internal` / `confidential` / `restricted`) derived
   from those matches, both per-match and rolled up to a single overall tier for the whole input.

Three pipeline stages, each a separate package under `engine/`, composed by a thin FastAPI layer. A scan
either runs inline in the request (`api/main.py`) or is handed to a Celery task that does the same work
off the request thread (`api/tasks.py`) — same detect → classify logic either way:

```
   source                detect                 classify              respond
┌───────────┐      ┌──────────────────┐    ┌───────────────────┐   ┌─────────────┐
│  raw text │─────▶│ engine/detectors │───▶│   engine/policy    │──▶│  api/main   │
│ uploaded  │      │  (regex + check- │    │ (detector → tier,  │   │  (sync) or  │
│  file     │─────▶│   sum/context →  │    │  per-match, then   │   │  api/tasks  │
│ DB table  │      │   confidence)     │    │  overall rollup)   │   │  (async)    │
│ S3 object │      │                   │    │                    │   └─────────────┘
└───────────┘      └──────────────────┘    └───────────────────┘
        ▲
        │
 engine/connectors
 (file.py, db.py + mysql_db.py/mssql_db.py/oracle_db.py/mongo_db.py + db_dispatch.py, s3.py, folder.py, archive.py —
  turn a source into plain text or row/column values)
```

## Repo layout

```
engine/
  detectors/      cnic.py, iban_pk.py, ntn.py, mobile.py, mrn.py, passport.py, base.py
  connectors/      file.py, db.py, mysql_db.py, mssql_db.py, oracle_db.py, mongo_db.py, db_dispatch.py, s3.py, folder.py, archive.py
  policy/           engine.py (Tier, load_policy_pack, classify_matches, overall_tier)
  tests/            one test file per detector/connector/policy module
api/
  main.py           FastAPI app: /health, /scan, /scan/{file,db,s3}[/async], /scan/s3/prefix/async,
                    /jobs, /jobs/{id}, /scans, /scans/{id}
  tasks.py          Celery app + one task per connector (scan_file/db/s3_task, plus scan_s3_prefix_task)
  history.py        Postgres-backed scan_history table: record/list/get, never stores matched text
  jobs.py           Postgres-backed jobs table: records what was submitted, not its status (see below)
  db.py             shared asyncpg.Pool, keyed by event loop - see Connection pooling
  auth.py           require_api_key (all endpoints but /health) + require_role (Keycloak, POST /scan +
                    /integrations only) - see Authentication
  integrations.py   Postgres-backed integrations table: per-third-party API keys, independently
                    issued/revoked - see Third-party integration keys
  config.py         shared env-var reads (S3_*, REDIS_URL, DATABASE_URL, SCAN_HISTORY_RETENTION_DAYS,
                    API_KEY, KEYCLOAK_*)
  tests/
policies/
  default.yaml      baseline pack, used when no `policy` query param is given
  banking.yaml, telecom.yaml, government.yaml, healthcare.yaml
                    industry packs (real statutory backing, engineering-judgment tiers) - see policies/README.md
deploy/
  keycloak/
    argus-realm.json  hand-authored Keycloak realm export (roles admin/viewer, client argus-dashboard,
                      two dev/test seed users) - auto-imported by the `keycloak` compose service
dashboard/
  src/
    api.ts            fetch wrapper - all calls go through /api (proxied by nginx or Vite dev proxy)
    keycloak.ts        one keycloak-js instance, check-sso on startup - see Authentication
    types.ts           mirrors the API's response shapes; HistoryMatch deliberately has no `text` field
    pages/             NewScanPage, JobsPage, HistoryListPage, HistoryDetailPage
    components/        NavBar, SensitivityBadge, ConfidenceBadge, MatchesTable
  Dockerfile           multi-stage: node build -> nginx serving the static build
  nginx.conf           proxies /api/ to the api service, SPA fallback for client-side routes
deploy/
  docker-compose.dev.yml   api + worker + dashboard + postgres + redis
  api.Dockerfile           shared image for both api and worker (different command)
scripts/
  check_licenses.py  fails the build on a GPL/AGPL dependency
```

Helm/K8s deploy manifests are still a placeholder — explicitly out of scope
until a later phase.

## Detectors (`engine/detectors/`)

Each detector is a standalone module exposing `detect(text: str) -> list[Match]`. A `Match`
(`engine/detectors/base.py`) carries `detector`, `text`, `start`, `end`, `confidence`, and a free-form
`metadata` dict. Detectors run independently and don't know about each other - but `detect_all` (below)
does drop a match when a different, more confident detector's match fully contains it (see
[Known behaviors](#known-behaviors) below).

| Detector | Format | Validation | High confidence requires |
|---|---|---|---|
| `CNIC` | `XXXXX-XXXXXXX-X` or a plain 13-digit run | No single digit repeated 13x, region code (first digit) ≠ 0; the undashed form is also capped at `medium` even when valid (see below) | "CNIC" / "identity card" nearby |
| `IBAN_PK` | `PK` + 2 + 4 letters + 16 digits, compact or the standard ISO print grouping (`PK36 SCBL 0000 0011 2345 6702`) | Real ISO 13616 mod-97 checksum | "IBAN" / "account number" nearby |
| `NTN` | 7 digits [+ check digit] — the *company/business* NTN format; an individual's NTN is their CNIC (see [Known behaviors](#known-behaviors)) | Weighted check-digit (heuristic — FBR publishes no official algorithm) | "NTN" / "FBR" nearby |
| `MOBILE_PK` | `03XX-XXXXXXX` / `03XX XXXXXXX` / `03XXXXXXXXX`, the trailing 7 digits either as one block or split 3+4 (`03XX-XXX-XXXX` / `03XX XXX XXXX`) — same with a `+92` or `0092` prefix (`0092` is the "00 + country code" manual-dial alternative to `+92`) | PTA operator prefix in one of three blocks: 300–349 (established), 350–359, 370–379 (newer allocations — not exhaustive, PTA keeps adding blocks) | "mobile" / "call" / "WhatsApp" nearby |
| `MRN` | Label + value (see below) | ≥3 digits present, not a degenerate repeated value | Fuller label ("Patient ID", "Medical Record Number") self-satisfies; terser "MRN"/"MR#" needs a second nearby keyword |
| `PASSPORT` | `PA` + 7 digits (case-insensitive), e.g. `PA1234567` — the ordinary-passport series; other passport types (official, diplomatic) may use other prefixes not covered here | Not a degenerate repeated value (heuristic — no publicly documented checksum for the plain 9-character number; the ICAO 9303 MRZ check digit applies to the machine-readable zone, not how a passport number is normally written) | "passport" / "travel document" / "MRZ" nearby |

**Confidence** is always one of `low` / `medium` / `high`, assigned by the same three-tier rule across
all six detectors:

- format match only → `low`
- format match + passing structural/checksum validation → `medium`
- a context keyword (e.g. "CNIC", "IBAN") appears within a 40-character window of the match → `high`,
  regardless of whether validation passed

**`CNIC`'s undashed form is a deliberate exception to that middle tier.** A plain 13-digit run with no
`XXXXX-XXXXXXX-X` grouping is far less distinctively CNIC-shaped than the dashed form - invoice numbers,
tracking codes, and plenty of other 13-digit values exist - so it stays at `low` even when structurally
valid, only reaching `high` with a context keyword nearby. The dashed form's grouping is itself strong
enough structural signal to still reach `medium` without context, same as before.

**`MRN` is architecturally different from the other five.** CNIC/IBAN/NTN/mobile/passport numbers all have
*some* format to validate independently of context (NADRA, ISO 13616, PTA ranges, FBR's unofficial
convention, or - for `PASSPORT` - at least a fixed 2-letter-prefix-plus-7-digit shape, even without a
public checksum). No such thing exists for a medical record number in Pakistan - every hospital assigns
its own scheme. So unlike the others, `MRN`'s regex *requires* an explicit label (`MRN`, `MR#`, `MR No`,
`Medical Record Number`, `Patient ID`, ...) immediately before the value; a bare number alone never
matches, because there'd be no way to distinguish it from any other number in the text. The "validation"
tier is a plausibility heuristic (enough digits, not degenerate), not a real checksum - same honesty
tradeoff as `NTN`'s heuristic check digit, just with less to hold onto since there's no publicly
documented scheme to approximate at all.

**Urdu support.** Every `CONTEXT_KEYWORDS` list and every labeled-field regex (`MRN`, `DOB`,
`NAME_ADDRESS_COMBO`, `BIOMETRIC_DATA`, `PASSWORD`, and Bucket C of `mentions.py`) across every detector in
this package includes both an Urdu-script (Arabic-block) phrase and its Roman Urdu (Latin-script)
transliteration alongside the English one - e.g. `CNIC` recognizes "شناختی کارڈ" and "shanakhti card" the
same way it recognizes "identity card". `IP_ADDRESS`, `API_KEY`, and the format-matching part of
`PASSWORD`'s label list are the deliberate exceptions - these are technical/developer-facing terms
(config files, env vars) that are, in practice, never written in Urdu even in otherwise-Urdu documents, so
adding contrived translations there would add noise without real coverage benefit. This does not require an
NLP model or a language flag: matching is still plain regex/substring, now just against a longer keyword
list per detector. `engine/detectors/base.py`'s `NEXT_LABELED_FIELD_BOUNDARY` (the shared "where does this
labeled field's value end" regex used by `NAME_ADDRESS_COMBO`, `BIOMETRIC_DATA`, and `mentions.py`) uses
`[^\W\d_]` ("any Unicode letter") rather than `[A-Za-z]`, so a following Urdu-script label is recognized as
a field boundary the same way an English one is.

`engine/detectors/__init__.py` exposes `detect_all(text) -> list[Match]`, which runs every detector, drops
any match a different, strictly-more-confident detector's match fully contains (see
[Known behaviors](#known-behaviors)), and merges what's left, sorted by start offset. Both `api/main.py`
(sync endpoints) and `api/tasks.py` (Celery tasks) call this for every scan.

### 27 new detectors added 2026-08-11

Requested in one large batch across several data-type categories (identity, financial, contact,
credentials, government/legal, HR, GDPR-style "special category" attributes, location). Before building,
the request was split into three buckets and confirmed with the user, since Argus's regex-plus-context
architecture only really fits one of them well:

- **Bucket A - real, structured values** (own file each, mirroring the six detectors above: a format,
  independent validation where one exists, context-keyword bump to `high`):

  | Detector | Format | Validation |
  |---|---|---|
  | `DOB` | Multiple date shapes (`DD-MM-YYYY`/`DD/MM/YYYY`/`DD.MM.YYYY`, ISO `YYYY-MM-DD`, `DD Month YYYY`, `Month DD, YYYY`) | Real calendar-date validity + a plausible human-lifespan year (1900–current year). **Requires an explicit label** (`DOB`, `Date of Birth`, `Born`, `تاریخ پیدائش`, ...) to match at all - same reasoning as `MRN`: a bare date is indistinguishable from an issue date, expiry date, or any other date by shape alone. |
  | `NAME_ADDRESS_COMBO` | N/A - see below | N/A |
  | `BIOMETRIC_DATA` | N/A - see below | N/A |
  | `CREDIT_CARD` | Compact 13-19 digits, grouped-in-4s (`4111 1111 1111 1111`), or Amex's 4-6-5 grouping (`3782 822463 10005`) - fixed 2026-08-11, see below | Real Luhn checksum (ISO/IEC 7812) |
  | `EMAIL` | Standard local-part@domain shape | N/A - the format itself is the signal |
  | `IP_ADDRESS` | IPv4 (octet-range-validated) or full-form IPv6 (no `::` compression) | Private/loopback/link-local/reserved ranges detected and capped at `low` - identifies a position on an internal network, not a specific person, weaker signal than a public address |
  | `GPS_COORDINATES` | Decimal-degree `lat, long` pair | Range-validated (±90/±180); `(0, 0)` ("Null Island", a common placeholder default) capped at `low` |
  | `API_KEY` | Known provider prefixes (AWS `AKIA`/`ASIA`, GitHub `ghp_`/`gho_`, Google `AIza`, Stripe `sk_live_`, Slack `xox[baprs]-`, generic `sk-`) reach `high` directly (prefix + length is close to self-validating); a labeled-but-unrecognized secret (`api_key: <opaque value>`) reaches `medium` only |
  | `PASSWORD` | Label (`Password`/`Pwd`/`Passwd`/`Pass(code)`/`PIN`) + value | Placeholder values (`N/A`, `********`, `changeme`, ...) and degenerate repeats capped at `low` |
  | `VEHICLE_REGISTRATION` | 2-3 letters + up to 4 digits (e.g. `LEA-1234`) | **Requires a nearby vehicle-related keyword** - the shape alone is far too generic (matches countless invoice/reference numbers) to mean anything without context, same reasoning as `MRN`. Deliberately does *not* exclude I/O/U the way an embossed plate's own random serial does - that's a manufacturing-confusion rule, not a text-matching one, and excluding them would cost real matches on common informal city codes like `KHI` (Karachi). |

  **`CREDIT_CARD` regression fixed same day (2026-08-11).** The first version allowed an optional
  space/dash between *every single digit*, meant to accept the grouped print form
  (`4111 1111 1111 1111`) - but that also matched far more than card numbers: in a tab/space-separated
  table export, it happily bridged straight across completely unrelated columns whenever the combined
  digit/dash/space count between them landed in the 13-19 range. Real reported case, caught by the user
  scanning a wide table: a `Record ID` + a `Date of Birth` + the start of a `CNIC` on the same row
  (`1  1971-02-02  30001...`) read as one fake 14-digit card number, and separately, a `CNIC`'s tail
  bridged into the next column's `NTN` the same way - `CREDIT_CARD` entries appearing where nothing
  card-shaped actually existed. Fixed by restricting the pattern to the three shapes a real card number
  actually appears in (compact, grouped-in-4s, or Amex's 4-6-5 grouping) instead of "any digit with an
  optional separator anywhere" - a table row now needs several *consecutive* exactly-4-digit columns to
  still coincidentally match, far rarer than any two numeric-looking cells sitting next to each other.
  Covered by `test_does_not_bridge_across_unrelated_table_columns` and
  `test_does_not_bridge_across_cnic_tail_and_ntn` in `engine/tests/test_credit_card.py`.

  A **Voter ID detector was deliberately not built**, despite being requested: Pakistan has no separate
  voter ID number. The Election Commission of Pakistan registers voters directly against their
  NADRA-issued CNIC - there's no distinct card or number to detect. `CNIC` already covers this data type;
  inventing a fake format would have contradicted the research-before-code discipline every other detector
  here follows (see `policies/README.md`).

  **`NAME_ADDRESS_COMBO`** (`identity_combo.py`) and **`BIOMETRIC_DATA`** (`biometric.py`) don't fit the
  "value + validation" table above:
  - Neither a name nor an address has a matchable format - "Ali Raza" and "123 Main Street" are
    indistinguishable from any other prose by shape. What real data-protection practice treats as
    identity-establishing isn't either field alone but the *combination*, so this detector only fires when
    an explicit `Name:`/`Full Name:` label and an `Address:` label sit within 300 characters of each other
    (the way a form or record row does) - never on a bare name or bare address alone in free text. That's a
    known, deliberate coverage gap, not an oversight. The value capture stops at the next `Label:`-looking
    token (non-greedy, not just end-of-line) - an earlier version ran to end-of-line and, on a real
    single-line record (`Name: ..., Address: ..., Card: ...`), swallowed unrelated fields straight into the
    address value, which then silently suppressed the real `CREDIT_CARD` match underneath it via
    `detect_all`'s containment suppression (see [Known behaviors](#known-behaviors)) - caught during testing,
    not by the user.
  - A fingerprint or face scan is never text - what actually appears in a document is a *mention* that
    biometric data was collected, which is categorically weaker evidence than every other detector here, so
    matches never exceed `medium`. Grounded in Pakistan's real, large-scale program: PTA's Multi Finger
    Biometric Verification System (live since Dec 2022, 4-8 fingerprints per SIM issuance matched against
    NADRA's own database) and PTA's proposed 2026 facial-verification rollout via NADRA's Pak ID app - the
    keyword list and the required NADRA/SIM/PTA/verification context (a bare "fingerprint" mention alone,
    e.g. in a museum exhibit description, is not enough) are both drawn from that.

- **Bucket B - document/content-category "mentions"** and **Bucket C - GDPR-style "special category"
  attributes** (`mentions.py`, one shared module): the user asked for these after being told directly they
  don't fit this architecture - "patient record", "trade secret", "someone's religion" are *topics*, not
  values with a shape, and reliably recognizing a topic in free text is a document-classification/NLP
  problem this codebase has no machinery for. What ships instead is deliberately cruder and is documented
  as such directly in the module's own header comment: every match is a keyword or phrase hit, never a
  validated value, and is capped at `low` confidence (Bucket B) or `medium` (Bucket C, see below) -
  treat every match from this module as a hint worth a human's attention, never a confirmed finding.
  - **Bucket B** (`TRANSACTION_RECORD`, `PATIENT_RECORD`, `PRESCRIPTION_LAB_RESULT`, `INSURANCE_DETAILS`,
    `CDR`, `CHAT_CONTENT`, `COURT_RECORD`, `EMPLOYEE_RECORD`, `PERFORMANCE_REVIEW`, `CONTRACT`,
    `TRADE_SECRET`, `MNA_DOCUMENT`) matches multi-word, reasonably distinctive phrases anywhere in text
    (e.g. "wire transfer", "chief complaint", "witnesseth") - deliberately never a single common word, which
    would fire on ordinary unrelated sentences.
  - **Bucket C** (`RELIGION`, `POLITICAL_AFFILIATION`, `ETHNICITY`, `SEXUAL_ORIENTATION`,
    `CRIMINAL_RECORD`) is stricter still: it does **not** match bare mentions of a group name anywhere in
    text at all - "Punjabi cuisine" or "a Muslim-majority country" never match anything. The vocabulary for
    these categories (religions, ethnic groups, orientations) consists of ordinary words used constantly in
    completely harmless contexts, so matching would misfire on nearly every document. Instead, these only
    match an **explicit labeled field** (`Religion:`, `Ethnicity:`/`Caste:`, `Political Affiliation:`,
    `Sexual Orientation:`, `Criminal Record:`/`Prior Convictions:`) - a real form or record that states the
    attribute outright, the same label-required pattern `MRN`/`PASSWORD`/`DOB` already use elsewhere in this
    codebase. Free-text mentions are never caught; that's the tradeoff for not misfiring on harmless prose.

None of the 27 tier assignments in `policies/*.yaml` are sourced from a Pakistani statute grading relative
sensitivity any more than the original six are (see [Licensing](#licensing-scriptscheck_licensespy) and
`policies/README.md`'s existing caveat) - `DOB`/`NAME_ADDRESS_COMBO` cite Pakistan's still-unenacted PDPB
draft (which named full name + DOB together as sensitive) as directional support only, `BIOMETRIC_DATA`
cites PTA's real MBVS program for *why the data type matters*, not for a tier value. Industry-pack
elevations follow the same precedent as the original `MOBILE_PK`→telecom elevation: `CDR`→`restricted` in
`telecom.yaml`, `TRANSACTION_RECORD`→`restricted` in `banking.yaml`, `COURT_RECORD`→`restricted` in
`government.yaml` - each pack's own inline YAML comments carry the specific reasoning. (The original
`MRN`/`PATIENT_RECORD`/`PRESCRIPTION_LAB_RESULT`→`healthcare.yaml` elevation from this same batch was
superseded by the 2026-08-20 international-standards review below - those are `restricted` unconditionally
now, not a healthcare-specific elevation.)

### Tabular column-header synthesis, and two bugs found scanning a real table (2026-08-11)

**The gap.** `DOB`, `NAME_ADDRESS_COMBO`, and `BIOMETRIC_DATA`'s labeled-field path all require the label
immediately next to the value. That works for a form ("DOB: 15-08-1990") but not for a genuinely tabular
record: a wide table's column headers sit on row 1, and each row's actual values are textually far from
them - often hundreds of characters, once every other column in between is accounted for. Reported by the
user scanning a real 12-column table (`Record ID`, `Full Name`, `Date of Birth`, `CNIC`, ..., `Full Name +
Address`, `Biometric Data Type`, `Biometric Test Value`): every format-based detector worked (`CNIC`,
`NTN`, `PASSPORT`, `IBAN_PK`, `MOBILE_PK`, `EMAIL`), but the three label-anchored ones found nothing.

**The fix, `_synthesize_column_labeled_rows` (`engine/detectors/__init__.py`).** Not a connector change -
connectors already flatten every source to one text blob uniformly, and no detector should need to know
which connector produced its input. Instead, `detect_all` looks at the text itself: if the first line
splits into 2+ tab-separated (or, failing that, comma-separated) cells, and every following non-blank line
splits into exactly the same cell count, it resynthesizes each data row as `"Header1: value1  Header2:
value2  ..."` - exactly the label-adjacent shape the label-anchored detectors already understand - and
re-runs *only* those detectors (`DOB`, `MRN`, `PASSWORD`, `NAME_ADDRESS_COMBO`, `BIOMETRIC_DATA`'s labeled
path, and `mentions.py`'s Bucket C) against it. Format-based detectors are deliberately not re-run there;
they already matched on the real text and re-running them would just duplicate. Synthesized matches are
offset past the real text's own length so they can never spatially collide with (or get pulled into the
containment-suppression of) anything found on the real text - and if a small table's header already sat
close enough to its value for the real-text pass to catch it directly, the synthesized duplicate (same
detector, same matched text) is filtered out rather than shown twice.

Two more real bugs surfaced building and testing this against the user's actual table, both fixed the same
day:

- **A single combined label wasn't recognized at all.** The user's real column was `Full Name + Address`,
  one field, not separate `Name:`/`Address:` labels - `identity_combo.py` only understood the latter. Added
  a direct `_COMBINED_LABEL` pattern (`Name and/&/+/​ Address:`) that matches straight to a High-confidence
  result (the combined label itself already declares what it is, stronger signal than the pairing
  heuristic). This surfaced a second issue: `"Address:"` is a literal, valid substring of `"Full Name +
  Address:"`, so the separate-label pairing logic could independently match that embedded `"Address:"`
  against some unrelated real `"Name:"` label elsewhere in the same record - producing a bogus extra match
  spanning everything in between the two. Fixed by excluding anything inside an already-matched combined
  label's span from the separate-label pairing pass entirely.
- **The shared "where does this value end" boundary went through three iterations, twice** *because of*
  fixing bugs the iteration before it introduced - all three real, not hypothetical, all now consolidated
  into one constant (`NEXT_LABELED_FIELD_BOUNDARY` in `engine/detectors/base.py`) shared by
  `identity_combo.py`, `biometric.py`'s labeled path, and `mentions.py`'s Bucket C:
  - v1 only recognized a single capitalized word directly before a colon (`"Address:"`, `"Card:"`). Real
    labels are routinely multi-word (`"Date of Birth:"`, `"Biometric Test Value:"`) and weren't recognized
    as a boundary at all - the capture ran straight through them into whatever field came next. This is
    what let a `NAME_ADDRESS_COMBO` match on a real single-line record swallow an unrelated `CREDIT_CARD`
    value, silently suppressing the real credit-card match underneath it via containment suppression.
  - v2 fixed that by accepting any short letters-and-spaces phrase ending in a colon after any amount of
    whitespace - but over-corrected: on the synthesized tabular text, ordinary VALUE words immediately
    before a real next label (`"... template  Biometric Test Value: ..."`) looked just as label-shaped as
    the real label, truncating the capture one word early (`"Fictional biometric"` instead of `"Fictional
    biometric template"`).
  - v3 (current) only trusts a **single bare word** directly against a colon after a **comma** (the natural
    same-line separator - `"Card:"`, `"Email:"`), and only trusts a **multi-word** phrase after **2+
    consecutive whitespace characters** - not a single bare space, which is how ordinary words *within* one
    value are separated, but *is* exactly the separator the column-header synthesis itself inserts between
    fields. A comma-based multi-word allowance hit the same over-correction as v2 through a different path:
    the last comma-separated word or two of a genuine address value (`"Street 2, Islamabad  CNIC:"`) looked
    exactly like a short label. Restricting multi-word recognition to the double-space case - which
    essentially never occurs naturally inside a value - closes that without reopening v1's swallowing bug.

Verified against a live reconstruction of the user's actual reported table (4 rows, 12 columns) through the
running containers: every column - `CNIC`/`NTN`/`PASSPORT`/`IBAN_PK`/`MOBILE_PK`/`EMAIL` (format-based,
unaffected throughout) and `DOB`/`NAME_ADDRESS_COMBO`/`BIOMETRIC_DATA` (label-anchored, now synthesized) -
recovers correctly and completely, with no truncation and no duplicate or swallowed matches. Covered by
`engine/tests/test_detect_all.py`'s tabular-synthesis tests, plus dedicated regression tests in
`test_identity_combo.py` and `test_biometric.py` for the combined-label and truncation bugs specifically.

## Connectors (`engine/connectors/`)

Connectors turn a source into something `detect_all` can run on; they contain no detection logic
themselves.

- **`file.py`** — `extract_text(filename, content: bytes) -> str`. Supports plain-text passthrough for
  `.txt`/`.csv`/`.md`/`.tsv`/`.json`/`.xml`/`.yaml`/`.yml`/`.sql`/`.log` (decoded as UTF-8 - none of these
  are binary containers, so the raw serialized text already contains whatever sensitive value it holds,
  syntax characters and all); dedicated extraction for `.xlsx` (via `openpyxl`), `.docx` (via
  `python-docx`), `.pdf` (via `pypdf`), `.rtf` (via `striprtf`, BSD-3-Clause), `.odt`/`.ods` (via `odfpy`,
  used under its Apache-2.0 license option), and `.eml`/`.mbox` (via the stdlib `email`/`mailbox` modules
  - no dependency needed); OCR via `pytesseract` (+ a real Tesseract install, see below) shared across
  every raster image format: `.png`/`.jpg`/`.jpeg`/`.tiff`/`.bmp`. All raise `ValueError` for anything
  else, for undecodable plain-text bytes, or for content that isn't actually a readable file of the
  claimed type. Every format is flattened to the same one-string blob `.csv` already got - not the
  structured row/column tracking `db.py`'s `scan_table` does - so `extract_text`'s `str`-in-`str`-out
  contract (and every caller of it, in `api/main.py` and `api/tasks.py`) needed no changes as each format
  was added.
  - **`.eml`/`.mbox`** extract the From/To/Cc/Subject/Date headers plus every `text/plain` body part
    (falling back to `text/html` with tags crudely stripped, only when no `text/plain` part exists at
    all); attachments are not walked into - scanning inside an email's attachments is the same kind of
    problem as scanning inside an archive (see `archive.py` below), out of scope for this connector.
    `.msg` (Outlook's proprietary binary format) is **deliberately unsupported** - the standard library
    for it, `extract-msg`, is GPL-2.0+, which Argus's Apache-2.0 licensing can't depend on.
  - **`.odt`** real bug caught in testing: odfpy's `getElementsByType(P)` returns *every* paragraph in the
    document regardless of nesting - including ones inside a table cell - unlike python-docx's
    `document.paragraphs` (top-level only). A naive top-level-paragraph loop plus a separate table loop
    would double-count every table cell's text (and its match count). Fixed by identifying every
    table-cell paragraph up front and excluding those from the top-level pass.
  - **`.xlsx`** reads every cell's *computed* value (`data_only=True` - a formula's result, not its
    source string) across every sheet, space-joined per row, newline-joined between rows.
  - **`.docx`** reads every paragraph's text plus every table cell's text (Word documents routinely carry
    sensitive data in tables, not just prose) - headers/footers and any text embedded in images inside
    the document are not extracted.
  - **`.pdf`** is **text-layer extraction only**. A PDF that's actually a scan or photo with no embedded
    text layer yields little or no text - not a bug, the same fundamental gap `.png`'s OCR exists to
    cover, and OCR-ing PDF pages (rendering each page to an image first) was judged a materially bigger
    dependency than reading text a PDF already carries, so it's out of scope for this pass. An
    empty-owner-password-protected PDF is opened transparently; a genuinely password-protected one raises
    a clear error rather than a cryptic pypdf exception.
    - **Narrow-table-column wrapping (fixed 2026-08-10/11, `_rejoin_wrapped_digit_runs`).** Reported bug: a
      real PDF with narrow table columns wraps long values (CNIC, NTN, IBAN, Passport, mobile numbers)
      across multiple visual lines *within a single cell* - the wrap happens at PDF-creation time, so the
      unwrapped original text was never encoded in the file, and no extraction *mode* can recover it.
      pypdf faithfully reports each wrapped line as its own text line, breaking every detector's regex
      except NTN's bare-7-digit pattern - the only one loose enough to still coincidentally match a
      surviving fragment of some *other* field that broke mid-number (e.g. an IBAN's last 7 digits,
      isolated on their own line after the rest of the IBAN wrapped away from it). The reported symptom
      was a whole document of real CNICs/IBANs/Passports reading as nothing but a string of
      low-confidence NTNs - every real field silently lost, with only an incidental false-positive-shaped
      match surviving.
      - **v1 (digit-adjacent line-break collapse)** and **v2 (space-vs-newline regression fix)** were the
        first two iterations - both superseded, see git history if needed. v2 still left a documented
        "known limitation": a wrapped CNIC immediately followed by a wrapped NTN, nothing letter-like
        between them, couldn't be told apart from an internal wrap point, so the two fields merged into one
        unmatched blob. **The user then hit exactly that limitation in a real document** (a 9-column table
        row where the row itself wraps across lines, and the Name column happens to end in a digit right
        before the CNIC column) - reported as "CNIC still not being read."
      - **v3 (current): shape-aware reconstruction, not a blanket collapse.** CNIC/NTN/PASSPORT/IBAN_PK
        each get their own pattern built from their *real* detector regex (see `engine/detectors/{cnic,
        ntn,passport,iban_pk}.py`), with an optional line break tolerated at every position in that exact
        shape. Because each pattern stops at its own field's known total length, it can never wander into
        a neighboring field's characters - which is what actually fixes the CNIC-then-NTN case: CNIC's
        pattern claims exactly its 15 characters and stops, so the NTN right after it is never at risk of
        being absorbed. `MOBILE_PK` deliberately gets no dedicated pattern - its own tight regex already
        uses `\s` (which matches `\n`) at every plausible wrap point, so a wrapped mobile number already
        matches without help; the one gap (a wrap landing mid-operator-code, e.g. between "3" and the next
        2 digits) is narrow enough to leave as an unaddressed edge case. The old blanket "collapse any
        digit-adjacent line break" fallback was **removed entirely**, not layered on top - keeping it would
        have undone the shape-aware fix, since it couldn't tell "a boundary the shape-aware pass correctly
        left alone" from "a wrap point it didn't know about," and would re-merge the former.
      - Verified against a live reconstruction of the real reported table row (name ending in a digit,
        wrapping into the CNIC column) through the running containers: CNIC/NTN/Passport/IBAN/Mobile all
        recover correctly, including the previously-impossible adjacent CNIC+NTN case, now covered by
        `test_pdf_recovers_adjacent_wrapped_cnic_and_ntn_with_no_separator` and
        `test_pdf_recovers_cnic_wrapped_right_after_a_digit_ending_name`.
  - **`.png`/`.jpg`/`.jpeg`/`.tiff`/`.bmp`** all share one OCR extractor via Tesseract, through the
    `pytesseract` wrapper - `pytesseract` only wraps the `tesseract` CLI binary, it isn't an OCR engine
    itself, so the real engine is installed via `apt-get` in `deploy/api.Dockerfile`, not pip. Pillow
    (already a dependency) opens every one of these formats natively from its own header bytes, not its
    extension, so nothing here is format-specific beyond the extension→extractor mapping. This is the one
    family of connectors in the whole codebase that isn't lossless: OCR accuracy depends on image
    resolution/contrast/font, so an image scan finding nothing is weaker evidence of "nothing sensitive
    here" than the same empty result from a text-layer format.
  - **Deliberately still unsupported**: `.xls` and `.doc` (the legacy pre-2007 binary Excel/Word formats)
    - both would need an entirely separate library (`xlrd`, and something like `antiword`/`textract` for
    `.doc` - the latter pulls in GPL-licensed tools in places) with its own license/maintenance status to
    verify, for formats neither app has defaulted to in two decades. `.msg` is unsupported for the same
    GPL-dependency reason - see above.
- **`db.py`, `mysql_db.py`, `mssql_db.py`, `oracle_db.py`, `mongo_db.py`, `db_dispatch.py`** — five
  database engines behind one dispatcher, chosen by the DSN's scheme.
  - `validate_identifier(name)` (in `db.py`, reused by every engine module) — the actual SQL-injection
    guard. No driver here can parameterize table/column *identifiers* (only query *values*), so every
    identifier is checked against `^[A-Za-z_][A-Za-z0-9_]*$` before it's ever interpolated into a query
    string.
  - Each engine module (`db.py` = Postgres/`asyncpg`, `mysql_db.py` = MySQL & MariaDB/`aiomysql`,
    `mssql_db.py` = SQL Server/`pytds`, `oracle_db.py` = Oracle/`oracledb` thin mode, `mongo_db.py` =
    MongoDB/`motor`) exposes the same three functions: `discover_text_columns` (or
    `discover_text_fields` for MongoDB, which is schemaless — sampling documents for string-valued
    fields instead of querying a catalog), `fetch_rows`, and `scan_table`. `fetch_rows` does the I/O,
    `scan_rows` (in `db.py`, shared by every engine) is a pure function over plain dicts
    (`row.get(column)` → `detect_all(str(value))`) — MongoDB documents are already `Mapping[str, Any]`,
    so it needs no translation at all to reuse the same function every SQL engine does.
  - `mssql_db.py` is the one synchronous module here — `pytds` is a pure-Python, MIT-licensed TDS
    implementation (chosen specifically to avoid needing Microsoft's proprietary ODBC driver, with its
    own separate EULA, baked into the api image); `db_dispatch.py` runs it via `asyncio.to_thread`.
    `oracle_db.py` uses `oracledb`'s thin mode (the default — no `init_oracle_client()` call anywhere in
    this codebase), which needs no Oracle Instant Client install either.
  - **Oracle case-folding**: Oracle uppercases every *unquoted* identifier (both at `CREATE TABLE` time
    and in a query), unlike Postgres/MySQL/MSSQL, which lowercase or preserve case. `oracle_db.py`
    deliberately never double-quotes a table/column reference (so Oracle's own folding applies, matching
    how the table was actually created) and uppercases any caller-supplied `columns` before using them
    as both the query's column list and the dict keys `scan_rows` looks values up by - getting either of
    these wrong silently drops every match instead of erroring, since a mismatched-case identifier is a
    different, simply-nonexistent-here result set to Oracle, not an error the way a truly unknown column
    would be.
  - `db_dispatch.py`'s `engine_for_dsn(dsn)` maps a DSN's scheme (`postgresql://`/`postgres://`,
    `mysql://`/`mariadb://`, `mssql://`/`sqlserver://`, `oracle://`/`oracledb://`,
    `mongodb://`/`mongodb+srv://`) to the right module; `scan_database(...)` is what `api/main.py` and
    `api/tasks.py` call for a single named table — it opens a connection, scans, and always closes the
    connection afterward, for whichever of the five engines the DSN names. A connection failure raises
    `DatabaseConnectionError` (kept generic and DSN-safe by every caller, since a raw driver exception can
    echo the connection string, which carries credentials); a scan-phase failure (bad query, permissions)
    propagates with full detail, since that's caller input worth surfacing, not a credential leak risk.
  - `discover_and_scan_database(...)` is the whole-database counterpart, backing
    `POST /scan/db/discover/async` — every engine module also exposes `discover_tables(conn)` (a catalog
    query: `information_schema.tables` for Postgres/MySQL/MSSQL, `user_tables` for Oracle;
    `list_collection_names()` for MongoDB, the one non-SQL case), so this opens one connection, discovers
    every table, then scans each over that same connection, tagging every match with
    `metadata["table"]`. A per-table failure is appended to a `skipped` list (same shape as
    `s3_connector.scan_prefix`'s own `skipped`) rather than aborting the whole run — one table with a
    permissions issue shouldn't hide what every other table in the same database found.
- **`s3.py`** — any S3-compatible object store (AWS S3, MinIO, DigitalOcean Spaces, ...) via `boto3`.
  - `fetch_object_text(bucket, key, ...)` — `head_object` first to check size (20MB cap, rejected before
    downloading), then `get_object` and decode via `file_connector.extract_text` (so every supported
    extension's rules live in one place, not duplicated - an S3 object ending `.pdf`/`.docx`/`.png`/etc.
    gets the same extraction an uploaded one would).
  - Credentials are **never** accepted from the API caller — only `bucket`/`key` come from the request.
    boto3's own credential chain (env vars, `~/.aws/credentials`, or an instance role) supplies them
    server-side; `endpoint_url`/`region_name` are also server-side config (`api/config.py`), which is
    what makes this "any S3-compatible store," not just AWS.
  - `client` is an injection point for tests — unit tests use `botocore.stub.Stubber` to exercise real
    boto3 request/response handling without any network call.
  - `list_object_keys(bucket, prefix, max_objects=500)` — paginates `list_objects_v2` internally (S3 caps
    each page at 1000 keys) until either `max_objects` is reached or the prefix is exhausted. Returns
    `(keys, truncated)`; `truncated=True` means the prefix has more objects than this call collected, not
    that anything failed.
  - `scan_prefix(bucket, prefix, max_objects=500)` — lists then fetches+detects each object, mirroring
    `db.py`'s `scan_table` (fetch + detect + tag in one call, not left to the caller). A per-object failure
    (unsupported type, oversized, unreadable) is **skipped, not fatal** — recorded in a `skipped` list with
    a reason, while the rest of the prefix keeps scanning. Matches are tagged with `metadata["key"]`, same
    pattern as `db.py` tagging `column`/`row`.
- **`folder.py`** — a directory already accessible to the api/worker containers' own filesystem (mounted in
  via `LOCAL_SCAN_ROOT`, see `api/config.py` and `deploy/docker-compose.dev.yml`'s commented-out example).
  A materially different risk than `db.py`/`s3.py`: those need a real, separately-supplied credential (a
  DSN, AWS creds) to reach anything, so an operator already controls the blast radius by what credentials
  they hand out — a bare filesystem path has no such gate. `LOCAL_SCAN_ROOT` is unset (folder scanning
  disabled entirely) by default for this reason.
  - `resolve_scan_path(root, subpath)` — the one safety boundary every function here goes through.
    `subpath` is always treated as relative to `root` (a leading slash is stripped, never honored), then
    resolved (collapsing any `..` and symlinks) and checked to still be *inside* `root` — raises
    `PathEscapesRoot` otherwise. Every caller-facing error message only ever echoes the caller's own input,
    never the real resolved path, since the server's filesystem layout isn't the caller's business.
  - `list_files(root, subpath, max_files=500)` — walks the directory tree, skipping `.git`/`node_modules`/
    `__pycache__`/`.venv`/`venv` (real file-walking tools all do this; `.git` in particular can hold
    thousands of small objects that sort alphabetically before most real filenames, silently burning the
    whole `max_files` budget on git internals otherwise). Returns `(relative paths, truncated)`, always
    forward-slash-separated regardless of host OS (`Path.as_posix()`, not `str()` — a real bug caught in
    testing: on Windows, `str()` produces backslash-separated paths that then don't match what a
    Linux-deployed worker or a caller searching by path would expect).
  - `scan_folder(root, subpath, max_files=500)` — mirrors `s3.scan_prefix` exactly, down to the returned
    dict's shape (`skipped` entries use `path` instead of `key`, matches tagged with `metadata["path"]`).
  - `scan_uploaded_files(files, max_files=500)` — the browser-upload counterpart: `files` is a list of
    `(relative_path, content)` pairs that already arrived in the request body (a `<input webkitdirectory>`
    folder selection), not read off `LOCAL_SCAN_ROOT` — so there's no `root`/`subpath` or `PathEscapesRoot`
    check here, since nothing on the server's own filesystem is ever touched, and the feature needs no
    `LOCAL_SCAN_ROOT` configuration at all. Same skip-not-abort behavior and return shape as `scan_folder`
    otherwise; noise entries (`.git`, `node_modules`, ...) are dropped before `max_files` is applied, same
    as `list_files`'s directory pruning.
- **`archive.py`** — scans every file inside an uploaded `.zip`/`.tar`/`.tar.gz`/`.tgz`/`.gz`/`.7z`, same
  skip-not-abort shape and `metadata["path"]` tagging as `folder.py`'s `scan_uploaded_files`. Everything
  stays in memory (nothing is ever written to a real filesystem, unlike `folder.py`'s genuine
  path-escape risk), so the real threat model here is a **decompression bomb**, not a path traversal.
  - Two independent caps, both configurable per call: `max_member_bytes` (one member's own uncompressed
    size, default 20MB, same as `folder.py`'s per-file cap) and `max_total_bytes` (the *sum* of every
    member's real size across the whole archive, default 200MB) — a thousand 19MB members would each pass
    the first cap individually while still exhausting memory if nothing capped the aggregate.
  - For `.zip`/`.tar` (via the stdlib `zipfile`/`tarfile`), a member's declared uncompressed size in its
    own header is **not trusted alone** — `_read_capped` actually reads at most `max_member_bytes + 1`
    bytes from a streaming file-like object and rejects anything that has more, since a crafted entry's
    header can under-report its own size. **`.7z` has this same gap left open**, undocumented nowhere else
    but here: py7zr has no in-memory streaming-read API at all (`.extract()`/`.extractall()` only write to
    a real path — accepted members are extracted into a throwaway `tempfile.TemporaryDirectory()`, same
    reasoning as `.mbox`'s temp file in `file.py`, then read back and the directory removed), so a `.7z`
    member is trusted at its declared size; `max_total_bytes` is what still bounds the aggregate
    regardless of what any one `.7z` member's header claims.
  - **Nested archives are not recursed into** — not a coded special case, it falls out of the
    architecture: `scan_archive` only ever calls `file_connector.extract_text` on a member's bytes, which
    has no idea archives exist and simply reports an inner `.zip`/`.7z`/etc. as an unsupported type, the
    same as any other unhandled format. This bounds a maliciously nested archive's blast radius without
    needing a recursion-depth counter.
  - A bare `.gz` (a single compressed file, not a tarball) has exactly one member and no name of its own —
    the inner name is derived by stripping the outer `.gz` (`"notes.txt.gz"` → `"notes.txt"`) so
    `extract_text` can dispatch on the real inner format. `.tar.gz`/`.tgz` are **not** bare `.gz` — a
    gzip-compressed tarball is a tar archive first and foremost, matched by `tarfile`'s own `mode="r:*"`
    (which auto-detects gzip/bz2/xz compression from the content itself, not the filename).
  - `py7zr` is LGPL-2.1 — a deliberate, considered exception to every other dependency here being
    permissive (MIT/BSD/Apache), since LGPL's "fine to *use* a library, not fine to relicense it" split is
    the textbook safe case for a Python `import`, not a static link. Confirmed via live license lookup
    before adding, same diligence as `striprtf`/`odfpy` above.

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

Five packs exist: `default`, and four industry packs (`banking`, `telecom`, `government`, `healthcare`)
under `policies/`. **The industry packs' tier values are engineering judgment, not sourced from
regulation** — reasoned from how each data type is typically used in that industry (e.g. `telecom.yaml`
elevates `MOBILE_PK` to `restricted` since the mobile number *is* the core subscriber identifier there,
not just contact info). A 2026-08-07 regulatory review (see `policies/README.md`) found this can't
honestly change: no Pakistani law grades these data types' relative sensitivity the way these packs do,
so there's no statute to source a tier gradient from. What the review *did* ground in real law is the
baseline claim that each data type must be kept confidential at all — CNIC (NADRA Ordinance 2000), NTN
(Income Tax Ordinance 2001 §216), mobile/subscriber data (PTA's Subscribers Antecedents Verification
Regulations 2015), and all personal/sensitive data generally (PECA 2016 §38, Pakistan's only enacted
general-purpose data-protection law — the Personal Data Protection Bill, 2023 remains unenacted, still
pending in the Senate as of this review). Every industry pack's YAML file documents which claims are
statute-backed and which are this project's own reasoning, in its `description` and per-tier comments.
`MRN`/`PATIENT_RECORD`/`PRESCRIPTION_LAB_RESULT` are `restricted` in every pack, including `default.yaml` -
not a `healthcare.yaml`-specific elevation anymore. A 2026-08-20 review grounded this in **international**
standards rather than Pakistani statute (which has no dedicated federal health-data-privacy law at all):
GDPR Article 9 classifies health data as "special category" unconditionally, the same way Argus already
treated `BIOMETRIC_DATA`/`RELIGION`/etc. regardless of industry - health data was the one inconsistent case,
previously gated behind a healthcare-specific pack instead of the tier itself. `healthcare.yaml` now matches
`default.yaml` on every single tier value. See `policies/README.md` and `policies/STANDARDS.md` (the latter
covers the international-standards side; the former, the Pakistani statutory basis).

Any scan endpoint accepts an optional `?policy=<name>` query parameter (defaults to `default`); an
unrecognized name returns a 400 before any scan work happens (`_validate_policy` in `api/main.py`, called
up front by every endpoint — including async ones, before `.delay()`, so a bad name never reaches the
queue). Every scan response includes a `policy` field naming which pack was actually applied, so a
response is self-describing even if the caller didn't specify one explicitly.

## API (`api/main.py`)

Every endpoint below except `GET /health`, `GET /jobs`, and `GET /jobs/{id}` also accepts an optional
`?policy=<name>` query parameter (see [Policy engine](#policy-engine-enginepolicy)). Every endpoint below
except `GET /health` also requires the `X-API-Key` header when the deployment has one configured — see
[Authentication](#authentication-apiauthpy).

| Endpoint | Input | Behavior |
|---|---|---|
| `GET /health` | — | Liveness check |
| `POST /scan` | `{"text": str}` | Runs `detect_all` directly on the given text. Sync only — see [Sync vs async](#sync-vs-async) |
| `POST /scan/file` | multipart file upload | `file_connector.extract_text` → `detect_all`; 400 on unsupported type |
| `POST /scan/file/async` | multipart file upload | Same, but enqueues `scan_file_task`, records the submission (see [Job tracking](#job-tracking-apijobspy)), and returns `{"job_id"}`; rejects files over 10MB before enqueueing |
| `POST /scan/db` | `{"dsn", "table", "columns"?, "limit"?}` | Validates identifiers → `db_dispatch.scan_database` picks the engine from the DSN's scheme (Postgres/MySQL/MariaDB/SQL Server/Oracle/MongoDB) → 400 on unsupported scheme/connection/scan failure |
| `POST /scan/db/async` | same as `/scan/db` | Validates identifiers synchronously (fast 400 on bad input), then enqueues `scan_db_task` and records the submission |
| `POST /scan/db/discover/async` | `{"dsn", "max_tables"?, "limit"?}` (default 100/1000, cap 1000/10000) | **Async only** — no `table` at all; `db_dispatch.discover_and_scan_database` enumerates every table (collection, for MongoDB) the DSN's own user can see and scans each over one shared connection, mirroring `/scan/s3/prefix/async`'s "list, then scan each, skip a per-item failure rather than aborting" shape. Enqueues `scan_db_discover_task` and records the submission; no sync equivalent exists |
| `POST /scan/s3` | `{"bucket", "key"}` | `s3_connector.fetch_object_text` → `detect_all`; 400 on missing object/oversized/unsupported type |
| `POST /scan/s3/async` | same as `/scan/s3` | Enqueues `scan_s3_task`, records the submission, and returns `{"job_id"}` |
| `POST /scan/s3/prefix/async` | `{"bucket", "prefix"?, "max_objects"?}` (default `""`/500, cap 5000) | **Async only** — enqueues `scan_s3_prefix_task` and records the submission; no sync equivalent exists |
| `POST /scan/folder/async` | `{"path"?, "max_files"?}` (default `""`/500, cap 5000) | **Async only** — 400 unless `LOCAL_SCAN_ROOT` is configured (see `engine/connectors/folder.py`); `path` is relative to it, `""` = the whole root. Enqueues `scan_folder_task` and records the submission; no sync equivalent exists |
| `POST /scan/folder-upload/async` | multipart file list (`files`) + `?policy=&max_files=` (default 500, cap 5000) | **Async only** — the browser-upload alternative to `/scan/folder/async`: no `LOCAL_SCAN_ROOT` needed, since the caller's own `<input webkitdirectory>` selection sends the files directly. Each part's filename carries its relative path (e.g. `customers/a.txt`, via the browser's own `webkitRelativePath`); total upload capped at 100MB, checked incrementally as parts are read. Enqueues `scan_folder_upload_task` and records the submission; no sync equivalent exists |
| `POST /scan/archive/async` | multipart file (`file`) + `?policy=&max_files=` (default 500, cap 5000) | **Async only** — scans every member of an uploaded `.zip`/`.tar`/`.tar.gz`/`.tgz`/`.gz`/`.7z` (see `engine/connectors/archive.py`'s decompression-bomb caps). The archive's own compressed size is capped at 50MB before it's even opened; the format itself is validated synchronously (fast 400 for an unrecognized extension, same reasoning as `/scan/db/async`'s identifier check) before enqueueing. Enqueues `scan_archive_task` and records the submission; no sync equivalent exists |
| `GET /jobs` | `?limit=50` (capped at 200) | Every submitted job, newest first, each merged with its live Celery status; see [Job tracking](#job-tracking-apijobspy) |
| `GET /jobs/{job_id}` | — | Polls a Celery `AsyncResult`: `{"job_id", "status", "result"}` |
| `POST /jobs/{job_id}/retry` | — | Re-enqueues a failed job's original request; `s3`/`s3_prefix` only — see [Job retry](#job-retry) |
| `GET /scans` | `?limit=50&scan_type=<optional>` (limit capped at 200) | Recent scan history, newest first, without full match details |
| `GET /scans/{scan_id}` | — | One scan's full record, including matches; 400 on a malformed id, 404 if not found |
| `GET /data-map` | `?limit=200` (capped at 500) | `history.data_map` — one row per distinct source (file/table/S3 object) with a finding, not per scan, showing the highest tier ever seen; see the function's own docstring for the merge/exclusion rules |
| `DELETE /scans/{scan_id}` | — | Deletes one record on demand; `{"deleted": true, "id": ...}`; same 400/404 validation as `GET` |
| `POST /patterns` | `{"name", "pattern", "tier"}` | Creates a custom detector — see [Custom patterns](#custom-patterns-enginedetectorscustompy) |
| `GET /patterns` | — | Every custom pattern, enabled or not, newest first |
| `PATCH /patterns/{pattern_id}` | `{"name"?, "pattern"?, "tier"?, "enabled"?}` (all optional) | Partial update — only fields present are changed; 400 on invalid name/regex/tier, 404 if not found |
| `DELETE /patterns/{pattern_id}` | — | Deletes a pattern; `{"deleted": true, "id": ...}`; 404 if not found |

Every scan response (`ScanResponse`, `FileScanResponse`, `DbScanResponse`, `S3ScanResponse`, and the
`result` payload of `JobStatusResponse`) includes a top-level `scan_id`, `classification`, and a
per-match `sensitivity` field, computed by `classify_matches` + `overall_tier`. For async jobs, `scan_id`
and `job_id` are **the same value** — `api/tasks.py`'s tasks are declared with `bind=True` and use
`self.request.id` as the scan id, so `GET /jobs/{job_id}` and `GET /scans/{scan_id}` (once written) refer
to the identical record.

`POST /scan/db` error handling is deliberately asymmetric: a **connection failure**, across all five
engines, returns a generic "could not connect" message (`db_dispatch.DatabaseConnectionError` - no
underlying driver's exception text is forwarded, since the DSN embeds credentials and shouldn't leak into
an API response), but a **post-connection scan failure** (e.g. table doesn't exist) echoes the driver's
message, since schema errors don't carry credentials and the detail is genuinely useful for debugging a
typo'd table/column name. A DSN whose scheme doesn't match any supported engine is its own distinct 400
(`db_dispatch.UnsupportedDatabaseScheme`), listing the schemes it does accept. `POST /scan/s3` errors are
never scrubbed this way, since boto3 exceptions don't carry the caller's credentials in the first place
(those never left the server).

## Custom patterns (`engine/detectors/custom.py`)

Added 2026-08-12 at the user's request: a way to detect data specific to one organization (an internal
employee ID format, an asset tag scheme, ...) without writing a new built-in detector and rebuilding the
image. A custom pattern is just a name, a regex, and a sensitivity tier, created via `POST /patterns` and
applied to **every scan from then on** — `detect_all()` takes an optional `custom_patterns` argument
(`List[CustomPatternDef]`), loaded fresh from the database on every single scan call (`api/custom_patterns
.load_active_patterns()`), so toggling a pattern off or deleting it takes effect on the very next scan, no
restart needed.

**Why RE2, not Python's stdlib `re`, for these specifically.** Every built-in detector's regex is
developer-authored and reviewed before it ships - that trust doesn't extend to a pattern a user typed into
a dashboard form. A pattern like `(a+)+$` run against certain input takes *exponential* time under a
backtracking engine (stdlib `re`, and most other mainstream regex engines) - a real ReDoS vector, since
this pattern would then run against every scan's text from then on. `google-re2` (Google's RE2, BSD-3,
guarantees **linear-time matching by construction** - it physically cannot backtrack) closes this off
entirely rather than mitigating it: verified directly, `(a+)+$` against 40 `"a"`s compiles and searches in
effectively 0ms under RE2. The tradeoff, and it's a real one: RE2 doesn't support **lookahead/lookbehind
or backreferences** - which is not a missing feature, it's specifically the set of constructs that make a
regex engine backtrack in the first place, so excluding them is what makes the linear-time guarantee
possible. `validate_pattern()` compiles every submitted pattern under this exact same engine (not
stdlib `re`) at creation time - a pattern that would fail at scan time is rejected immediately instead,
with a message that explains the restriction rather than just failing silently later.

**Custom pattern names become detector names** (`Match.detector`), exactly like `CNIC`/`IBAN_PK`/etc. -
`api/custom_patterns.py` normalizes and validates them to the same upper-snake-case shape (`^[A-Z][A-Z0-
9_]{1,39}$`) and explicitly rejects any of the 33 built-in detector names, so a custom pattern can never
silently shadow (and corrupt the classification of) a real built-in one.

**Tier lookup is separate from the policy-pack YAML files.** A custom pattern's tier is per-installation
and stored in the database, not shipped config - it isn't in any `policies/*.yaml` file and has exactly
one tier the user picked, not a per-policy-pack variation. `classify_match`/`classify_matches`
(`engine/policy/engine.py`) now take an optional `custom_tiers: Dict[str, Tier]` argument, checked *before*
falling through to the selected policy pack, so a custom pattern's tier applies no matter which policy is
selected for that scan - and a detector name neither `custom_tiers` nor the pack mentions still fails
closed to `restricted`, same as before this feature existed.

**Wired into every scan path**, not just `POST /scan`: the sync endpoints in `api/main.py`, all four
Celery tasks in `api/tasks.py`, and - since `db_connector.scan_table`/`s3_connector.scan_prefix` call
`detect_all` *internally*, once per row/object, rather than the caller doing it - `engine/connectors/db.py`
and `engine/connectors/s3.py` both now also accept and thread through a `custom_patterns` parameter.

**Confidence is fixed at Medium** for every custom-pattern match: there's no format validation/checksum to
earn a higher tier from the way CNIC's mod-97 or a Luhn-checked card number can, but it's also not a loose
coincidental guess the way an un-contextualized NTN match is - the user wrote this exact pattern on
purpose, so Low would undersell it as much as High would oversell it.

**Editing (2026-08-13)**: `custom_patterns.update_pattern()` is a genuine partial update - name, pattern,
tier, and enabled can each be changed independently, and any field left unset keeps its current stored
value. Editing the regex gets exactly the same RE2 safety validation `create_pattern` uses - a pattern
already existing in the database is not a reason to skip the same check a brand-new one gets. Renaming
still enforces the unique-name and reserved-built-in-name rules. The dashboard's Edit button switches that
row into an inline form (name/pattern/tier + Save/Cancel) rather than a separate page, sharing the same
`RegexTester` component the add-pattern form uses.

**Live regex preview (2026-08-13)**: added after the user asked to make writing a pattern easier. The
add/edit forms run the in-progress pattern against a user-typed "test text" sample using the *browser's*
own regex engine (JavaScript's `RegExp`, not RE2) purely for instant feedback with no server round-trip -
type a pattern, paste a sample line, see immediately what it matches. Because this preview engine is more
permissive than RE2 (it supports lookahead/lookbehind/backreferences, which RE2 deliberately doesn't), a
pattern using one of those could look correct in the live preview and then get rejected on save - so the
preview also runs a quick client-side check for those constructs (`/\(\?[=!<]|\\[1-9]/`) and surfaces a
warning immediately, rather than letting that surprise the user only after they submit.

**A real test-infrastructure bug found writing this feature's tests, not a product bug**: the initial test
suite for this feature used many separate small `asyncio.run(...)` calls and a bare (non-`with`)
`TestClient(app)`, each of which gets its own fresh event loop under this codebase's per-loop connection
pool (`api/db.py`) - and so its own lingering Postgres connection. Combined with the rest of the test
suite, this pushed the real Postgres container (`deploy/docker-compose.dev.yml`, `max_connections=100`)
over its limit - a reproduced `asyncpg.exceptions.TooManyConnectionsError`, causing 18 unrelated tests to
fail. Fixed by consolidating each test to a single `asyncio.run()` call (one inner `async def` doing
several awaits, not several top-level `asyncio.run()` calls) and switching the HTTP-level tests to a
module-scoped `with TestClient(app) as client:` fixture, which reuses one loop/pool for every request made
through it instead of one per request.

## Authentication (`api/auth.py`)

Added 2026-08-10 to close a real gap: until this point, every endpoint was reachable by anyone who could
reach the API at all — no login, no key, nothing. `require_api_key` (a FastAPI dependency using
`fastapi.security.APIKeyHeader`) now gates every endpoint except `GET /health`, via a single shared key
read from the `API_KEY` env var (`api/config.py`) and checked against the request's `X-API-Key` header.

- **Unset `API_KEY` disables auth entirely — deliberately, not an oversight.** Local development and the
  existing test suite never set up any auth, and breaking all of them to force a key would have been a
  bigger regression than the gap this closes. A real deployment sets `API_KEY` (see the commented-out line
  in `docker-compose.dev.yml`) and gets it enforced; leaving it unset is an explicit choice by whoever runs
  the deployment, not a silent default that ships insecure without the operator knowing they need to act.
- **`hmac.compare_digest`, not `==`, for the key comparison** — avoids a timing side channel that could let
  an attacker narrow down a guessed key by how long a wrong-prefix comparison takes to fail.
- **`api/auth.py` reads `config.API_KEY` dynamically inside the dependency function**, not via `from
  api.config import API_KEY` at module load — the latter would bind the value once at import time and
  never see a later change, which specifically would have broken `api/tests/test_auth.py`'s
  `monkeypatch.setattr(config, "API_KEY", ...)` pattern (the same pattern `api/history.py` and
  `api/jobs.py`'s tests already relied on for their own module-level config values).
- **The dashboard** stores its copy of the key in the browser's `localStorage` (`Sidebar`'s "API key"
  field), not baked into the built JS bundle at Docker build time — this means an operator can set or
  rotate the key without rebuilding the `dashboard` container. It's a single shared secret for the whole
  deployment, not a per-user one, so browser-visible storage is an acceptable tradeoff for the operational
  simplicity it buys. Every request in `api.ts`'s `request()` wrapper attaches it as `X-API-Key`
  automatically when one is set; a 401 surfaces through the same `ApiError`/inline-banner path every other
  error already uses; a missing/wrong key returns FastAPI's own `{"detail": "Missing or invalid API key"}`
  body, so the message needs no special-casing to reach the user.

### Keycloak + role enforcement (`require_role`, added 2026-08-19)

A single shared key can't distinguish which human took an action, and can't express "some people should
only be able to read, not scan" — both real requirements once Argus is used by more than one person per
deployment. Rather than build another bespoke login system (a custom email/password/session system was
built and then discarded the same week, once it became clear real RBAC was the actual ask), Argus now
delegates identity to a self-hosted **Keycloak** instance (`deploy/keycloak/` — realm `argus`, hand-authored
and checked into `deploy/keycloak/argus-realm.json`, auto-imported by `start-dev --import-realm` on every
`docker compose up`, so a fresh checkout has a working realm with no manual setup). The realm defines two
roles, `admin` and `viewer`, and one public SPA client, `argus-dashboard` (PKCE S256, no client secret —
appropriate for a browser-only client that never runs server-side code).

- **`require_role(role: str)`** (`api/auth.py`) is a dependency *factory*, mirroring the shape of
  `require_api_key` but returning a fresh dependency per call so different routes can require different
  roles. As of this pass it gates exactly one endpoint, `POST /scan` (`require_role("admin")`) — the spec
  this was built against explicitly asked to prove the pattern end-to-end on one endpoint before rolling it
  out further; the other ~24 endpoints are still on `require_api_key` alone (see below for what that means
  once Keycloak exists alongside it).
- **Precedence when both a valid `X-API-Key` and a Bearer token could apply: the API key wins, and the
  token is never even inspected.** `require_role`'s dependency checks `api_key_valid(key)` first and
  returns immediately if it passes — a Keycloak token is only decoded/verified when no valid API key was
  presented. This matters for `triggered_by` (below): if both are sent, the row records `"api-key"`, not
  the token's identity.
- **No "open by default" fallback on `POST /scan` specifically** — a deliberate asymmetry from every other
  endpoint in this API (which still fully inherits `require_api_key`'s "unset `API_KEY` = wide open"
  behavior). The endpoint chosen to prove role enforcement always requires a real credential (a valid API
  key *or* a valid, correctly-scoped token); demonstrating that enforcement actually works, not staying
  consistent with the rest of the API's dev-friendly default, is the point of this one endpoint.
- **Token verification** (`decode_keycloak_token`) uses `PyJWT`'s `PyJWKClient` to fetch and cache the
  realm's published JWKS, verifies the RS256 signature and the `iss` (issuer) claim, and confirms `azp`
  (authorized party) equals `argus-dashboard` — i.e. that this token was actually issued for the Argus
  dashboard client, not some other client sharing the realm. **`azp` is checked instead of the more usual
  `aud` (audience)**: Keycloak only populates `aud` beyond the default `"account"` if the client has a
  custom Audience protocol mapper configured, which this realm deliberately doesn't set up, to keep the
  realm JSON minimal; `azp` is present on every token by default and carries the same information for a
  single-client realm like this one.
- **Two different URLs for two different purposes — `KEYCLOAK_URL` vs `KEYCLOAK_ISSUER_URL`** (both in
  `api/config.py`). The `api`/`worker` containers reach Keycloak internally at `http://keycloak:8080`
  (`KEYCLOAK_URL`, used only to fetch the JWKS) — but a token's `iss` claim reflects the Host header of
  whoever *requested* the token, which is the dashboard, talking to Keycloak's browser-facing address,
  `http://localhost:8080`. Verifying `iss` against the internal address would reject every real
  browser-issued token; `KEYCLOAK_ISSUER_URL` (defaulting to `KEYCLOAK_URL` when unset, which happens to be
  correct when both are reached the same way — e.g. running the test suite from the host) exists
  specifically to keep these two addresses independently configurable. Found by live-verifying against the
  real Docker stack after the in-process test suite (which never round-trips through the container's own
  env vars) passed cleanly.
- **`triggered_by`** (`scan_history.triggered_by`, nullable `TEXT`, `api/history.py`): populated with the
  Keycloak token's `email` claim when a scan was authenticated via a token, or the literal string
  `"api-key"` for the shared-key path, or left `NULL` for every scan-submission endpoint not yet migrated
  to `require_role`. Shown in the dashboard's History list and detail views.
- **Dashboard** (`dashboard/src/keycloak.ts`): one `keycloak-js` instance, initialized once at app startup
  with `onLoad: 'check-sso'` — this picks up an *existing* Keycloak session silently but never forces a
  redirect, so the dashboard stays fully usable with nobody signed in, matching local dev's
  open-by-default posture everywhere else. `api.ts`'s `request()` attaches `Authorization: Bearer <token>`
  to every request whenever a token is present — harmless for endpoints still on `require_api_key` alone,
  since that dependency only ever looks at `X-API-Key` and ignores `Authorization` entirely.
- **Deferred, not forgotten**: rolling `require_role` out to the rest of the Admin/Viewer endpoint matrix,
  an Admin-only "Users" page (list/invite/change-role/remove, as a thin wrapper over Keycloak's own admin
  API), and `triggered_by` on every scan-submission path rather than just `POST /scan`.

### Third-party integration keys (`api/integrations.py`, added 2026-08-20)

The shared `API_KEY` answers "keep the API from being wide open," but not "which third-party system did
this" (every such scan's `triggered_by` just said the literal string `"api-key"`) or "let me revoke just
this one integration" (revoking meant rotating the key for everyone). A new `integrations` table gives each
third party (the motivating example: an email server that wants to classify its own data) its own key,
independently issued and revoked, without touching the shared key or requiring a real Keycloak account.

- **`integrations` table**: `id`, `name`, `key_hash` (unique), `created_at`, `last_used_at` (nullable,
  bumped on every successful use), `revoked_at` (nullable — revoking sets this rather than deleting the row,
  so a revoked integration's past `triggered_by` history stays attributable to a name, not an orphaned id).
- **Key format and storage**: `argus_` + `secrets.token_urlsafe(32)` — the `argus_` prefix is the same
  recognizable-provider-prefix idea the [Custom Patterns](#custom-patterns-apicustom_patternspy) engine
  already looks for from other providers (a nice side effect: Argus's own scanner would recognize its *own*
  leaked keys). Stored as a **SHA-256 hash**, not bcrypt — this is a high-entropy random token being looked
  up by exact value, not a human-chosen password that needs stretching against guessing, so a plain fast
  hash is the correct tool, not the password-hashing one. The plaintext key exists exactly once, in
  `create_integration`'s return value — never stored, never retrievable again after that response.
- **Same trust level as the shared API key, deliberately**: `require_api_key` and `require_role` both try
  `integrations.resolve_key(key)` after the shared-key check fails. A valid integration key bypasses role
  checks entirely, same as the shared key already does — there's no per-integration permission scoping in
  this pass (which endpoints/roles an integration is limited to). Building a second RBAC system for
  integrations, on top of the one Keycloak already provides for humans, was judged not worth it until a real
  need for scoped integrations shows up.
- **Admin-only management endpoints** (`POST`/`GET /integrations`, `DELETE /integrations/{id}`) use
  `require_role("admin")` directly — these are new endpoints, not part of the 24 deliberately left on
  `require_api_key` from the Keycloak pass above, so there was no "existing endpoint" migration boundary to
  respect for them.
- **`POST /scan`'s `triggered_by`** extends from `principal.get("email") if principal else "api-key"` to
  also check `principal.get("integration")` — an integration-authenticated scan records the integration's
  *name*, not the generic `"api-key"` string, e.g. `"Email server integration"`.
- **Dashboard**: `keycloak.ts` gained `hasRole(role)` — the dashboard had no role-awareness at all before
  this (only `currentEmail()`). The "Integrations" nav item/page only appears when the signed-in user's
  token carries the `admin` role — the first role-gated UI in this dashboard, and convenience only, not the
  actual security boundary (`require_role("admin")` on the API is what actually enforces it; navigating to
  `/integrations` directly without the role just gets 403s from every API call the page makes).

## Async execution (`api/tasks.py`)

Every connector has a sync endpoint (blocks until the scan finishes) and an async twin (returns a
`job_id` immediately). `POST /scan` (raw text) deliberately has no async variant — it's pure regex over
caller-supplied text, effectively instant, and a queue would only add latency.

- **Celery app**: Redis is both the broker and the result backend (`REDIS_URL`, already provisioned in
  `docker-compose.dev.yml`). Results expire after 24h — this is a job-polling mechanism, not a durable
  scan history. A Postgres-backed audit trail was considered and explicitly deferred.
- **Tasks** (`scan_file_task`, `scan_db_task`, `scan_s3_task`, `scan_s3_prefix_task`) mirror their sync
  endpoint's logic exactly (`scan_s3_prefix_task` has no sync endpoint to mirror — it's async-only, since
  scanning N objects is exactly the kind of work the queue exists for), but return a plain
  JSON-serializable `dict` instead of a Pydantic model (Celery results must be JSON-safe). `scan_db_task`
  bridges the async `db_dispatch.scan_database` connector into Celery's sync task context via `_run_coro(...)` (see
  [Connection pooling](#connection-pooling-apidbpy) below — this used to be a bare `asyncio.run(...)`).
- **Prefix scans cap at N objects, they don't paginate for the caller.** `max_objects` (default 500, cap
  5000) bounds a single job's worst case instead of a continuation-token API — a prefix bigger than the
  cap comes back with `truncated: true` so the caller knows the result is partial, rather than silently
  incomplete. Re-running with a narrower prefix is the expected way to see the rest, for now.
- **Expected failures don't raise.** A bad file type, an unreachable DSN, or a missing S3 key are caught
  *inside* the task and returned as `{"error": "..."}` — the task still completes successfully from
  Celery's point of view (`status: success`), with the failure visible in the `result` payload. This
  keeps `GET /jobs/{id}` from needing to special-case Celery's own FAILURE state for outcomes that are
  routine (not bugs), and avoids JSON-serializing arbitrary Python exceptions.
- **Fast-fail before enqueueing.** `/scan/db/async` still validates table/column identifiers synchronously
  before calling `.delay()`, and `/scan/file/async` still checks the 10MB size cap first — obviously-bad
  input gets an immediate 400 instead of a wasted round trip through the queue.
- **Why 10MB for async file uploads specifically**: the file's bytes are base64-encoded into the Celery
  task's arguments and travel through the Redis broker as part of the message. There's no such limit on
  `/scan/file` (sync) beyond what FastAPI/uvicorn already tolerate, since that path never touches Redis.

`api/config.py` holds the environment-variable reads (`S3_ENDPOINT_URL`, `S3_REGION_NAME`, `REDIS_URL`,
`DATABASE_URL`, `SCAN_HISTORY_RETENTION_DAYS`) shared between `api/main.py`, `api/tasks.py`, and
`api/history.py`, so they don't drift.

## Connection pooling (`api/db.py`)

`api/history.py` and `api/jobs.py` write to Postgres on every scan and every job submission — the two
highest-volume write paths in the system. Until this pass, each call opened a brand new connection and
closed it when done ("one connection per call, no pool" — this doc used to say exactly that, and flagged
it as the thing to revisit if write volume grew). `api/db.py` replaces that with a shared `asyncpg.Pool`,
reused across both tables' writes.

- **Pooling only pays off if the same event loop keeps calling in** — an `asyncpg.Pool` is bound to the
  loop it was created on, and reusing it from a different loop raises. Before this pass, both call sites
  that mattered most created a *fresh* loop on every single write via `asyncio.run(...)`: three `def`
  endpoints in `api/main.py` ran in FastAPI's threadpool with no event loop of their own, and every Celery
  task in `api/tasks.py` wrapped its own Postgres write in its own `asyncio.run(...)`. A pool would have
  been created and immediately discarded on every call in both places — strictly worse than the old code,
  not better. Making pooling actually work required two changes alongside `api/db.py` itself:
  - **`api/main.py`**: `POST /scan`, `POST /scan/s3`, `POST /scan/s3/async`, and `POST /scan/s3/prefix/async`
    are now `async def` instead of a plain `def` — they run on and share uvicorn's one persistent event
    loop, the same loop every other endpoint already used, instead of getting a fresh throwaway loop from
    FastAPI's threadpool. `/scan/s3`'s one genuinely blocking call (`s3_connector.fetch_object_text` —
    boto3 has no async client) is now explicitly pushed onto a thread with `run_in_threadpool` instead of
    the whole endpoint running there, preserving the original non-blocking guarantee while letting
    everything else — crucially the history write — stay on the shared loop.
  - **`api/tasks.py`**: every task's Postgres write now goes through a `_run_coro(...)` helper that reuses
    one event loop for the worker process's entire lifetime (`loop.run_until_complete(coro)`), instead of
    `asyncio.run(coro)` tearing the loop down after each task. Safe specifically because Celery's default
    prefork pool runs one task at a time per worker process — nothing else can be driving that loop
    concurrently. (A `--pool=threads`/`--pool=gevent` worker would break that assumption; nothing in this
    deployment uses either.)
- **The pool cache is keyed by the running event loop** (a `WeakKeyDictionary`, not a single global), which
  is what keeps the above safe even where a persistent loop *isn't* guaranteed — most notably
  `api/tests/`'s many standalone `asyncio.run(...)` calls and bare `TestClient(app)` requests, each of
  which (absent an explicit `with TestClient(app) as client:` block) gets its own fresh loop per call,
  confirmed empirically before relying on it. Those paths still get a working result — one connection,
  discarded along with their loop — rather than crashing against a pool bound to an already-closed loop.
- **Pool sizing** (`min_size=1, max_size=10`) is a reasonable starting cap, not something measured against
  real load — revisit once there's an actual concurrent-write volume to tune against, same spirit as the
  connection-per-call choice it replaces.
- **Schema creation moved from "every call" to "once per process".** `history._ensure_schema` /
  `jobs._ensure_schema` now check a module-level flag before running `CREATE TABLE/INDEX IF NOT EXISTS`,
  instead of running it unconditionally on every acquired connection — harmless either way (`IF NOT
  EXISTS`), just no longer worth paying for once a process already knows the table's there.

## Job tracking (`api/jobs.py`)

Celery/Redis has no built-in way to list "every job ID that was ever submitted" - `AsyncResult` can only
answer "what's the status of *this* ID", which is fine for polling a single job but useless for a jobs-list
view with nothing to enumerate from. `api/jobs.py` closes that gap with a small Postgres-backed `jobs`
table, written once at submission time by each of the four async endpoints (right after `.delay()`).

- **This table stores *that* a job was submitted, never its status.** Only `id` / `scan_type` / `policy`
  / `source` / `submitted_at` / `retried_from` are written, and status is deliberately not one of them
  (`retried_from` - see [Job retry](#job-retry) - is lineage, not status; it's set once at insert and never
  updated). `GET /jobs` reads
  the submitted rows from Postgres and merges each one with a live `AsyncResult` lookup against Celery, the
  same way `GET /jobs/{id}` already does for a single job - so there's exactly one source of truth for
  status (Celery/Redis), and this table can't ever drift out of sync with it the way a duplicated,
  separately-updated status column could.
- **Source metadata follows the same no-secrets convention as `scan_history`.** The DB job's `source` is
  `{"table", "columns"}` - no DSN, mirroring `history.record_scan`'s existing DSN-free convention for the
  same scan type.
- **Same self-creating-schema, shared connection pool, fire-and-forget, and piggybacked-retention patterns
  as `api/history.py`** (see [Connection pooling](#connection-pooling-apidbpy) above and
  [Scan history](#scan-history-apihistorypy) below) - reusing `SCAN_HISTORY_RETENTION_DAYS` rather than
  adding a second retention knob for what's still an audit-adjacent table, not because job submissions and
  scan results have identical retention *requirements*, just that nothing so far has demanded they diverge.
- **`GET /jobs`'s `result` field is a trimmed summary, not the full match list.** `{"classification",
  "match_count"}` on success or `{"error"}` on failure - `GET /jobs/{id}` still returns the full matches
  array for the single-job polling case (`NewScanPage` needs it to render results inline), but a list
  showing many jobs at once has no reason to pull every match's metadata over the wire just to render a
  status pill.

## Job retry

`POST /jobs/{job_id}/retry` re-enqueues a failed job using its original stored request, so a caller doesn't
have to reconstruct the submission by hand. "Failed" covers both ways a job can fail (see
[Known behaviors](#known-behaviors)): an actual Celery `FAILURE`, or a task that ran to completion but
caught an expected error internally (`status: success` with an `"error"` key in `result`) - both return 400
"nothing to retry" if the job hasn't reached either state yet.

- **Only `s3` and `s3_prefix` jobs are retryable - `file` and `db` return a 400 explaining why, not a
  silent failure.** Retrying means replaying the *original request*, and `jobs.record_job`'s stored
  `source` is deliberately incomplete for the other two scan types: a file job's source is `{"filename"}`
  only (the uploaded bytes themselves are never persisted, by design - Argus never stores a second copy of
  uploaded content), and a DB job's source is `{"table", "columns"}` only (no DSN, since it carries
  credentials). There is nothing to replay for either. `s3`/`s3_prefix` need no credentials at all (S3 auth
  is server-side config - see [Connectors](#connectors-engineconnectors)) and their stored source
  (`bucket`+`key`, or `bucket`+`prefix`+`max_objects`) is the complete original request, so retrying them
  is safe and complete. `max_objects` is now stored in `s3_prefix`'s `source` (it wasn't before this
  endpoint existed) specifically so a retry reproduces the original request exactly rather than silently
  falling back to the 500 default.
- **A retry is a brand new job, not a resurrected one.** It calls the same `.delay()` the original submit
  endpoint would have and records a new row via `jobs.record_job` with a new task id - the old job's row
  and Celery result are untouched. The response is `{"job_id", "retried_from"}`, and `retried_from` is also
  *persisted* on the new job's row (a nullable `retried_from UUID` column added to `jobs` - see
  [Job tracking](#job-tracking-apijobspy)), not just returned once and forgotten, so `GET /jobs` can show
  lineage for every past retry, not only the one a caller happened to be looking at when it ran. No FK
  constraint on that column deliberately: retention can delete the row a retry points back to, and that
  should leave an unresolvable reference, not a broken one - there's nothing in Postgres to enforce or
  cascade.
- **`_ensure_schema` adds the column to already-existing deployments, not just fresh ones.**
  `CREATE TABLE IF NOT EXISTS` only applies its full definition to a table that doesn't exist yet - a `jobs`
  table created before this column existed needed `ALTER TABLE jobs ADD COLUMN IF NOT EXISTS retried_from
  UUID` run against it too, which `_ensure_schema` now does unconditionally alongside the `CREATE TABLE`.
  This is the project's first schema change to an already-shipped table - verified against the actual
  running Postgres container's `jobs` table (pre-dating this change), not just a fresh one, plus a test that
  drops the column and confirms `record_job` puts it back.
- **The dashboard's Jobs page** shows each row's lineage - "↻ retry of `<short id>`" for a job that came
  from a retry, "→ retried as `<short id>`" for a job that *has been* retried (computed client-side from the
  already-loaded list, not a second endpoint) - and a **Retry** button next to the error text, but only for
  `s3`/`s3_prefix` rows - mirroring the backend's `_RETRYABLE_SCAN_TYPES` set client-side, since a button
  that always 400s is worse than no button. Clicking it re-fetches the job list immediately so the new job
  appears (and resumes polling) without waiting for the next 3s tick.

## Scheduled scans (`api/schedules.py`, `api/crypto.py`)

A database table, S3 object, S3 prefix, or uploaded file can be set to rescan itself automatically on a
repeating interval, instead of a human resubmitting it each time. This is a passive scheduler only — it
never sends an alert or notification of any kind, it only causes a normal background scan to fire on a
timer.

- **One static Celery Beat entry, not one per schedule.** `celery_app.conf.beat_schedule` (`api/tasks.py`)
  has exactly one entry, `argus.poll_scheduled_scans`, firing every 60s. Beat itself never touches
  Postgres or decrypts anything — it only enqueues that one task on a timer; the actual work happens in a
  `worker` process that consumes it, same as any other Celery task. This is why the new `beat` compose
  service only needs `REDIS_URL` (the broker) and not `DATABASE_URL`/`SCHEDULE_ENCRYPTION_KEY` — see
  [Deployment](#deployment-deploy) below. `beat` must stay a singleton: a second replica would
  independently enqueue the same poll on its own timer, multiplying firings.
- **`poll_scheduled_scans_task` (in `api/tasks.py`) does the real work.** For each row where
  `enabled AND next_run_at <= now()`: atomically claim it (`schedules.claim_schedule`, an
  `UPDATE ... WHERE id = $1 AND next_run_at <= now() RETURNING *` that advances `next_run_at` and
  `last_run_at` in the same statement it checks "still due"), then call the *same* `scan_x_task.delay(...)`
  + `jobs.record_job(...)` pair the manual async endpoints in `api/main.py` already use. A scheduled
  firing is therefore indistinguishable from a manually-submitted async scan on the Jobs/History pages —
  there's no separate "schedule run log" to build or keep in sync. The atomic claim means an overlapping
  poll cycle (this task ran long, or the row was already grabbed) simply finds nothing to claim and skips
  it, rather than double-firing.
- **`next_run_at` is recomputed after firing, not on a fixed grid.** `now() + interval_minutes` at claim
  time, not `created_at + n * interval_minutes`. A fixed grid would let a worker outage accumulate a
  backlog of missed slots and then fire all of them back-to-back the moment the worker returns — a
  "catch-up storm" this passive tool has no reason to produce. Recomputing from `now()` is self-healing:
  downtime just shifts the whole future schedule later instead of compressing missed runs into a burst.
  Re-enabling a paused schedule follows the same rule (`api/schedules.py::update_schedule`) — resuming
  recomputes `next_run_at` from that moment, so a schedule paused for a week doesn't immediately fire a
  backlog on resume either.
- **`last_run_status`/`last_run_error`/`last_job_id` describe the *enqueue*, not the scan's outcome.** A
  row saying `"enqueued"` means the poll successfully called `.delay()` and `jobs.record_job` — whether
  the scan itself then succeeded or failed is, deliberately, tracked nowhere else but the normal
  Jobs/History flow (`last_job_id` links straight to it). This mirrors `api/jobs.py`'s own
  "status lives in exactly one place" principle (see [Job tracking](#job-tracking-apijobspy)) rather than
  introducing a second, potentially-drifting status field.
- **Scheduling a database scan is the one deliberate exception to "a DSN is never persisted anywhere".**
  Every other DSN handling path in this project (sync `/scan/db`, async `/scan/db/async`, `scan_history`,
  `jobs.source`) never writes a connection string to disk at all — see [Job retry](#job-retry) and
  [Scan history](#scan-history-apihistorypy). A schedule has to be replayed without a human resupplying
  it, so `scheduled_scans.dsn_encrypted` stores it, but only encrypted at rest via `api/crypto.py`
  (`cryptography`'s `Fernet`, a `SCHEDULE_ENCRYPTION_KEY` env var read dynamically off `api.config` the
  same way `api/auth.py` reads `API_KEY`, so tests can monkeypatch it). `SCHEDULE_ENCRYPTION_KEY` is unset
  by default; creating a `db`-type schedule then fails with a clear 400 explaining how to generate one,
  rather than either silently storing the DSN in plaintext or crashing on first use. S3/S3-prefix/file
  schedules are unaffected either way — S3 needs no credentials at all (server-side config, same as a
  normal S3 scan) and a file schedule's uploaded bytes aren't secret, just stored (as `BYTEA`) so the same
  file can be rescanned each interval.
- **Public API responses never include the secret/blob columns at all** — `GET /schedules`,
  `GET /schedules/{id}`, and the create/update responses select an explicit column list
  (`_PUBLIC_COLUMNS` in `api/schedules.py`) that excludes `dsn_encrypted` and `file_content` outright,
  rather than fetching everything and filtering afterward. `filename` is included despite living next to
  the blob columns, since it isn't secret and the dashboard needs it to show which file a `file`-type
  schedule rescans. Only `schedules.claim_schedule` (called exclusively by the firing logic above) ever
  selects the secret/blob columns, via `RETURNING *`.
- **`POST /schedules` (JSON, `db`/`db_discover`/`s3`/`s3_prefix`/`folder`) and `POST /schedules/file`
  (multipart) are two endpoints, not one Form-based one**, deliberately mirroring the existing split between
  `/scan/db`-style JSON-body endpoints and `/scan/file`-style `UploadFile` endpoints elsewhere in
  `api/main.py` — this keeps Pydantic's validation/type-coercion (e.g. `columns: Optional[List[str]]`,
  `limit: int = Field(gt=0)`) instead of hand-parsing `Form()` strings just to accommodate the one type that
  needs a file upload.
- **`db_discover` schedules encrypt/store the DSN exactly like `db` schedules do, but need no `table`** — the
  whole point is that every table comes from the database's own catalog *at firing time*, via the same
  `db_dispatch.discover_and_scan_database` a manual `POST /scan/db/discover/async` call uses, so a table
  added to the source database after the schedule was created is picked up automatically on the next fire,
  with no need to edit or recreate the schedule.
- **`folder` schedules need neither a DSN nor a stored file** — `path`/`max_files` are the only config, and
  neither is a secret (a relative path under `LOCAL_SCAN_ROOT` isn't a credential the way a DSN is), so
  there's nothing to encrypt. Whether the server allows this at all is gated by `LOCAL_SCAN_ROOT` at
  request/firing time, the same split `db_discover` uses for `scan_database`'s own dependency - not
  validated inside `_validate_source`.
- **`interval_minutes` has a server-side floor of 5** — mainly a guard against a typo (e.g. seconds
  entered where minutes were meant) hammering a source unintentionally; nothing could fire more often than
  the 60s poll interval anyway. `PATCH /schedules/{id}` only accepts `enabled`/`interval_minutes` —
  changing the underlying source means delete-and-recreate, kept deliberately narrow rather than
  re-validating/re-encrypting an in-place config edit.
- **Live-verified against the real Docker stack** (not just the unit/integration test suite): created a
  real schedule, backdated its `next_run_at` to force it due, observed Celery Beat's log send the poll
  task within one 60s tick, confirmed the resulting job in `GET /jobs` and its `last_job_id` linkage, and
  confirmed a second consecutive poll tick did not re-fire it.

## Scan history (`api/history.py`)

Every scan — sync or async, any source type — writes a row to a `scan_history` table in Postgres:
sync endpoints write inline before returning; Celery tasks write after finishing, right before returning
their result dict.

- **The matched value is never persisted.** `_strip_matched_text` is the single place this is enforced -
  every match dict passed to `record_scan` has its `"text"` key removed before the `INSERT`, regardless
  of which endpoint or task called it. What *is* stored: detector type, confidence, sensitivity, span
  offsets, and source-location metadata (filename / bucket+key / table+column+row) - enough to say *what
  kind of thing was found and where*, never the sensitive value itself. This was a deliberate call: a
  classification tool's own audit log becoming a second copy of the sensitive data it found would be a
  real risk, not just an inconvenience.
- **Schema is self-creating.** `CREATE TABLE IF NOT EXISTS` / `CREATE INDEX IF NOT EXISTS` run once per
  process (via `_ensure_schema`, see [Connection pooling](#connection-pooling-apidbpy) above), rather than
  as a separate migration step or a startup hook. Avoids a race between the `api` and `worker` containers
  over which one creates the table first — both simply run the (idempotent) DDL the first time either one
  needs the table.
- **Connections are pooled**, not opened fresh per call — see [Connection pooling](#connection-pooling-apidbpy)
  above for the pool itself and the loop-reuse changes elsewhere that make it actually pay off.
- **Retention is piggybacked on writes, not a scheduled job.** `record_scan` runs a
  `DELETE FROM scan_history WHERE created_at < now() - make_interval(days => N)` (N = `SCAN_HISTORY_
  RETENTION_DAYS`, default 90, in `api/config.py`) immediately before its own `INSERT`, on every call.
  No Celery Beat, no cron container - just reusing the write path that already exists. The tradeoff: cleanup only happens
  when scans are actively occurring (fine for an audit table - nobody's checking retention on a system
  nobody's using), and the existing `created_at` index keeps the `DELETE` cheap even when it matches
  nothing. A cleanup failure is logged and swallowed, same as the write itself - it must never block
  recording the scan that triggered it.
- **Manual deletion is not fire-and-forget, unlike everything else in this module.**
  `history.delete_scan()` (behind `DELETE /scans/{id}`) is the one function here that lets its exceptions
  propagate. Every other function in `api/history.py` swallows and logs, because it's a side effect of
  some other primary action (recording a scan, expiring old rows) that must not fail just because
  Postgres hiccupped. A delete request *is* the primary action - if it fails, the caller explicitly asked
  for something to happen and needs to know it didn't, not be told everything's fine when it isn't. Hard
  delete via `DELETE ... RETURNING id`, not a soft-delete/archival flag - there's no such concept
  anywhere else in this table, so a "manual delete" that behaved differently from the automatic retention
  deletes above it would be a real inconsistency, not just a missing feature.
- **Recording never breaks the scan.** `record_scan` catches its own exceptions and logs (via the stdlib
  `logging` module) rather than raising - a Postgres hiccup should not turn a successful scan into a
  failed API response. This is also why `record_scan` is fire-and-forget: nothing downstream depends on
  the write having succeeded.
- **Async task testing note**: calling a Celery task directly (`scan_file_task(...)`) rather than via
  `.delay()` or `.apply(...)` leaves `self.request.id` as `None` (no real request context is built), which
  `record_scan` would then fail to use as a UUID - caught and logged, not raised, but it does mean the
  scan silently isn't recorded. `api/tests/test_tasks.py` uses `.apply(args=...)` specifically to get a
  real request id and exercise this properly.

## Dashboard (`dashboard/`)

A React 19 + TypeScript + Tailwind v4 admin UI, built with Vite and routed client-side with
`react-router` (v8 - note the package is `react-router`, not `react-router-dom`; the two merged as of
v7→v8, and using `react-router-dom` at the time this was built pulled in a range of packages with a known
CVE).

**Visual design (2026-08-13 redesign, several follow-up passes since)**: a persistent left sidebar
(`Sidebar.tsx`, replacing an earlier top nav bar) with a purpose-built "Aperture" logo mark
(`ArgusLogo.tsx`, nested `<div>`s - a circle, an inset ring, a center dot, two cutout bars - not an image
asset), IBM Plex Sans/Mono typography, and a manual light/dark theme toggle (`ThemeToggle.tsx`, backed by
`localStorage` and a `data-theme` attribute on `<html>` that out-specificities the OS-preference media
query in both directions) in addition to following the OS preference by default. Every color/spacing
token lives in `dashboard/src/index.css` as CSS custom properties, so the whole visual system is one file
to retheme. `Home` (`/`) is the landing page: a stats row (total scans + a tile per sensitivity tier), a
"Sensitivity mix" card (a proportional segmented bar, not a chart - matches a supplied design reference's
actual treatment more closely than an earlier donut-chart attempt did), an "Active scans" panel
(currently running/recently-failed jobs, pulled via the same `useJobs` hook `JobsPage` uses), and recent
activity. Below are the original core views plus what's been added since:

- **New scan** (`/scan`) — a five-way tab (Text / File / Database / S3 / S3 Prefix), pick a policy pack,
  submit. Every completed scan renders as a self-contained "report" (`ScanReportView.tsx` - classification
  badge, source/policy summary, a sensitivity-tier breakdown, the full match table, and its own CSV/PDF
  download) - the same component reused on the History detail page below, since both show the identical
  shape of data.
  - **Text** always runs synchronously (`POST /scan`) - no async endpoint exists for it, since it's pure
    regex with no I/O to hide behind a queue.
  - **File / Database / S3** default to the *synchronous* endpoints and render the result inline, but each
    has a "Run in background" checkbox that switches to the matching `/async` endpoint instead. When
    checked, the page submits, gets a `job_id` back, and polls `GET /jobs/{job_id}` (every 800ms, 2-minute
    timeout) until it resolves - the submit button's label tracks the live status
    (`Waiting for job… (started)`) while this happens. A `result.error` string inside a `"success"` job
    (the task-ran-fine-but-the-scan-itself-failed case - see [Known behaviors](#known-behaviors)) is
    surfaced through the same error UI as a synchronous 400, not treated as a separate case.
  - **S3 Prefix** is always async - there's no sync endpoint for it to fall back to - and has no toggle to
    show. Its result includes `scanned_keys`, `skipped` (an expandable list of which objects were skipped
    and why), and a `truncated` warning when the prefix had more objects than the cap allowed; the matches
    table's existing `key` column (already built for history detail) shows which object each match came
    from.
  - The **Database** tab's connection-string field is `type="password"` (masked) with `autoComplete="off"`
    - it's sent as-is to the API for that one request and is never written to `scan_history` (the
    backend's `source` metadata for a DB scan is `{table, columns, rows_scanned}` - no DSN) or stored
    anywhere in the browser beyond the component's own state.
  - The **S3** tabs only need `bucket`/`key` (or `bucket`/`prefix`) - no credentials ever pass through the
    browser at all, since S3 auth is server-side config (see [Connectors](#connectors-engineconnectors)
    above).
- **Jobs** (`/jobs`) — every background job ever submitted (`GET /jobs`, including one fired by a
  [schedule](#scheduled-scans-apischedulespy-apicryptopy) - indistinguishable from a manual submission
  here), newest first, rendered as a per-job card rather than a table (restyled 2026-08-17 to match a
  supplied design reference's "Jobs in flight" treatment, since no dedicated Jobs-list mockup existed to
  follow literally): submitted time, type, source, policy, a status pill (pending / started / success /
  failure), and, once resolved, either
  the classification + match count (linking through to that job's `/scans/:id`, since `scan_id == job_id`)
  or the caught error. Polls the whole list every 3s, but only while at least one listed job is still
  pending/started - stops automatically once everything's terminal, so an idle Jobs tab with nothing
  in-flight doesn't keep hitting the API. This is the only way to find a background job that's still
  running or that failed before it ever reached `scan_history` (a failed scan inside a "successful" Celery
  task - see [Known behaviors](#known-behaviors) - never calls `record_scan`, so it would otherwise be
  invisible once its 24h Redis result expires). Failed `s3`/`s3_prefix` jobs get a **Retry** button next to
  the error text (see [Job retry](#job-retry)) - `file`/`db` jobs don't, since there's nothing stored to
  replay for them.
- **History** (`/scans`) — lists `GET /scans`, filterable by scan type.
- **History detail** (`/scans/:id`) — `GET /scans/{id}`: classification, source metadata, and the matches
  table. Since history matches never carry the matched value (see [Scan history](#scan-history-apihistorypy)
  above), `types.ts`'s `HistoryMatch` type has no `text` field at all - the UI can't accidentally render
  something that was never sent to it. A **Delete scan** button calls `DELETE /scans/{id}`, gated behind a
  native `window.confirm()` prompt since the deletion is irreversible; on success it navigates back to
  `/scans`, and a failed delete surfaces through the same inline error banner the page already uses for a
  failed load. Also shows the same `ScanReportView` the New Scan page uses (see above).
- **Reports** (`/reports`) — a type filter, a sensitivity-mix breakdown across everything matching it, and
  bulk CSV/PDF export (`lib/reportExport.ts`: CSV is one file with a Summary section then a blank line
  then a Detail section, Excel-openable; PDF via a *dynamically imported* `jsPDF`/`jspdf-autotable` -
  moved off a static import specifically because it pulled in `html2canvas`/`dompurify` and pushed the
  main bundle over Vite's 500kB warning threshold, so only a visitor who actually clicks "Export PDF" pays
  for it). The same export button pair also lives on the History page. Every row in both History and
  Reports additionally has its own CSV/PDF download (`RowExportButtons.tsx`) that fetches that one scan's
  full detail on click and reuses the same single-scan export path `ScanReportView` uses - a scan's report
  can be downloaded without opening it first.
- **Custom patterns** (`/patterns`) — add/list/edit/enable-disable/delete a user-defined regex detector,
  with a live client-side (JavaScript-regex) preview against sample text for instant feedback, flagging
  lookahead/lookbehind/backreference usage since the real server-side engine (RE2) doesn't support them -
  see [Custom patterns](#custom-patterns-enginedetectorscustompy) below for why.
- **Scheduled scans** (`/schedules`) — create/list/pause-resume/delete a recurring scan config (see
  [Scheduled scans](#scheduled-scans-apischedulespy-apicryptopy) above), reusing New Scan's per-source-type
  field layout for the create form. A database schedule's connection-string help text is deliberately
  different from New Scan's ("never saved") copy, since it becomes actively false in this one context -
  replaced with accurate at-rest-encryption copy explaining `SCHEDULE_ENCRYPTION_KEY`.

**How it talks to the API**: every request goes through `/api/...`, not directly to port 8000. In the
built container, `nginx.conf` proxies `/api/` to `http://api:8000/` (stripping the prefix) and falls back
to `index.html` for any other path, so client-side routes like `/scans/abc123` don't 404 on a hard
refresh. For local `npm run dev`, `vite.config.ts`'s dev-server proxy does the same thing against
`localhost:8000`, so the frontend code never needs to know which mode it's running in. `api.ts`'s
`request()` wrapper attaches `X-API-Key` automatically when the NavBar's key field has one set - see
[Authentication](#authentication-apiauthpy).

**Verification history**: every addition to this dashboard has followed the same two-step pattern, since
no browser/screenshot tool is available while building it - first exercise the exact API calls each page
makes directly against the real running containers (build/lint clean, requests reproducing precisely what
the UI code sends, responses matching what the components expect), then have the user confirm it visually
in an actual browser afterward. The original three views (New Scan text/file, History, History detail)
and the Database/S3 single-object tabs have both been through this full cycle and are browser-confirmed.
The async "run in background" toggle and the S3 Prefix tab were HTTP-level verified the same way -
including a real round trip through a live Celery worker (submit → poll → resolved job, `scan_id`
matching `job_id`) and a real prefix scan against mixed content (skip-on-error, `key`-tagged matches) -
but have **not yet** been separately confirmed in a live browser. The History detail page's **Delete scan**
button and the **Jobs** page (submit an async file scan through the same `/api` proxy path the UI uses →
confirm it appears in `GET /jobs` → confirm it resolves to `success` with the expected
classification/match count → confirm its `job_id` links to a real `/scans/{id}` record) were both
HTTP-level verified and have since been browser-confirmed by the user, as has the Jobs page's **Retry**
button (resolve a failed `s3` job → retry → confirm a new, independently-tracked job with the same source).
The retry **lineage display** ("↻ retry of …" / "→ retried as …") was HTTP-level verified against a real
two-hop retry chain through the live containers (job → retry → retry-of-the-retry, confirming each hop's
`retried_from` resolves correctly) but has **not yet** been confirmed in a live browser.

The dashboard container serves a production build, not a hot-reload dev server - `npm run dev` locally
(against `docker compose up api worker postgres redis`, or an API running any other way) is the fast
iteration path; rebuilding the `dashboard` image is the way to pick up changes when running the full
compose stack.

## Deployment (`deploy/`)

`docker-compose.dev.yml` runs six services, all sharing one Postgres and one Redis:

- **`api`** — `api.Dockerfile`, port 8000, runs `uvicorn api.main:app`. Installs `tesseract-ocr` via
  `apt-get` before the Python dependencies - the actual OCR engine the `.png` connector needs at runtime
  (`pytesseract` is a pip-installed wrapper around this CLI binary, not an OCR engine itself). Needs
  `SCHEDULE_ENCRYPTION_KEY` set (see [Scheduled scans](#scheduled-scans-apischedulespy-apicryptopy)) for
  `db`-type schedule creation to work — encryption happens synchronously in this process.
- **`worker`** — the *same image* as `api` (same `api.Dockerfile`, same `tesseract-ocr` install), just
  runs `celery -A api.tasks worker` instead. No second Dockerfile to keep in sync. Also needs
  `SCHEDULE_ENCRYPTION_KEY` — this is the process that decrypts a scheduled DB scan's DSN when firing it.
- **`beat`** — same image as `worker` again, runs `celery -A api.tasks beat` instead. Only needs
  `REDIS_URL` (see [Scheduled scans](#scheduled-scans-apischedulespy-apicryptopy) for why it doesn't need
  Postgres or the encryption key). Must stay at exactly one replica.
- **`dashboard`** — `dashboard/Dockerfile` (multi-stage: `node` build, `nginx` serve), port 3000 (mapped
  to nginx's port 80 inside the container).
- **`postgres`** (16-alpine, port 5432) — both Argus's own metadata store (the `scan_history` table) and,
  in dev, a convenient target to scan against via `/scan/db`. The same instance serves both roles in this
  compose file; nothing stops pointing `DATABASE_URL` at a separate instance in a real deployment.
- **`redis`** (7-alpine, port 6379) — Celery's broker and result backend (previously provisioned but
  unused; wired up as of the async-scanning work).

`engine/`, `api/`, and `policies/` are bind-mounted into both `api` and `worker` for live reload during
development; the Dockerfile's own `COPY` of those directories only matters for a built image used outside
`docker compose up` with mounts. `dashboard` has no such mount - it's a built static image, not a
live-reload dev server (see above).

## Licensing (`scripts/check_licenses.py`)

Argus ships Apache-2.0, so no dependency may be GPL or AGPL licensed (LGPL is allowed — it permits
dynamic linking). `make check-licenses` runs a script that inspects every installed package's
`importlib.metadata` license/classifier fields and fails the build if `GPL` appears without `LGPL` also
present, or if `AGPL` appears at all. This is why `asyncpg` (Apache-2.0) was chosen over `psycopg`
(LGPL) for the Postgres driver, even though LGPL would have passed the check too. `boto3`, `celery`,
`redis` (the Python client), `openpyxl` (`.xlsx`), `python-docx` (`.docx`), `pypdf` (`.pdf`), `Pillow`
(image handling), `pytesseract` (the OCR wrapper for `.png`), `google-re2` (the ReDoS-safe engine
behind [custom patterns](#custom-patterns-enginedetectorscustompy)), and `cryptography` (the `Fernet`
symmetric encryption behind [scheduled DB-scan DSNs](#scheduled-scans-apischedulespy-apicryptopy)) are
Apache-2.0/BSD-3/MIT/MIT/MIT/BSD-3/MIT-CMU/Apache-2.0/BSD-3/Apache-2.0-or-BSD-3 respectively and all
clear the same gate. `.doc`/`.xls` (the legacy
Word/Excel binary formats) are deliberately unsupported partly *because* of this gate - the realistic
library options for reading them pull in GPL-licensed tooling in places, which this project can't ship.

**`_license_strings` gap found and fixed while adding these dependencies (2026-08-10)**: `pypdf` and
`Pillow` both declare their license only via PEP 639's `License-Expression` metadata field, with an empty
legacy `License` field and no `License ::` classifiers at all. The check previously only read those two
older fields, meaning a GPL/AGPL package using only the newer `License-Expression` style would have
passed silently - not because it was verified safe, but because it was never actually read. Now reads all
three (`scripts/tests/test_check_licenses.py` covers each one, plus a package that hides an `AGPL` in
`License-Expression` behind a permissive-looking classifier - still caught).

## Known behaviors

- **Detectors overlap, but a fully-contained weaker match is suppressed.** A single piece of text can
  trigger multiple detectors on overlapping spans - e.g. the tail of a dashed CNIC (`...-1234567-1`) or the
  last 7 digits of a `MOBILE_PK` number (`0300-`**`1234567`**) also matches the bare-7-digits `NTN`
  pattern. Each detector still answers "does this look like *my* type of data" independently, but
  `detect_all` (`engine/detectors/__init__.py`, `_is_outclassed`) drops a match when a *different*
  detector's match fully contains its span **and** is at least as confident about it - so a High-confidence
  `CNIC`/`MOBILE_PK` match suppresses the `NTN` guess buried inside it, rather than both showing up as if
  they were two independent findings about two different pieces of data. This was a real, reported
  confusion, fixed in two passes:
  - **2026-08-08, first pass**: a plain phone number scan showed a spurious `NTN` match and got
    over-classified to `confidential` as a result. Fixed with a rule requiring the containing match to be
    *strictly* more confident - which covered this case, since the incidental `NTN` match was Low and the
    phone number was High.
  - **2026-08-08, second pass, same day**: that strict-inequality rule turned out to have a gap. Structured
    text with fields close together - `"CNIC: 30001-1000001-2 NTN: 1000001-1"` - let the **second** field's
    `"NTN:"` label fall inside the *first* field's incidental CNIC-tail match's own 40-char keyword window,
    pushing that spurious match to High too - a tie with the CNIC's own High confidence, which the strict
    rule didn't suppress. Fixed by splitting the rule: a containing match strictly larger than what it
    contains only needs to be *at least as* confident to suppress it (this is what actually fixes the
    labeled-fields case); an *identical*-span match still needs to be *strictly* more confident, so two
    detectors independently agreeing on the exact same span at equal confidence are still both kept, not
    treated as a coincidental tie to drop.
  - Suppression stays narrow in every other respect: same-detector matches never suppress each other, and
    non-containing matches never suppress each other. A genuinely standalone coincidental number (nothing
    else in the text explains those digits) still gets its Low-confidence flag; that "fail toward
    over-classifying for truly ambiguous data" tradeoff is unchanged - only the double-counting-the-same-
    digits case (in its two forms above) was fixed.
  - **A third surface of the same underlying pattern showed up in `.pdf` scans (2026-08-10)** - not an
    overlap this time, but the same root cause (`NTN`'s bare-digit pattern being the loosest of the six,
    so it's the one still willing to match when everything else has failed to match anything at all). See
    [Connectors](#connectors-engineconnectors)'s `.pdf` narrow-table-column-wrapping entry.
- **An individual's NTN is their CNIC, not a separate number.** FBR uses the 13-digit CNIC itself as the
  NTN for individual taxpayers (only companies/AOPs get a distinct 7-digit NTN) - confirmed via research
  during the 2026-08-07 detector format review. The `NTN` detector's 7-digit pattern deliberately isn't
  extended to also match 13-digit runs for this case: the `CNIC` detector already matches that same digit
  run and classifies it at `restricted` (higher than `NTN`'s `confidential`), so nothing goes undetected
  or under-classified - it's just labeled `CNIC` rather than `NTN` in an individual-tax context.
- **A "successful" async job can still contain an error.** `GET /jobs/{id}` returning `status: success`
  means the *task ran to completion*, not that the *scan itself* found nothing wrong. Check for an
  `"error"` key inside `result` before treating a success status as "scan came back clean."
- **A "successful" prefix scan can still have skipped objects.** Similarly, `scan_s3_prefix_task`
  succeeding doesn't mean every object under the prefix was scanned — check `skipped` (which objects, and
  why) and `truncated` (whether the prefix had more objects than `max_objects` allowed) before treating an
  empty `matches` list as "nothing sensitive in this prefix."

## Not yet built

- **Sign-off from an actual Pakistani regulatory/legal professional on the industry policy packs.** A
  2026-08-07 review (see `policies/README.md`) found real statutory backing for the baseline claim that
  each data type must be kept confidential (NADRA Ordinance 2000, Income Tax Ordinance 2001 §216, PECA
  2016 §38, PTA's Subscribers Antecedents Verification Regulations 2015) but — because no Pakistani law
  grades these data types' relative sensitivity — confirmed there's no regulatory source for the specific
  tier *values*, especially the cross-industry differences between packs. Those remain engineering
  judgment, honestly labeled as such in each pack's YAML and in `policies/README.md`, and still need
  review by someone with real regulatory/legal expertise before being relied on for compliance decisions.
- **OCR for scanned/image-only PDFs.** `.pdf` extraction (`engine/connectors/file.py`) only reads a PDF's
  existing text layer via `pypdf` - a PDF that's actually a scan or photo yields little or no text, since
  rendering PDF pages to images first (to feed the same OCR pipeline `.png` already uses) was judged a
  materially bigger dependency than reading text a PDF already carries. Worth revisiting if scanned-PDF
  uploads turn out to be common in practice.
- **Legacy `.doc`/`.xls` and image formats other than `.png`.** The pre-2007 binary Word/Excel formats
  are deliberately unsupported - the realistic library options for reading them either don't exist in
  pure Python or pull in GPL-licensed tooling this Apache-2.0 project can't ship (see
  [Licensing](#licensing-scriptscheck_licensespy)). `.jpg`/`.jpeg` and other image formats aren't wired
  into the OCR connector yet either - not a licensing concern like the legacy document formats, just not
  asked for yet; extending `_EXTRACTORS` to cover them is a small, contained change once needed.
- **Multi-user authentication/authorization.** The single-shared-API-key model (see
  [Authentication](#authentication-apiauthpy)) answers "can this client reach the API at all," not "which
  user did this" — there's no concept of separate accounts, roles, or per-user audit trail. Deliberately
  out of scope for this pass; a real per-user identity system is a substantially bigger feature (user
  table, session/token handling, a login UI) that can be layered on top of the current gate later if an
  organization actually needs to distinguish who ran a given scan, rather than just gating the API itself.
