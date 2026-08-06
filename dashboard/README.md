# Argus Dashboard

React 19 + TypeScript + Tailwind v4 admin UI for Argus. See [`docs/architecture.md`](../docs/architecture.md#dashboard-dashboard) for the full design writeup.

## Local development

Requires the API running somewhere reachable (e.g. `docker compose -f ../deploy/docker-compose.dev.yml up api worker postgres redis`).

```
npm install
npm run dev
```

The dev server proxies `/api/*` to `http://localhost:8000` (see `vite.config.ts`), matching how the built container's nginx proxy behaves — the app code doesn't need to know which mode it's running in.

## Build

```
npm run build   # tsc -b && vite build, output in dist/
npm run lint    # oxlint
```

## Docker

Built as part of the main compose stack (`deploy/docker-compose.dev.yml`, service `dashboard`, port 3000). `Dockerfile` is a multi-stage build: Node builds the static bundle, then nginx (`nginx.conf`) serves it and proxies `/api/` to the `api` service.

## Scope of this pass

- **New scan** (`/`) — text, file upload, database table, or a single S3 object; sync endpoints only, any policy pack. The DB tab's connection string is masked (`type="password"`) and never persisted anywhere — not in scan history, not in the browser.
- **History** (`/scans`, `/scans/:id`) — browse and inspect past scans (matched text is never included — see `types.ts`'s `HistoryMatch`).
- Whole-bucket/prefix S3 scanning and async job submission/polling are **not** in the UI yet — use the API directly.
