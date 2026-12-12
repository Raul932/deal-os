from urllib.parse import parse_qs, urlparse

import httpx2
import pytest

from app.services import google_oauth
from app.services.google_oauth import (
    SCOPES,
    GoogleOAuthError,
    OAuthConfig,
    TokenSet,
    authorize_url,
    exchange_code,
    has_scopes,
    oauth_config,
    sign_state,
    verify_state,
)

CFG = OAuthConfig(client_id="cid", client_secret="csecret", redirect_uri="http://x/cb")


def test_authorize_url_asks_for_exactly_two_scopes() -> None:
    state = sign_state(5, "s", 1000.0)
    query = parse_qs(urlparse(authorize_url(CFG, state)).query)
    assert query["scope"][0].split(" ") == list(SCOPES)
    assert query["access_type"] == ["offline"]
    assert query["prompt"] == ["consent"]
    assert query["response_type"] == ["code"]
    assert "include_granted_scopes" not in query
    assert query["client_id"] == ["cid"]
    assert query["redirect_uri"] == ["http://x/cb"]
    assert verify_state(query["state"][0], "s", 1000.0) == 5


def test_state_round_trip() -> None:
    assert verify_state(sign_state(7, "s", 1000.0), "s", 1100.0) == 7


def test_state_rejects_tampering() -> None:
    payload, sig = sign_state(7, "s", 1000.0).split(".")
    flipped_payload = payload[:-1] + ("A" if payload[-1] != "A" else "B")
    flipped_sig = sig[:-1] + ("0" if sig[-1] != "0" else "1")
    assert verify_state(f"{flipped_payload}.{sig}", "s", 1000.0) is None
    assert verify_state(f"{payload}.{flipped_sig}", "s", 1000.0) is None


def test_state_expires() -> None:
    assert verify_state(sign_state(7, "s", 1000.0), "s", 1000.0 + 601) is None


def test_state_rejects_a_bare_creator_id() -> None:
    assert verify_state("3", "s", 1000.0) is None
    assert verify_state("", "s", 1000.0) is None
    assert verify_state("a.b", "s", 1000.0) is None


def test_state_rejects_another_secret() -> None:
    assert verify_state(sign_state(7, "s", 1000.0), "other", 1000.0) is None


def _client(handler: httpx2.MockTransport) -> httpx2.Client:
    return httpx2.Client(transport=handler)


def test_exchange_code_posts_the_code() -> None:
    seen: list[httpx2.Request] = []

    def handle(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(
            200,
            json={
                "access_token": "ya29.SECRET",
                "refresh_token": "1//SECRET",
                "expires_in": 3599,
                "scope": " ".join(SCOPES),
            },
        )

    tokens = exchange_code(CFG, "the-code", _client(httpx2.MockTransport(handle)), 1000.0)
    request = seen[0]
    assert request.method == "POST"
    assert str(request.url) == google_oauth.TOKEN_URL
    form = parse_qs(request.content.decode())
    assert form["code"] == ["the-code"]
    assert form["client_id"] == ["cid"]
    assert form["redirect_uri"] == ["http://x/cb"]
    assert form["grant_type"] == ["authorization_code"]
    assert tokens.expires_at == 1000.0 + 3599
    assert tokens.access_token == "ya29.SECRET"
    assert tokens.refresh_token == "1//SECRET"
    assert has_scopes(tokens.scope)


def test_exchange_code_error_hides_the_body() -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(400, json={"error": "invalid_grant", "secret": "ya29.SECRET"})

    with pytest.raises(GoogleOAuthError) as info:
        exchange_code(CFG, "c", _client(httpx2.MockTransport(handle)), 0.0)
    assert "SECRET" not in str(info.value)
    assert "400" in str(info.value)


def test_exchange_code_missing_fields() -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        return httpx2.Response(200, json={"scope": "x"})

    with pytest.raises(GoogleOAuthError, match="missing fields"):
        exchange_code(CFG, "c", _client(httpx2.MockTransport(handle)), 0.0)


def test_exchange_code_network_error_names_the_class_only() -> None:
    def handle(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ConnectError("boom ya29.SECRET")

    with pytest.raises(GoogleOAuthError) as info:
        exchange_code(CFG, "c", _client(httpx2.MockTransport(handle)), 0.0)
    assert str(info.value) == "token request failed: ConnectError"


def test_token_set_repr_hides_tokens() -> None:
    tokens = TokenSet("ya29.SECRET", "1//SECRET", 1.0, "s")
    assert "SECRET" not in repr(tokens)
    assert "csecret" not in repr(CFG)


def test_has_scopes() -> None:
    a, b = SCOPES
    assert has_scopes(f"{a} {b}")
    assert not has_scopes(a)
    assert has_scopes(f"{a} openid {b}")


def test_oauth_config_none_without_client(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_oauth, "load_env", lambda: None)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "")
    assert oauth_config() is None


def test_oauth_config_default_redirect(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(google_oauth, "load_env", lambda: None)
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "a")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "b")
    monkeypatch.delenv("GOOGLE_OAUTH_REDIRECT_URI", raising=False)
    cfg = oauth_config()
    assert cfg is not None
    assert cfg.redirect_uri == "http://localhost:8000/api/connect/youtube/callback"
