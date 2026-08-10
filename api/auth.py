import hmac
from typing import Optional

from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader

from api import config

_api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def require_api_key(key: Optional[str] = Security(_api_key_header)) -> None:
    """Gates every endpoint except /health behind a shared API key. Reads
    `config.API_KEY` on every call (not imported by value at module load)
    specifically so tests can `monkeypatch.setattr(config, "API_KEY", ...)`
    and have it take effect immediately.

    If API_KEY is unset, auth is disabled entirely - see the config.py
    comment for why. hmac.compare_digest avoids a timing side channel on the
    comparison; a plain `==` would leak how many leading characters of a
    guessed key matched via response-time differences.
    """
    if not config.API_KEY:
        return
    if key is None or not hmac.compare_digest(key, config.API_KEY):
        raise HTTPException(status_code=401, detail="Missing or invalid API key")
