"""Microsoft Entra ID JWT validation using Microsoft's OpenID Connect JWKS."""

from functools import lru_cache
import logging
from typing import Any

import jwt
from jwt import PyJWKClient
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import Settings, get_settings
from app.models import UserProfile

logger = logging.getLogger(__name__)
bearer_scheme = HTTPBearer(auto_error=False)


@lru_cache(maxsize=4)
def _get_jwk_client(jwks_uri: str) -> PyJWKClient:
    return PyJWKClient(jwks_uri, cache_keys=True, lifespan=3600)


def _allowed_issuers(tenant_id: str, token_tid: str | None) -> set[str]:
    """Return valid Microsoft Entra ID v2.0 and v1.0 issuer URLs."""
    effective_tid = token_tid if tenant_id in ("common", "organizations", "consumers") else tenant_id
    if not effective_tid:
        return set()
    return {
        f"https://login.microsoftonline.com/{effective_tid}/v2.0",
        f"https://sts.windows.net/{effective_tid}/",
    }


def validate_entra_token(token: str, settings: Settings) -> dict[str, Any]:
    """Validate a Microsoft Entra ID JWT signature, issuer, audience, and expiry."""
    if not settings.entra_client_id:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="ENTRA_CLIENT_ID is not configured on the backend.",
        )

    jwks_uri = f"https://login.microsoftonline.com/{settings.entra_tenant_id}/discovery/v2.0/keys"
    try:
        jwk_client = _get_jwk_client(jwks_uri)
        signing_key = jwk_client.get_signing_key_from_jwt(token)

        # Entra ID may set aud to either <client_id> (v2) or api://<client_id> (v1/custom API)
        valid_audiences = [
            settings.entra_client_id,
            f"api://{settings.entra_client_id}",
        ]

        claims: dict[str, Any] = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=valid_audiences,
            options={"require": ["exp", "iss", "sub"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Microsoft Entra ID token has expired.",
        ) from exc
    except jwt.PyJWTError as exc:
        logger.warning("Entra JWT validation failed: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid Microsoft Entra ID token.",
        ) from exc

    token_iss = str(claims.get("iss", ""))
    token_tid = claims.get("tid")
    expected_issuers = _allowed_issuers(settings.entra_tenant_id, token_tid)

    if token_iss not in expected_issuers:
        logger.warning("Unexpected Entra issuer: %s (expected one of %s)", token_iss, expected_issuers)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token issuer does not match the configured Microsoft Entra ID tenant.",
        )

    return claims


async def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    settings: Settings = Depends(get_settings),
) -> UserProfile:
    """FastAPI dependency returning the authenticated Microsoft Entra ID user."""
    if settings.allow_dev_auth_bypass and request.headers.get("X-Dev-User-Id"):
        dev_uid = request.headers["X-Dev-User-Id"]
        return UserProfile(
            user_id=dev_uid,
            name=request.headers.get("X-Dev-User-Name", "Local Developer"),
            email=request.headers.get("X-Dev-User-Email", f"{dev_uid}@local.dev"),
            tenant_id="local-dev",
        )

    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Authorization Bearer token from Microsoft Entra ID.",
        )

    claims = validate_entra_token(credentials.credentials, settings)
    user_id = str(claims.get("oid") or claims.get("sub"))
    name = str(claims.get("name") or claims.get("preferred_username") or "Entra User")
    email = str(
        claims.get("preferred_username")
        or claims.get("upn")
        or claims.get("email")
        or ""
    )
    tenant_id = str(claims.get("tid") or settings.entra_tenant_id)

    return UserProfile(user_id=user_id, name=name, email=email, tenant_id=tenant_id)
