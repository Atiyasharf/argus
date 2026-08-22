# Contributing to Argus

Thank you for considering a contribution to Argus. This project is maintained by [company name] and released under the Apache License 2.0.

## Before You Start

1. Check open [Issues](../../issues) to see if your idea or bug is already tracked.
2. For larger changes (new detectors, architectural changes), open an issue to discuss the approach before writing code — this avoids wasted work.
3. Review [`docs/architecture.md`](docs/architecture.md) and the detector specifications before touching the classification engine.

## Contributor License Agreement

Before we can merge your first pull request, you'll need to accept our **Contributor License Agreement (CLA)**. This is standard practice for open-source projects (modelled on the Apache Software Foundation's Individual CLA) — it confirms you have the right to contribute your code and grants the project a licence to use it, while **you keep the copyright to your own contributions**.

When you open your first pull request, our CLA bot will prompt you to accept it electronically — no separate paperwork needed for typical community contributions.

> Note: employees and paid contractors sign a separate, heavier IP-Assignment & Confidentiality Agreement instead of the community CLA, since their contributions are made as part of paid work.

## Development Setup

```bash
git clone https://github.com/argus-data-classification/argus.git
cd argus
# see deploy/docker-compose.dev.yml for a local dev environment
docker compose -f deploy/docker-compose.dev.yml up
```

Full setup instructions will live in `docs/dev-setup.md` once the core engine (Phase 2) lands.

## Coding Guidelines

- Backend: Python (FastAPI), formatted with `black`, linted with `ruff`.
- Frontend: React + Tailwind CSS, formatted with `prettier`.
- All new detectors must include unit tests and a confidence-scoring justification (see Phase 1 Discovery & Design Document, Section 5.7).
- New dependencies must be checked for Apache 2.0 compatibility (no GPL/AGPL) before being added — see `docs/dependency-licensing.md`.

## Pull Request Process

1. Fork the repo and create a branch from `main`.
2. Make your changes with clear, atomic commits.
3. Ensure tests pass (`make test`) and linting is clean (`make lint`).
4. Open a PR describing what changed and why. Link the related issue.
5. A maintainer will review, request changes if needed, and merge once approved.

## Reporting Security Issues

Please do **not** open a public issue for security vulnerabilities. Email the maintainer contact listed in `README.md` with details, and we'll respond and coordinate a fix and disclosure timeline.

## Code of Conduct

Be respectful and constructive. We want Argus to be a welcoming project for Pakistan's developer community, regardless of experience level.
