# Policies

Policy packs map each detector's data type to a sensitivity tier (`public` / `internal` / `confidential` / `restricted`). Loaded and evaluated by `engine/policy/`.

- `default.yaml` — the baseline pack used when no industry-specific policy is selected.

Industry-specific packs (banking, telecom, healthcare, government) land here once their rules are known — for now, everything runs through `default`.
