"""Google OAuth for YouTube Analytics: the consent URL, the signed `state` and the code
exchange. Tokens and the client secret never reach a repr, a log or an error message."""

import base64
import hashlib
import hmac
import json
import os
import secrets
from dataclasses import dataclass, field
from urllib.parse import urlencode

import httpx2

from app.config import load_env
from app.services.cache import JsonValue, as_dict, as_int, as_str

SCOPES: tuple[str, str] = (
    "https://www.googleapis.com/auth/yt-analytics.readonly",
    "https://www.googleapis.com/auth/youtube.readonly",
)
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
STATE_TTL_S = 600
DEFAULT_REDIRECT_URI = "http://localhost:8000/api/connect/youtube/callback"


class GoogleOAuthError(RuntimeError):
    """An OAuth request failed. The message never carries a response body."""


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


def _b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _sign(payload: str, secret: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def sign_state(creator_id: int, secret: str, now: float) -> str:
    body = {"c": creator_id, "n": secrets.token_hex(8), "e": now + STATE_TTL_S}
    payload = _b64(json.dumps(body, separators=(",", ":")).encode())
    return f"{payload}.{_sign(payload, secret)}"


def verify_state(state: str, secret: str, now: float) -> int | None:
    """The creator ID the state was signed for, or None if it is forged, malformed or expired."""
    payload, dot, signature = state.partition(".")
    if not dot or not payload or not hmac.compare_digest(signature, _sign(payload, secret)):
        return None
    try:
        raw = base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4))
        body: JsonValue = json.loads(raw)
    except ValueError:
        return None
    fields = as_dict(body)
    creator_id = fields.get("c")
    expires = fields.get("e")
    if isinstance(creator_id, bool) or not isinstance(creator_id, int):
        return None
    if isinstance(expires, bool) or not isinstance(expires, (int, float)) or now > expires:
        return None
    return creator_id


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
