import os

# S3 connection settings are server-side config, not caller-supplied - credentials
# come from boto3's own chain (env vars, ~/.aws/credentials, or an instance role).
S3_ENDPOINT_URL = os.environ.get("S3_ENDPOINT_URL")
S3_REGION_NAME = os.environ.get("S3_REGION_NAME")

REDIS_URL = os.environ.get("REDIS_URL", "redis://localhost:6379/0")

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://argus:argus@localhost:5432/argus")
