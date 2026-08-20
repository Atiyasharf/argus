# Standards used

`policies/README.md` documents the Pakistani statutory basis for why each data type matters at all. This
document adds the other half: since Pakistan has no law grading data into a formal
public/internal/confidential/restricted scheme, five well-known **international** standards are used as a
secondary reference wherever they say something concrete about a specific data type. Reviewed and verified
against live, authoritative sources on 2026-08-20 - not reconstructed from memory, given this is
compliance-adjacent content.

**This is a cross-check, not a compliance claim.** Argus is not ISO/IEC 27001 certified, is not a HIPAA
covered entity or business associate, is not a PCI DSS-validated system, and does not make Argus (or
anyone using it) a GDPR-compliant controller/processor. These standards inform *reasoning*, the way the
Pakistani statutes in `policies/README.md` do - they don't certify anything. Get real legal/compliance
review before relying on any of this for an actual compliance program.

## The five standards, and what each one actually contributes

- **GDPR Article 9 / Article 10** (EU General Data Protection Regulation) - the only standard here that
  names an *exhaustive* list of especially sensitive personal data: racial or ethnic origin, political
  opinions, religious or philosophical beliefs, trade union membership, genetic data, biometric data (for
  uniquely identifying a person), health data, and sex life/sexual orientation data (Article 9); criminal
  offense data separately (Article 10). It's **binary** - "special category" or not - not a multi-tier
  scheme. Where a detector matches one of these categories exactly, that's the strongest, most direct
  citation available in this document.
- **HIPAA Safe Harbor**, 45 CFR §164.514(b)(2) (US) - names 18 specific identifiers that make health
  information individually identifiable (names, dates, medical record numbers, device/vehicle identifiers,
  biometric identifiers, IP addresses, and others). These only carry HIPAA's own legal weight inside a
  healthcare/PHI context - used here as a cross-check on which *kinds* of identifiers are considered
  re-identification risks, not as a claim that every one of these is regulated by HIPAA in every context
  Argus scans.
- **PCI DSS v4.0.1** (Payment Card Industry Data Security Standard) - defines Cardholder Data (a card's
  Primary Account Number alone already qualifies) and, more strictly, Sensitive Authentication Data (CVV
  and similar - never storable at all, even encrypted). Directly on point for `CREDIT_CARD`.
- **NIST SP 800-122** ("Guide to Protecting the Confidentiality of PII", US) - not a list of data types but
  a general sensitivity framework: six factors (identifiability, quantity of PII, data field sensitivity,
  context of use, obligation to protect confidentiality, access to/location of the data) that combine into
  a Low/Moderate/High confidentiality impact. Useful here for justifying *combination* reasoning - why
  `NAME_ADDRESS_COMBO` together outranks either field alone - on a documented framework instead of just
  asserting it.
- **ISO/IEC 27001:2022, Annex A Control 5.12** ("Classification of information") - requires an organization
  *have* an information classification scheme, but doesn't mandate specific tier names or count. It
  validates that Argus's own public/internal/confidential/restricted structure is a legitimate,
  standards-compatible choice - and it's the one standard here whose scope actually reaches
  non-personal-data assets like `API_KEY`, `TRADE_SECRET`, and `MNA_DOCUMENT`. GDPR/HIPAA/PCI DSS are
  privacy and payment-sector laws; they simply don't address a leaked credential or a merger document at
  all, so ISO 27001's general information-security scope is the only relevant citation for that group.

## Per-detector mapping

| Detector | Default tier | Pakistani basis | International standard(s) | Notes |
|---|---|---|---|---|
| `CNIC` | restricted | NADRA Ordinance 2000 | - | No international standard names national-ID numbers as special category; Pakistani statute plus severity of harm carries this one. |
| `IBAN_PK` | restricted | PECA 2016 §38 (general) | NIST SP 800-122 (High impact - direct financial-access harm) | No dedicated statute for account-number confidentiality specifically. |
| `NTN` | confidential (restricted in banking/government) | Income Tax Ordinance 2001 §216 | NIST SP 800-122 (High identifiability - direct tax-ID linkage) | GDPR treats tax IDs as ordinary personal data, not special category. |
| `MOBILE_PK` | internal (elevated in telecom/banking) | PTA Subscribers Antecedents Verification Regulations 2015 | HIPAA identifier (#D, context-dependent) | GDPR: ordinary personal data. |
| `MRN` | **restricted** | none dedicated | **GDPR Art. 9** (health data, unconditional); HIPAA identifier #H | Elevated 2026-08-20 from `confidential` - see policies/README.md's regulatory-basis section for why. |
| `PASSPORT` | restricted | Passport Act 1974 | NIST SP 800-122 (High identifiability) | GDPR: ordinary personal data (government-issued ID), not special category. |
| `DOB` | confidential | none | HIPAA identifier #C; NIST SP 800-122 (Moderate-High when combined with other fields) | GDPR: ordinary data alone, not special category - matches this tier, not `restricted`. |
| `NAME_ADDRESS_COMBO` | restricted | none | NIST SP 800-122 (explicit "combination of fields" factor); HIPAA identifiers #A+#B combined | Combination re-identification risk, not either field alone. |
| `BIOMETRIC_DATA` | restricted | PTA MBVS program (telecom SIM issuance) | **GDPR Art. 9** (biometric data for unique identification, named explicitly) | One of the strongest citations in this table. |
| `CREDIT_CARD` | restricted | none | **PCI DSS v4.0.1** (Cardholder Data - PAN alone qualifies) | Directly on point; stronger citation than the previous "same reasoning as IBAN_PK." |
| `EMAIL` | internal | none | GDPR: ordinary personal data, not special category | HIPAA lists email as a PHI identifier (#F) only in a healthcare context. |
| `IP_ADDRESS` | internal | none | GDPR Recital 30 ("online identifier", ordinary data); NIST SP 800-122 (Low-Moderate identifiability alone) | HIPAA identifier #O, context-dependent. |
| `GPS_COORDINATES` | confidential | none | NIST SP 800-122 (context-of-use factor - precise location carries physical-safety risk) | GDPR: ordinary location data (Art. 4(1) example), not special category. |
| `API_KEY` | restricted | none | **ISO/IEC 27001 Annex A 5.12** (general information-classification scope) | Not personal data under any privacy law - direct system-compromise risk instead. |
| `PASSWORD` | restricted | none | **ISO/IEC 27001 Annex A 5.12** | Same reasoning as `API_KEY`. |
| `VEHICLE_REGISTRATION` | internal | none | HIPAA identifier #L, context-dependent | GDPR: ordinary personal data. |
| `TRANSACTION_RECORD` | confidential (restricted in banking) | none | PCI DSS-adjacent (transaction data around, not itself, Cardholder Data) | GDPR: ordinary financial data. |
| `PATIENT_RECORD` | **restricted** | none | **GDPR Art. 9** (health data) | Elevated 2026-08-20, same reasoning as `MRN`. |
| `PRESCRIPTION_LAB_RESULT` | **restricted** | none | **GDPR Art. 9** (health data) | Elevated 2026-08-20, same reasoning as `MRN`. |
| `INSURANCE_DETAILS` | confidential | none | Mixed - GDPR Art. 9 only if health-insurance-specific; general insurance is ordinary data | Borderline; not elevated since this detector isn't specific to health insurance. |
| `CDR` | confidential (restricted in telecom) | PTA Subscribers Antecedents Verification Regulations 2015 | - | No GDPR/HIPAA/PCI equivalent; the EU's separate ePrivacy Directive covers telecom metadata but wasn't in scope for this review. Primarily Pakistan-law-grounded. |
| `CHAT_CONTENT` | restricted | none | GDPR: ordinary personal data (communications content), though it may incidentally reveal Art. 9 categories | Keyword/phrase evidence only (`engine/detectors/mentions.py`), capped confidence regardless of tier. |
| `COURT_RECORD` | confidential (restricted in government) | none | GDPR Art. 10 if criminal; ordinary data if civil | Mixed/context-dependent - not uniformly special-category. |
| `EMPLOYEE_RECORD` | internal | none | GDPR: ordinary employment data (not Art. 9 unless it contains health/union-membership data) | |
| `PERFORMANCE_REVIEW` | internal | none | Same as `EMPLOYEE_RECORD` | |
| `CONTRACT` | internal | none | **ISO/IEC 27001 Annex A 5.12** (general business-confidentiality scope) | Not personal-data-law scope. |
| `TRADE_SECRET` | restricted | none | **ISO/IEC 27001 Annex A 5.12** | Not privacy-law scope; general IP/business-confidentiality concern. |
| `MNA_DOCUMENT` | restricted | none | **ISO/IEC 27001 Annex A 5.12** | Not privacy-law scope; market-sensitive/insider-trading-adjacent risk instead. |
| `RELIGION` | restricted | none | **GDPR Art. 9** (religious/philosophical beliefs, named explicitly) | |
| `POLITICAL_AFFILIATION` | restricted | none | **GDPR Art. 9** (political opinions, named explicitly) | |
| `ETHNICITY` | restricted | none | **GDPR Art. 9** (racial/ethnic origin, named explicitly) | |
| `SEXUAL_ORIENTATION` | restricted | none | **GDPR Art. 9** (sex life/sexual orientation, named explicitly) | |
| `CRIMINAL_RECORD` | restricted | none | **GDPR Art. 10** (criminal-offense data - a separate provision from Art. 9, not itself "special category," but treated with equivalent rigor) | |

## What changed in this review (2026-08-20)

`MRN`, `PATIENT_RECORD`, and `PRESCRIPTION_LAB_RESULT` moved from `confidential` to `restricted` in
`default.yaml`, `banking.yaml`, `telecom.yaml`, and `government.yaml` (`healthcare.yaml` already had them at
`restricted`, for its own industry-specific reasoning). GDPR Article 9 classifies health data as
special-category **unconditionally** - it doesn't become less sensitive outside a hospital's own records
system - and Argus already treated every *other* GDPR Art. 9 category (`BIOMETRIC_DATA`, `RELIGION`,
`POLITICAL_AFFILIATION`, `ETHNICITY`, `SEXUAL_ORIENTATION`) as `restricted` unconditionally, in every pack.
Health data was the one inconsistent case, gated behind an industry-specific pack instead of the tier
itself. Everything else in the table above was reviewed but not changed - the international standards
corroborate the existing tiers rather than contradicting them.
