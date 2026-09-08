# Policies

Policy packs map each detector's data type to a sensitivity tier (`public` / `internal` / `confidential` / `restricted`). Loaded and evaluated by `engine/policy/`, selected per request via `?policy=<name>` on any scan endpoint (defaults to `default`).

- `default.yaml` — the baseline pack, used when no `policy` is specified.
- `banking.yaml`, `telecom.yaml`, `government.yaml`, `healthcare.yaml` — industry packs.
- `eu-gdpr.yaml`, `uae-pdpl.yaml` — international samples, re-tiering the same detector types against
  EU GDPR and the UAE's PDPL instead of Pakistani statute. These exist as a template: Argus can't ship
  a pack for every country by itself, so **contributions adding your own country/region are welcome** —
  see [`CONTRIBUTING.md`](./CONTRIBUTING.md) for the format and what a review looks for.

## Regulatory basis (reviewed 2026-08-07)

Pakistan has no law that grades personal/financial/health data into a formal multi-tier classification scheme the way these packs do (`public`/`internal`/`confidential`/`restricted`) — that grading is engineering judgment, not derived from statute, and remains so after this review. What real Pakistani law *does* establish is a set of sector-specific confidentiality duties, each carrying criminal penalties, for the specific data types these detectors find:

- **CNIC** — National Database and Registration Authority Ordinance, 2000: a confidentiality duty on anyone handling NADRA's registration data, with criminal penalties (imprisonment up to 5 years, fine up to Rs 1,000,000) for unauthorized disclosure.
- **NTN** — Income Tax Ordinance, 2001, §216: a strong statutory confidentiality bar on taxpayer records that explicitly overrides several other disclosure laws.
- **Mobile numbers / telecom subscriber data** — PTA's Subscribers Antecedents Verification Regulations, 2015: operators must keep subscriber information (the CNIC-to-SIM link this detector is really about) confidential.
- **All personal/sensitive data, cross-sector** — Prevention of Electronic Crimes Act, 2016, §38: up to 3 years' imprisonment and/or a fine up to Rs 1,000,000 for transferring personal or sensitive data without consent. This is Pakistan's only enacted general-purpose data-protection backstop.
- **IBAN / bank account data** — no dedicated statute found specifically for account-number confidentiality; covered by the general PECA §38 duty and by SBP's AML/CFT and KYC/CDD regulatory framework (which governs *collection*, not classification — SBP's Enterprise Technology Governance & Risk Management Framework, BPRD Circular 5/2017, was checked directly and does not define data classification tiers either).
- **MRN / medical records** — no dedicated federal health-data-privacy statute exists. The Mental Health Ordinance, 2001 covers only mental-health patient confidentiality specifically; general health record confidentiality otherwise rests on professional ethics (PMDC's Code of Ethics) and provincial healthcare commission acts (Punjab 2010, Sindh 2013), not a data-protection statute with defined penalties.
- **Passport numbers** (added 2026-08-08) — the Passport Act, 1974 governs passport issuance, administered by the Directorate General of Immigration & Passports (DGIP); no specific confidentiality clause was independently verified within it. SBP's AML/CFT KYC/CDD framework already lists CNIC/Passport/NICOP/POC together as acceptable identity documents for account opening, and Pakistan's (still unenacted) Personal Data Protection Bill groups passport numbers with CNIC as "sensitive personal data" requiring enhanced protection — directional support, not binding.
- **Personal Data Protection Bill, 2023** — drafted, cabinet-approved, and pending in the Senate since 2023 (still stalled as of a January 2025 committee session); **not enacted law** as of this review. It would introduce an explicit "sensitive personal data" category if passed, but can't be cited as binding today.

None of the above sources grade *relative* sensitivity between these data types or between industries — each just says "this specific thing must be kept confidential, or else." So the tier values in these packs, and especially the cross-industry differences between them (e.g. NTN being `restricted` in `banking.yaml` but `internal` in `telecom.yaml`), remain engineering judgment about how each data type is *used* in that industry's context, not something derived from regulatory tier language. This review grounds the "why does this data type matter here at all" reasoning in real statutes; it does not — because it cannot — source the specific tier gradient from regulation. Each YAML file's `description` and inline comments now say which claims are statute-backed and which are this project's own reasoning. Review with someone who has real Pakistani regulatory/legal expertise before relying on any of this for actual compliance decisions.

`healthcare.yaml`, along with every other pack, treats `MRN`/`PATIENT_RECORD`/`PRESCRIPTION_LAB_RESULT` as `restricted` unconditionally as of the 2026-08-20 international-standards review below — not an industry-specific elevation anymore.

## 2026-08-11 batch: 27 new detector types

Added in one pass: DOB, `NAME_ADDRESS_COMBO`, `BIOMETRIC_DATA`, `CREDIT_CARD`, `EMAIL`, `IP_ADDRESS`, `GPS_COORDINATES`, `API_KEY`, `PASSWORD`, `VEHICLE_REGISTRATION`, plus 12 document/content-category "mentions" (`TRANSACTION_RECORD`, `PATIENT_RECORD`, `PRESCRIPTION_LAB_RESULT`, `INSURANCE_DETAILS`, `CDR`, `CHAT_CONTENT`, `COURT_RECORD`, `EMPLOYEE_RECORD`, `PERFORMANCE_REVIEW`, `CONTRACT`, `TRADE_SECRET`, `MNA_DOCUMENT`) and 5 GDPR-style special-category attributes (`RELIGION`, `POLITICAL_AFFILIATION`, `ETHNICITY`, `SEXUAL_ORIENTATION`, `CRIMINAL_RECORD`). See each YAML's inline comments for the specific tier reasoning and `docs/architecture.md`'s Detectors section for the full picture, including why the content-category and special-category detectors (`engine/detectors/mentions.py`) are architecturally different from every detector above this line - keyword/phrase evidence only, never a validated value, capped at Low/Medium confidence regardless of tier. No Pakistani statute grades any of these by relative sensitivity either; same "engineering judgment, honestly labeled" caveat as everything above applies to all of them.

## International standards (reviewed 2026-08-20)

Pakistan has no data-classification framework of its own — the section above only grounds *why a data
type matters at all*, not the tier gradient. Five well-known international standards are now used as a
secondary reference wherever they say something concrete about a specific data type: **GDPR Articles 9/10**
(the EU's exhaustive "special category" personal-data list — the strongest, most direct citation available
here whenever a detector matches it exactly), **HIPAA's Safe Harbor 18 identifiers** (cross-checking which
kinds of fields are re-identification risks), **PCI DSS v4.0.1** (directly on point for `CREDIT_CARD`),
**NIST SP 800-122** (a general PII-sensitivity framework used to justify *combination* reasoning like
`NAME_ADDRESS_COMBO`), and **ISO/IEC 27001 Annex A 5.12** (validates the four-tier structure itself, and is
the only one of these five whose scope reaches non-personal-data assets like `API_KEY`/`TRADE_SECRET`).

See **`policies/STANDARDS.md`** for the full per-detector table (every one of the ~33 types, its tier, its
Pakistani basis where one exists, and which international standard applies) and the one real tier change
this review produced: `MRN`/`PATIENT_RECORD`/`PRESCRIPTION_LAB_RESULT` moved from `confidential` to
`restricted` in `default.yaml` (and the packs that inherited that value), since GDPR Article 9 treats health
data as special-category unconditionally, not only inside a healthcare-specific context. As with the
Pakistani statutes above, this is a reference/cross-check, not a compliance certification — Argus is not
ISO 27001 certified, HIPAA-compliant, or a GDPR processor by virtue of this table.

One deliberate omission: a "Voter ID" detector was **not** added despite being requested. Pakistan has no separate voter ID number - the Election Commission of Pakistan (ECP) registers voters directly against their NADRA-issued CNIC, with no distinct voter ID card or number issued. The `CNIC` detector above already covers this data type; inventing a fake "voter ID format" would have contradicted this project's research-before-code discipline.
