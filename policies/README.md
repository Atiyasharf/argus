# Policies

Policy packs map each detector's data type to a sensitivity tier (`public` / `internal` / `confidential` / `restricted`). Loaded and evaluated by `engine/policy/`, selected per request via `?policy=<name>` on any scan endpoint (defaults to `default`).

- `default.yaml` — the baseline pack, used when no `policy` is specified.
- `banking.yaml`, `telecom.yaml`, `government.yaml`, `healthcare.yaml` — industry packs.

## Regulatory basis (reviewed 2026-08-07)

Pakistan has no law that grades personal/financial/health data into a formal multi-tier classification scheme the way these packs do (`public`/`internal`/`confidential`/`restricted`) — that grading is engineering judgment, not derived from statute, and remains so after this review. What real Pakistani law *does* establish is a set of sector-specific confidentiality duties, each carrying criminal penalties, for the specific data types these detectors find:

- **CNIC** — National Database and Registration Authority Ordinance, 2000: a confidentiality duty on anyone handling NADRA's registration data, with criminal penalties (imprisonment up to 5 years, fine up to Rs 1,000,000) for unauthorized disclosure.
- **NTN** — Income Tax Ordinance, 2001, §216: a strong statutory confidentiality bar on taxpayer records that explicitly overrides several other disclosure laws.
- **Mobile numbers / telecom subscriber data** — PTA's Subscribers Antecedents Verification Regulations, 2015: operators must keep subscriber information (the CNIC-to-SIM link this detector is really about) confidential.
- **All personal/sensitive data, cross-sector** — Prevention of Electronic Crimes Act, 2016, §38: up to 3 years' imprisonment and/or a fine up to Rs 1,000,000 for transferring personal or sensitive data without consent. This is Pakistan's only enacted general-purpose data-protection backstop.
- **IBAN / bank account data** — no dedicated statute found specifically for account-number confidentiality; covered by the general PECA §38 duty and by SBP's AML/CFT and KYC/CDD regulatory framework (which governs *collection*, not classification — SBP's Enterprise Technology Governance & Risk Management Framework, BPRD Circular 5/2017, was checked directly and does not define data classification tiers either).
- **MRN / medical records** — no dedicated federal health-data-privacy statute exists. The Mental Health Ordinance, 2001 covers only mental-health patient confidentiality specifically; general health record confidentiality otherwise rests on professional ethics (PMDC's Code of Ethics) and provincial healthcare commission acts (Punjab 2010, Sindh 2013), not a data-protection statute with defined penalties.
- **Personal Data Protection Bill, 2023** — drafted, cabinet-approved, and pending in the Senate since 2023 (still stalled as of a January 2025 committee session); **not enacted law** as of this review. It would introduce an explicit "sensitive personal data" category if passed, but can't be cited as binding today.

None of the above sources grade *relative* sensitivity between these data types or between industries — each just says "this specific thing must be kept confidential, or else." So the tier values in these packs, and especially the cross-industry differences between them (e.g. NTN being `restricted` in `banking.yaml` but `internal` in `telecom.yaml`), remain engineering judgment about how each data type is *used* in that industry's context, not something derived from regulatory tier language. This review grounds the "why does this data type matter here at all" reasoning in real statutes; it does not — because it cannot — source the specific tier gradient from regulation. Each YAML file's `description` and inline comments now say which claims are statute-backed and which are this project's own reasoning. Review with someone who has real Pakistani regulatory/legal expertise before relying on any of this for actual compliance decisions.

`healthcare.yaml` elevates `MRN` (medical record number) to `restricted`, since it's the direct key into a patient's full history there — every other tier matches `default`.
