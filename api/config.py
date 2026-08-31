import os

# S3 connection settings are server-side config, not caller-supplied - credentials
# come from boto3's own chain (env vars, ~/.aws/credentials, or an instance role).
S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL")
S3_REGION_NAME = os.environ.get("S3_REGION_NAME")

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://argus:argus@localhost:5432/argus")

# How long a scan_history row is kept before being deleted. This is a
# retention policy, not a caching TTL - it bounds how much classification
# history accumulates over time, not how fresh a cached value is.
SCAN_HISTORY_RETENTION_DAYS = int(os.environ.get("SCAN_HISTORY_RETENTION_DAYS", "90"))

# Shared API key gating every endpoint except /health (see api/auth.py). Unset
# by default - auth is opt-in via this env var, deliberately, so local dev and
# the existing test suite (which never set up any auth) keep working with no
# changes. A real deployment should set this so the API isn't wide open to
# anyone who can reach it - the dashboard reads its own copy from the browser
# (see dashboard's NavBar) and sends it as the X-API-Key header.
API_KEY = os.environ.get("API_KEY")

# Fernet key (urlsafe-base64, 32 bytes) used to encrypt a scheduled DB scan's
# connection string at rest in `scheduled_scans.dsn_encrypted` - the one
# deliberate exception to Argus's normal "DSN is never persisted anywhere"
# rule (see api/schedules.py), since a scheduled scan has to be replayed
# without a human resupplying it each time. Unset by default: creating a
# 'db'-type schedule fails clearly (see api/crypto.py) until an operator sets
# this, rather than silently storing a DSN in plaintext. S3/S3-prefix/file
# schedules don't need this at all. Generate one with:
#   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
SCHEDULE_ENCRYPTION_KEY = os.environ.get("SCHEDULE_ENCRYPTION_KEY")

# Keycloak realm this API verifies Bearer tokens against (see api/auth.py's
# require_role) - see claude_code_user_management_prompt.md and
# deploy/keycloak/argus-realm.json. KEYCLOAK_URL is the *internal*
# (container-to-container) address; the browser talks to Keycloak directly at
# a different, public-facing URL (dashboard/src/keycloak.ts), not through
# this API at all - the API only ever fetches the realm's public JWKS from
# here, never proxies a login.
KEYCLOAK_URL = os.environ.get("KEYCLOAK_URL", "http://localhost:8080")
KEYCLOAK_REALM = os.environ.get("KEYCLOAK_REALM", "argus")
KEYCLOAK_CLIENT_ID = os.environ.get("KEYCLOAK_CLIENT_ID", "argus-dashboard")

# The browser-facing URL of Keycloak - what actually ends up in a token's
# `iss` claim, since Keycloak derives the issuer from the Host header of
# whoever *requested* the token (the dashboard, via KEYCLOAK_URL above), not
# from the address this API used to fetch its JWKS. In docker-compose.dev.yml
# these differ (http://keycloak:8080 internally vs http://localhost:8080 for
# the browser) - verifying `iss` against the internal address would reject
# every real token. Defaults to KEYCLOAK_URL, correct only when both happen
# to be the same address (e.g. running the test suite from the host).
KEYCLOAK_ISSUER_URL = os.environ.get("KEYCLOAK_ISSUER_URL", KEYCLOAK_URL)

# The one directory a "scan a local folder" request is allowed to read from,
# server-side - unset by default, which disables local-folder scanning
# entirely (see engine/connectors/folder.py). This is a materially different
# risk than the DB/S3 connectors: those need a real, separately-supplied
# credential (a DSN, AWS creds) to reach anything at all, so an operator
# already controls the blast radius by what credentials they hand out. A bare
# filesystem path has no such gate - without a configured root, any caller
# with API access could otherwise ask the server to read arbitrary paths it
# can see (its own env files, other containers' mounted secrets, ...). Set
# this to a directory explicitly bind-mounted into the api/worker containers
# (see deploy/docker-compose.dev.yml's commented-out example) - every
# request's `path` is resolved and checked to still be under this root
# (folder.py's resolve_scan_path) before anything is read, so a request
# can't escape it via `../..` or a symlink.
LOCAL_SCAN_ROOT = os.environ.get("LOCAL_SCAN_ROOT")
