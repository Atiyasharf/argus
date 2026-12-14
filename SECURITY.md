# Security Policy

Argus handles sensitive personal and organisational data, so we take security reports seriously and will respond promptly.

## Reporting a Vulnerability

**Please do not open a public GitHub issue for security vulnerabilities.**

Instead, email **atiyasharf@gmail.com** with:

- A description of the vulnerability and its potential impact.
- Steps to reproduce (a minimal example, request/payload, or PoC script is ideal).
- The affected component (e.g. a specific detector, connector, the API, the dashboard, or one of the gateways) and version/commit.

You should receive an acknowledgement within **5 business days**. We'll keep you updated as the issue is triaged, fixed, and released, and we're happy to credit reporters in the fix's release notes unless you'd prefer to stay anonymous.

## Supported Versions

Argus is pre-1.0 and under active development. Security fixes are made to the latest commit on `main` — there is no separate long-term-support branch yet.

## Scope

In scope:

- The detection engine (`engine/`) and API (`api/`) — e.g. authentication/authorization bypass, injection, SSRF via a connector, a detector that leaks matched sensitive text where it shouldn't, denial of service via crafted input.
- The dashboard (`dashboard/`) — e.g. XSS, CSRF, broken access control between Admin/Viewer roles.
- The browser extension, ICAP gateway, and Milter gateway (`browser-extension/`, `api/icap_gateway.py`, `api/milter_gateway.py`) — e.g. a bypass that lets sensitive data through undetected, or a flaw that exposes scanned content to a third party.
- The Docker Compose deployment (`deploy/`) — e.g. an insecure default that would be dangerous if carried into production.

Out of scope:

- Issues that only reproduce with a deliberately insecure local configuration (e.g. running the dev Compose file, with its default `admin`/`admin` and `argus`/`argus` credentials, directly on the public internet — those are documented dev-only defaults, not production guidance).
- Third-party dependencies — please report those upstream, though we'd appreciate a heads-up so we can track and update.

## Disclosure

We ask for a reasonable amount of time to investigate and release a fix before any public disclosure — typically 90 days, sooner if the fix ships earlier, longer only by mutual agreement for unusually complex issues.
