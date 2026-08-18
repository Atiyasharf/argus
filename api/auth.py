import hmac
from typing import Optional

from fastapi import HTTPException, Request, Security
from fastapi.security import APIKeyHeader

from api import config, sessions

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

SESSION_COOKIE_NAME = "argus_session"


def api_key_valid(key: Optional[str]) -> bool:
    return bool(config.API_KEY) and key is not None and hmac.compare_digest(key, config.API_KEY)


async def require_api_key(key: Optional[str] = Security(api_key_header)) -> None:
    """The plain shared-API-key check, kept standalone for direct testability.
    `require_auth` (below) is what every route actually depends on now - it
    folds this exact check in as one of its own three ways in."""
    if not config.API_KEY:
        return
    if not api_key_valid(key):
        raise HTTPException(status_code=401, detail="Missing or invalid API key")


async def require_auth(request: Request, key: Optional[str] = Security(api_key_header)) -> None:
    """Gates every endpoint except /health and the /auth/* routes themselves
    (login/logout/me have to work before a caller is authenticated; register
    reuses this exact dependency - see below).

    Three ways in, checked in order:
      1. A valid `argus_session` cookie - the real, primary auth mechanism.
      2. The legacy shared X-API-Key (config.API_KEY) - kept for
         service-to-service/script access, identical check to the original
         require_api_key.
      3. No user account has ever been created on this deployment yet
         (sessions.any_user_exists() is False) - let the request through
         anyway. This is what keeps a fresh install, and this project's
         entire pre-existing test suite (none of which authenticates), working
         exactly as before login existed. The moment the first real account is
         created, this third path closes permanently.

    Because /auth/register also depends on this same function, "bootstrap the
    first account" and "invite another account once logged in" both fall out
    of this one set of rules, rather than a second, separately-maintained
    check that could drift from it.
    """
    session_id = request.cookies.get(SESSION_COOKIE_NAME)
    if session_id:
        user = await sessions.get_user_for_session(session_id)
        if user is not None:
            return

    if api_key_valid(key):
        return

    if not await sessions.any_user_exists():
        return

    raise HTTPException(status_code=401, detail="Not authenticated")
