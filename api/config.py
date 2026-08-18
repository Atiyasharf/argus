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

# Whether the argus_session login cookie (see api/sessions.py) is sent with
# the Secure attribute. Defaults to False (unset), NOT because Secure is
# undesirable, but because nothing in this stack terminates TLS - nginx.conf
# listens on plain :80, and the dev proxy talks to plain http://localhost:8000.
# A browser silently refuses to persist a Secure cookie over plain HTTP, which
# would make login appear to succeed (200 response) while the cookie never
# actually gets set - a confusing, hard-to-diagnose regression in exactly this
# repo's own dev/deploy topology. An operator fronting this deployment with
# real TLS should set SESSION_COOKIE_SECURE=1.
SESSION_COOKIE_SECURE = os.environ.get("SESSION_COOKIE_SECURE", "").lower() in ("1", "true", "yes")
