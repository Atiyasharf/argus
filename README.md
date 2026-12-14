# Argus

Open-source, self-hostable data classification platform for Pakistani organisations — banking, telecom, healthcare, e-commerce, and government.

📹 [Watch the intro video](https://github.com/Atiyasharf/argus/releases/download/intro-video-v1/Argus-Intro-Video.mp4)

## What it does

Argus scans text, files, databases, and cloud storage for sensitive data and classifies it into a sensitivity tier, so an organisation can see where its sensitive data actually lives and stop it leaving in real time.

- **Detects** Pakistan-specific identifiers — CNIC, IBAN (PK), NTN, mobile numbers, passport numbers, vehicle registration, medical record numbers — plus generic PII (email, credit card, IP address, date of birth, GPS coordinates, API keys/passwords, biometric data mentions), in English and Urdu/Roman Urdu.
- **Classifies** every match, and the input as a whole, into one of four tiers: Public / Internal / Confidential / Restricted, using per-industry policy packs (banking, telecom, healthcare, government) or compliance-oriented packs (EU GDPR, UAE PDPL). Custom detection patterns can be added per deployment.
- **Scans** uploaded files, archives, local folders, SQL/NoSQL databases (Postgres, MySQL, SQL Server, Oracle, MongoDB), S3-compatible object storage, and SharePoint/OneDrive — one-off or on a schedule.
- **Intercepts in real time**: a browser extension blocks sensitive text/files before they're sent to AI chat tools (ChatGPT, Claude, Gemini, and others); an ICAP gateway integrates with network proxies/firewalls; a Milter gateway integrates with mail servers to scan outbound email.
- **Manages access** with Keycloak-backed login and two roles (Admin/Viewer), alongside a shared-API-key mode for service-to-service callers; records who triggered each scan, raises alerts (email) on key events, and exports history/reports as CSV/PDF from the dashboard.

## Install and run

Requires Docker and Docker Compose.

```bash
git clone https://github.com/atiyasharf/argus.git
cd argus
docker compose -f deploy/docker-compose.dev.yml up
```

This brings up:

| Service | Port | Notes |
|---|---|---|
| Dashboard | http://localhost:3000 | React UI |
| API | http://localhost:8000 | FastAPI |
| Keycloak | http://localhost:8080 | Seeded dev realm with two test users: `admin@argus.test` / `viewer@argus.test` |
| Postgres | 5432 | Scan history, jobs, users |
| Redis | 6379 | Celery broker |

Worker, beat, and the SMTP/ICAP/Milter gateways run as additional services in the same compose file. Optional features (SMTP alerts, local-folder scanning, a real IMAP test mailbox, a shared API key) are off by default and documented inline in `deploy/docker-compose.dev.yml` — uncomment the relevant environment variable(s) to enable them.

For local Python development without Docker:

```bash
pip install -e ".[dev]"
pytest
```

## Documentation

- [`docs/architecture.md`](docs/architecture.md) — how detectors, connectors, the policy engine, and the API fit together.
- [`policies/README.md`](policies/README.md) — policy pack format and the bundled industry/compliance packs.
- [`CONTRIBUTING.md`](CONTRIBUTING.md) — how to contribute.
- [`SECURITY.md`](SECURITY.md) — how to report a vulnerability.

## License

Apache License 2.0 — see [`LICENSE`](LICENSE) and [`NOTICE`](NOTICE).

## Contact

atiyasharf@gmail.com
