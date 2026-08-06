# Policies

Policy packs map each detector's data type to a sensitivity tier (`public` / `internal` / `confidential` / `restricted`). Loaded and evaluated by `engine/policy/`, selected per request via `?policy=<name>` on any scan endpoint (defaults to `default`).

- `default.yaml` — the baseline pack, used when no `policy` is specified.
- `banking.yaml`, `telecom.yaml`, `government.yaml`, `healthcare.yaml` — industry packs.

**These industry packs are illustrative, not sourced from any actual regulatory text** (SBP, PTA, FBR, or otherwise). Each YAML file's `description` and inline comments explain the reasoning behind its tier choices — review with someone who has real regulatory expertise before relying on them for compliance decisions. `healthcare.yaml` currently mirrors `default.yaml` exactly: Argus has no healthcare-specific detector yet (e.g. a medical record number), so there's nothing healthcare-specific to differentiate on.
