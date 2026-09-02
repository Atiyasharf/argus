import hmac
from typing import Optional

import jwt
from fastapi import HTTPException, Security
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer
from jwt import PyJWKClient

from api import config, integrations

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)
_bearer_scheme = HTTPBearer(auto_error=False)


def api_key_valid(key: Optional[str]) -> bool:
    return bool(config.API_KEY) and key is not None and hmac.compare_digest(key, config.API_KEY)


async def require_api_key(key: Optional[str] = Security(api_key_header)) -> None:
    """Gates most endpoints behind either the shared API key or a per-
    integration key (api/integrations.py) - the latter lets a third party
    (the user's example: an email server) bring its own individually
    issued/revocable key instead of everyone sharing one secret. Unset
    API_KEY + no matching integration key is still open by default,
    deliberately, so local dev and this project's test suite keep working
    unchanged. A real deployment should set API_KEY and/or issue integration
    keys so the API isn't wide open to anyone who can reach it."""
    if api_key_valid(key):
        return
    if key and await integrations.resolve_key(key):
        return
    if not config.API_KEY:
        return
    raise HTTPException(status_code=401, detail="Missing or invalid API key")


class InvalidToken(Exception):
    """Raised for any problem with a Keycloak bearer token - expired,
    malformed, wrong signature, wrong issuer, or issued for a different
    client. Always surfaces as a 401, never a 500 - a bad token is caller
    input, not a server error."""


_jwks_client: Optional[PyJWKClient] = None


def _get_jwks_client() -> PyJWKClient:
    """Lazy + cached: only ever constructed the first time a request actually
    needs to verify a Keycloak token (today, that's just POST /scan - most
    requests in this app still go through require_api_key and never touch
    this at all). `cache_keys=True` avoids re-fetching Keycloak's JWKS on
    every single request - PyJWKClient handles cache invalidation on an
    unrecognized `kid` internally (e.g. after a Keycloak key rotation)."""
    global _jwks_client
    if _jwks_client is None:
        jwks_url = f"{config.KEYCLOAK_URL}/realms/{config.KEYCLOAK_REALM}/protocol/openid-connect/certs"
        _jwks_client = PyJWKClient(jwks_url, cache_keys=True)
    return _jwks_client


def decode_keycloak_token(token: str) -> dict:
    """Verifies a Keycloak-issued access token's signature (RS256, via the
    realm's published JWKS) plus its issuer, and confirms it was actually
    issued for *this* client. Returns the decoded claims on success.

    Checks `azp` (authorized party) rather than `aud` (audience) - Keycloak
    only populates `aud` beyond the default "account" if a client has a
    custom Audience protocol mapper configured, which this project's realm
    (deploy/keycloak/argus-realm.json) deliberately doesn't set up, to keep
    the realm config minimal. `azp` is present on every token by default and
    equals the requesting client's ID, which is exactly what needs
    confirming here - that this token was actually issued for the Argus
    dashboard, not some other client in the same realm.
    """
    issuer = f"{config.KEYCLOAK_ISSUER_URL}/realms/{config.KEYCLOAK_REALM}"
    try:
        signing_key = _get_jwks_client().get_signing_key_from_jwt(token)
        claims = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            issuer=issuer,
            options={"verify_aud": False},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
    except Exception as exc:
        # JWKS fetch/network errors, malformed token structure PyJWT itself
        # doesn't classify as a PyJWTError, etc. - still just "can't trust
        # this token", never a 500.
        raise InvalidToken(str(exc)) from exc

    if claims.get("azp") != config.KEYCLOAK_CLIENT_ID:
        raise InvalidToken("Token was not issued for this client")
    return claims


def require_role(role: str):
    """Dependency factory - gates an endpoint behind the shared X-API-Key, a
    per-integration key (api/integrations.py), or a Keycloak access token
    carrying the given realm role.

    Deliberately has NO "open if nothing is configured" fallback, unlike
    require_api_key - an endpoint gated with this always requires a real
    credential, since demonstrating that role enforcement actually works is
    the entire point of applying it. Returns the token's claims (so the
    endpoint can read e.g. the caller's email for scan_history.triggered_by),
    `{"integration": name}` when authenticated via an integration key (same
    trust level as the shared API key - bypasses the role check entirely,
    no per-integration permission scoping in this pass), or None when
    authenticated via the shared API key - there's no individual identity to
    report for that path.
    """

    async def _dependency(
        key: Optional[str] = Security(api_key_header),
        bearer: Optional[HTTPAuthorizationCredentials] = Security(_bearer_scheme),
    ) -> Optional[dict]:
        if api_key_valid(key):
            return None

        if key:
            integration_name = await integrations.resolve_key(key)
            if integration_name:
                return {"integration": integration_name}

        if bearer is None:
            raise HTTPException(status_code=401, detail="Not authenticated")

        try:
            claims = decode_keycloak_token(bearer.credentials)
        except InvalidToken:
            raise HTTPException(status_code=401, detail="Invalid or expired token")

        roles = set(claims.get("realm_access", {}).get("roles", []))
        if role not in roles:
            raise HTTPException(status_code=403, detail=f"Requires the '{role}' role")

        return claims

    return _dependency


async def get_optional_principal(
    key: Optional[str] = Security(api_key_header),
    bearer: Optional[HTTPAuthorizationCredentials] = Security(_bearer_scheme),
) -> Optional[dict]:
    """Best-effort identity for endpoints any authenticated caller can use
    (unlike require_role, which gates on a specific role) - the actual access
    gate is still require_api_key, applied alongside this as its own
    dependency; this only ever contributes a 'who' to record, never a 401/403
    of its own. Returns Keycloak claims (has 'email') when a valid bearer
    token is present, `{"integration": name}` for an integration key, or None
    when authenticated via the shared API key or not at all - same three
    shapes require_role's caller already handles for scan_history.triggered_by."""
    if bearer is not None:
        try:
            return decode_keycloak_token(bearer.credentials)
        except InvalidToken:
            pass
    if key:
        integration_name = await integrations.resolve_key(key)
        if integration_name:
            return {"integration": integration_name}
    return None
