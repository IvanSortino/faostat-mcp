"""Unit tests for Lane A client parity features (T8 RefreshToken, T9 datasource)."""

import base64
import json
import time

import httpx
import pytest
import respx

import faostat_mcp.client as client_module
from faostat_mcp.client import (
    TokenManager,
    _DEFAULT_PARAMS,
    _build_params,
    faostat_get,
    faostat_post,
)

_BASE_URL = "https://faostatservices.fao.org/api/v1"
_AUTH_URL = f"{_BASE_URL}/auth/login"


def _make_jwt(exp: int) -> str:
    header = base64.urlsafe_b64encode(b'{"alg":"RS256"}').rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).rstrip(b"=").decode()
    return f"{header}.{payload}.sig"


_VALID_TOKEN = _make_jwt(int(time.time()) + 3600)


@pytest.fixture(autouse=True)
def reset_client_state(monkeypatch):
    """Isolate module-level token manager, throttle, and datasource env."""
    monkeypatch.delenv("FAOSTAT_DATASOURCE", raising=False)
    monkeypatch.setattr(client_module, "DEFAULT_DATASOURCE", "")
    monkeypatch.setattr(client_module, "_last_request_time", 0.0)
    original_tm = client_module._token_manager
    client_module._token_manager = TokenManager(base_url=_BASE_URL, token=_VALID_TOKEN)
    yield
    client_module._token_manager = original_tm


# ---------------------------------------------------------------------------
# T8: TokenManager RefreshToken capture
# ---------------------------------------------------------------------------


@respx.mock
async def test_login_captures_refresh_token():
    fresh = _make_jwt(int(time.time()) + 3600)
    respx.post(_AUTH_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "AuthenticationResult": {
                    "AccessToken": fresh,
                    "ExpiresIn": 3600,
                    "IdToken": "id-tok",
                    "RefreshToken": "refresh-tok-123",
                    "TokenType": "Bearer",
                }
            },
        )
    )
    tm = TokenManager(base_url=_BASE_URL, username="u@fao.org", password="pw")
    assert tm.refresh_token == ""

    token = await tm._login()
    assert token == fresh
    assert tm.refresh_token == "refresh-tok-123"


@respx.mock
async def test_login_without_refresh_token_keeps_existing():
    fresh = _make_jwt(int(time.time()) + 3600)
    respx.post(_AUTH_URL).mock(
        return_value=httpx.Response(
            200,
            json={"AuthenticationResult": {"AccessToken": fresh, "ExpiresIn": 3600}},
        )
    )
    tm = TokenManager(
        base_url=_BASE_URL,
        username="u@fao.org",
        password="pw",
        refresh_token="prior-refresh",
    )
    await tm.force_refresh()
    assert tm._token == fresh
    assert tm.refresh_token == "prior-refresh"


# ---------------------------------------------------------------------------
# T9: Global datasource query parameter
# ---------------------------------------------------------------------------


def test_default_params_excludes_datasource():
    assert "datasource" not in _DEFAULT_PARAMS


def test_build_params_omits_datasource_when_unconfigured():
    assert _build_params() == {"caching": "true"}
    assert _build_params(datasource="   ") == {"caching": "true"}


def test_build_params_uses_env_and_explicit_override(monkeypatch):
    monkeypatch.setenv("FAOSTAT_DATASOURCE", "production")
    assert _build_params() == {"caching": "true", "datasource": "production"}
    assert _build_params(params={"lang": "en"}) == {
        "caching": "true",
        "lang": "en",
        "datasource": "production",
    }
    assert _build_params(params={"datasource": "custom"}) == {
        "caching": "true",
        "datasource": "custom",
    }
    assert _build_params(params={"datasource": "custom"}, datasource="override") == {
        "caching": "true",
        "datasource": "override",
    }


@respx.mock
async def test_faostat_get_omits_datasource_by_default():
    route = respx.get(f"{_BASE_URL}/ping").mock(
        return_value=httpx.Response(200, json={"status": "ok"})
    )
    await faostat_get("/ping")
    assert route.called
    params = route.calls[0].request.url.params
    assert params.get("caching") == "true"
    assert "datasource" not in params


@respx.mock
async def test_faostat_get_forwards_env_and_explicit_datasource(monkeypatch):
    route = respx.get(f"{_BASE_URL}/en/groups/").mock(
        return_value=httpx.Response(200, json={"data": []})
    )
    monkeypatch.setenv("FAOSTAT_DATASOURCE", "production")
    await faostat_get("/en/groups/")
    assert route.calls[0].request.url.params.get("datasource") == "production"

    await faostat_get("/en/groups/", datasource="alt")
    assert route.calls[1].request.url.params.get("datasource") == "alt"


@respx.mock
async def test_faostat_post_forwards_datasource_and_preserves_on_401_retry(monkeypatch):
    fresh = _make_jwt(int(time.time()) + 3600)
    monkeypatch.setenv("FAOSTAT_DATASOURCE", "production")
    client_module._token_manager = TokenManager(
        base_url=_BASE_URL,
        token=_VALID_TOKEN,
        username="u@fao.org",
        password="pw",
    )
    respx.post(_AUTH_URL).mock(
        return_value=httpx.Response(
            200,
            json={
                "AuthenticationResult": {
                    "AccessToken": fresh,
                    "ExpiresIn": 3600,
                    "RefreshToken": "rt-2",
                }
            },
        )
    )
    route = respx.post(f"{_BASE_URL}/en/datasize/")
    route.side_effect = [
        httpx.Response(401, text="Unauthorized"),
        httpx.Response(200, json={"data": [{"NoRecords": 10}]}),
    ]
    res = await faostat_post("/en/datasize/", json={"domain_code": "QCL"})
    assert res == {"data": [{"NoRecords": 10}]}
    assert len(route.calls) == 2
    assert route.calls[0].request.url.params.get("datasource") == "production"
    assert route.calls[1].request.url.params.get("datasource") == "production"
    assert client_module._token_manager.refresh_token == "rt-2"
