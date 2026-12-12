"""Google OAuth for YouTube Analytics: the consent URL, the code exchange, token refresh and
revocation (the `state` lives in `oauth_state.py`). Tokens and the client secret never reach a
repr, a log or an error message."""

import os
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx2

from app.config import load_env
from app.services.cache import as_dict, as_int, as_str

SCOPES: tuple[str, str] = (
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
)
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
DEFAULT_REDIRECT_URI = "http://localhost:8000/api/connect/youtube/callback"


class GoogleOAuthError(RuntimeError):
    """An OAuth request failed. The message never carries a response body."""


class InvalidGrantError(GoogleOAuthError):
    """Google rejected the refresh token: the artist revoked access or it expired."""


@dataclass(frozen=True)
class OAuthConfig:
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str


@dataclass(frozen=True)
class TokenSet:
    access_token: str = field(repr=False)
    refresh_token: str | None = field(repr=False)
    expires_at: float
    scope: str


def oauth_config() -> OAuthConfig | None:
    """The client from the environment, or None when it is not configured."""
    load_env()
    client_id = os.environ.get("GOOGLE_OAUTH_CLIENT_ID", "").strip()
    client_secret = os.environ.get("GOOGLE_OAUTH_CLIENT_SECRET", "").strip()
    if not client_id or not client_secret:
        return None
    redirect = os.environ.get("GOOGLE_OAUTH_REDIRECT_URI", "").strip() or DEFAULT_REDIRECT_URI
    return OAuthConfig(client_id, client_secret, redirect)


def authorize_url(cfg: OAuthConfig, state: str) -> str:
    query = urlencode(
        {
            "client_id": cfg.client_id,
            "redirect_uri": cfg.redirect_uri,
            "response_type": "code",
            "scope": " ".join(SCOPES),
            "access_type": "offline",
            "prompt": "consent",
            "state": state,
        }
    )
    return f"{AUTH_URL}?{query}"


def exchange_code(cfg: OAuthConfig, code: str, http: httpx2.Client, now: float) -> TokenSet:
    try:
        response = http.post(
            TOKEN_URL,
            data={
                "code": code,
                "client_id": cfg.client_id,
                "client_secret": cfg.client_secret,
                "redirect_uri": cfg.redirect_uri,
                "grant_type": "authorization_code",
            },
        )
    except httpx2.HTTPError as error:
        raise GoogleOAuthError(f"token request failed: {type(error).__name__}") from None
    if response.status_code >= 300:
        raise GoogleOAuthError(f"token endpoint returned {response.status_code}")
    try:
        body = as_dict(response.json())
    except ValueError:
        raise GoogleOAuthError("token response is missing fields") from None
    access = as_str(body.get("access_token"))
    expires_in = as_int(body.get("expires_in"))
    if access is None or expires_in is None:
        raise GoogleOAuthError("token response is missing fields")
    return TokenSet(
        access_token=access,
        refresh_token=as_str(body.get("refresh_token")),
        expires_at=now + expires_in,
        scope=as_str(body.get("scope")) or "",
    )


def has_scopes(granted: str) -> bool:
    return set(SCOPES) <= set(granted.split())


def refresh_access_token(
    cfg: OAuthConfig, refresh_token: str, http: httpx2.Client, now: float
) -> TokenSet:
    """A new access token for a stored refresh token. `InvalidGrantError` when Google says
    the grant is gone (`invalid_grant`); other failures are a plain `GoogleOAuthError`."""
    try:
        response = http.post(
            TOKEN_URL,
            data={
                "client_id": cfg.client_id,
                "client_secret": cfg.client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
    except httpx2.HTTPError as error:
        raise GoogleOAuthError(f"refresh request failed: {type(error).__name__}") from None
    if response.status_code >= 300:
        try:
            reason = as_str(as_dict(response.json()).get("error"))
        except ValueError:
            reason = None
        if reason == "invalid_grant":
            raise InvalidGrantError("the refresh token was revoked or expired")
        raise GoogleOAuthError(f"token endpoint returned {response.status_code}")
    try:
        body = as_dict(response.json())
    except ValueError:
        raise GoogleOAuthError("token response is missing fields") from None
    access = as_str(body.get("access_token"))
    expires_in = as_int(body.get("expires_in"))
    if access is None or expires_in is None:
        raise GoogleOAuthError("token response is missing fields")
    return TokenSet(
        access_token=access,
        refresh_token=as_str(body.get("refresh_token")) or refresh_token,
        expires_at=now + expires_in,
        scope=as_str(body.get("scope")) or "",
    )


def revoke_token(token: str, http: httpx2.Client) -> bool:
    """Best effort: asks Google to revoke a grant. True if Google accepted it."""
    try:
        return http.post(REVOKE_URL, data={"token": token}).status_code < 300
    except httpx2.HTTPError:
        return False
