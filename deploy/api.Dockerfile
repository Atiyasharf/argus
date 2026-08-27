FROM python:3.12-slim

WORKDIR /app

# tesseract-ocr is the actual OCR engine the .png connector needs at
# runtime (engine/connectors/file.py) - pytesseract, installed below via
# pip, only wraps this CLI binary, it doesn't ship an OCR engine itself.
#
# postgresql-client-16 (from the official PGDG apt repo, not Debian's own
# bookworm package - that resolves to client 15) backs api/backup.py's
# database-dump endpoint, which shells out to pg_dump. Needs to match the
# server's major version (16, see deploy/docker-compose*.yml's postgres
# image) - pg_dump cannot dump from a server newer than itself.
RUN apt-get update && apt-get install -y --no-install-recommends tesseract-ocr wget gnupg \
    && . /etc/os-release \
    && wget -qO- https://www.postgresql.org/media/keys/ACCC4CF8.asc | gpg --dearmor -o /usr/share/keyrings/pgdg.gpg \
    && echo "deb [signed-by=/usr/share/keyrings/pgdg.gpg] http://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-16 \
    && apt-get purge -y wget gnupg && apt-get autoremove -y \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
COPY engine ./engine
COPY api ./api
COPY policies ./policies

RUN pip install --no-cache-dir .

EXPOSE 8000

CMD ["uvicorn", "api.main:app", "--host", "0.0.0.0", "--port", "8000", "--reload"]
