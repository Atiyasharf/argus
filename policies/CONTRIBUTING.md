# Contributing a country or region policy pack

Argus ships with a handful of policy packs (`default`, four Pakistani industry packs, and two
international samples - `eu-gdpr`, `uae-pdpl`). It does **not** ship a pack for every country, and
never will by itself - that's what this guide is for. If your country or region has its own data-
protection law and you'd like Argus to classify data the way that law would, this is the format to
follow.

## What a pack is - and isn't

A policy pack is **one YAML file** that maps each of Argus's existing detector types (`CNIC`, `EMAIL`,
`CREDIT_CARD`, `BIOMETRIC_DATA`, ...) to a sensitivity tier (`public` / `internal` / `confidential` /
`restricted`). That's the whole format - see `default.yaml` or `eu-gdpr.yaml` for real examples.

A pack **does not** define new detectors. If your country has its own national-ID format (like
Pakistan's `CNIC` or an Aadhaar-shaped number), Argus doesn't yet have a general mechanism for a pack
to ship its own detection pattern alongside its tiers - that's a real gap, not a design choice, and a
larger change to `engine/detectors/` and `engine/policy/` than a pack contribution. For now, a new
country pack re-tiers the detector types Argus **already has** according to your country's law. Most
of those types are generic enough to matter everywhere (`EMAIL`, `CREDIT_CARD`, `BIOMETRIC_DATA`,
`RELIGION`, `PASSPORT`, health-record types, ...); a few are Pakistan-format-specific (`CNIC`,
`IBAN_PK`, `NTN`, `MOBILE_PK`) and simply won't match data from anywhere else - see "Pakistan-specific
detectors" below for what to do with those.

## Steps

1. **Pick a filename**: `{country-or-region}-{law-shorthand}.yaml`, lowercase, hyphenated - e.g.
   `eu-gdpr.yaml`, `uae-pdpl.yaml`, `india-dpdp.yaml`. This becomes the pack's `?policy=` name.
2. **List every detector type.** Copy the `tiers:` block from `default.yaml` as a starting point - it
   already has all ~33 current detector names as keys. Run
   `python -c "from api.custom_policies import known_detector_types; print(known_detector_types())"`
   to get the current authoritative list if detectors have been added since.
3. **Change only what your law actually says something about.** Don't invent a tier gradient your
   source doesn't support. If your country's law doesn't address a data type at all, leave it at
   `default.yaml`'s value and say so in a comment (`# no [law]-specific provision found`) - that's a
   real, honest answer, not a gap to hide. Every value in this project so far is either a citation to
   a specific statute/article or an explicit "engineering judgment, no direct source" - keep that
   standard.
4. **Cite your source inline**, the same way `eu-gdpr.yaml`/`uae-pdpl.yaml` do - the specific article,
   section, or clause, not just "GDPR" or "our law." A future reader (including you, in a year) needs
   to be able to check the claim.
5. **Pakistan-specific detectors** (`CNIC`, `IBAN_PK`, `NTN`, `MOBILE_PK`): these validate Pakistani
   document formats and won't match your country's data anyway. Keep them at `default.yaml`'s value
   with a one-line comment noting they're kept for fail-safe completeness, not because your law says
   anything about them. Don't invent a claim about a data format your law doesn't govern.
6. **A pack doesn't have to cover every detector.** `load_policy_pack` treats any detector type your
   file doesn't mention as `restricted` (fail-closed) - safe, but probably not what you want for types
   your law is silent on. Covering all of them (even by copying `default.yaml`'s value) makes the
   fail-closed behavior a deliberate choice you can see, rather than an accident.
7. **Add the disclaimer.** Every pack in this project says, in its own words, that it's a reference/
   cross-check, not a compliance certification - using Argus with your pack doesn't make anyone
   compliant with your law. Keep saying that.
8. **Test it loads**: `python -c "from engine.policy import load_policy_pack; load_policy_pack('your-pack-name')"`
   should succeed with no error.
9. **Open a pull request** with just the new YAML file (and, if you'd like, a short addition to this
   file's own history below). You don't need to touch any Python code, and you don't need to add your
   pack to the dashboard's built-in pack list for it to work - it's usable immediately via
   `?policy=your-pack-name` on any scan endpoint the moment the file exists. Adding it to
   `dashboard/src/types.ts`'s `POLICIES` array is optional and only affects whether it shows up as a
   quick-start button on the dashboard's Home page - every pack is selectable either way.

## What review looks for

- Every tier change has either a specific legal citation or an explicit "no source found, kept at
  default" note - not a bare assertion.
- No new detector types, no code changes outside `policies/*.yaml` (see "What a pack is" above for why).
- The disclaimer is present and not watered down.

## Existing samples

- `eu-gdpr.yaml` - EU General Data Protection Regulation.
- `uae-pdpl.yaml` - UAE Federal Decree-Law No. 45 of 2021 (PDPL).

Both were reviewed against live, authoritative sources at the time they were written (not
reconstructed from memory) - do the same for yours. Laws change; if you're revisiting an existing pack
and find its citations are stale, that's a welcome contribution too.
