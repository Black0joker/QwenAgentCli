"""Unit tests for app.agent.configData (cookie/token persistence + JWT)."""

from __future__ import annotations

import json
import re
import time

import pytest
import requests

from app.agent import configData
from tests.helpers import FakeResponse, make_jwt


def test_build_headers_includes_request_id_and_timezone():
    headers = configData.build_headers("abc")
    assert headers["Authorization"] == "Bearer abc"
    assert headers["X-Request-Id"]
    # Example: 'Thu Aug 13 2026 14:30:00 GMT+0300'
    assert re.search(r"GMT[+-]\d{4}$", headers["Timezone"])
    assert headers["Version"] == configData.API_VERSION
    assert headers["bx-v"] == configData.BX_VERSION


def test_build_headers_omits_authorization_without_token():
    headers = configData.build_headers(None)
    assert "Authorization" not in headers


def test_build_headers_generates_unique_request_ids():
    first = configData.build_headers()
    second = configData.build_headers()
    assert first["X-Request-Id"] != second["X-Request-Id"]


def test_load_and_save_cookies_roundtrip(cookie_file):
    data = {"tokens": ["a", "b"], "custom": 1}
    assert configData.save_cookies(data) is True
    assert configData.load_cookies() == data
    assert json.loads(cookie_file.read_text(encoding="utf-8")) == data


def test_save_cookies_returns_false_on_io_error(monkeypatch):
    def boom(*args, **kwargs):
        raise IOError("disk full")

    monkeypatch.setattr(configData.json, "dump", boom)
    assert configData.save_cookies({"a": 1}) is False


def test_get_active_token_prefers_tokens_list(fake_cookies):
    fake_cookies({"tokens": ["first", "second"], "token": "legacy"})
    assert configData.get_active_token() == "first"


def test_get_active_token_falls_back_to_legacy(fake_cookies):
    fake_cookies({"token": "legacy"})
    assert configData.get_active_token() == "legacy"


def test_get_active_token_returns_none_when_empty(fake_cookies):
    fake_cookies({})
    assert configData.get_active_token() is None


def test_get_active_refresh_token_list_and_legacy(fake_cookies):
    fake_cookies({"tokens": ["t"], "refresh_tokens": ["r0", "r1"]})
    assert configData.get_active_refresh_token() == "r0"

    fake_cookies({"refresh_token": "legacy-refresh"})
    assert configData.get_active_refresh_token() == "legacy-refresh"


def test_build_cookies_with_active_token_strips_lists(fake_cookies):
    fake_cookies(
        {
            "tokens": ["access"],
            "refresh_tokens": ["refresh"],
            "token": "stale",
            "refresh_token": "stale-refresh",
            "qwen-theme": "light",
            "other": "x",
        }
    )
    result = configData.build_cookies_with_active_token()
    assert result["token"] == "access"
    assert result["refresh_token"] == "refresh"
    assert result["qwen-theme"] == "dark"
    assert result["other"] == "x"
    assert "tokens" not in result
    assert "refresh_tokens" not in result


def test_remove_first_token_removes_access_and_refresh(fake_cookies):
    fake_cookies(
        {
            "tokens": ["a", "b"],
            "refresh_tokens": ["ra", "rb"],
            "token": "legacy",
        }
    )
    assert configData.remove_first_token() is True
    data = configData.load_cookies()
    assert data["tokens"] == ["b"]
    assert data["refresh_tokens"] == ["rb"]
    assert "token" not in data


def test_remove_first_token_legacy_only(fake_cookies):
    fake_cookies({"token": "legacy", "refresh_token": "r"})
    assert configData.remove_first_token() is True
    assert configData.load_cookies() == {}


def test_remove_first_token_no_tokens(fake_cookies):
    fake_cookies({})
    assert configData.remove_first_token() is False


def test_rotate_first_token_is_alias(fake_cookies):
    fake_cookies({"tokens": ["a", "b"]})
    assert configData.rotate_first_token() is True
    assert configData.load_cookies()["tokens"] == ["b"]


def test_get_token_count(fake_cookies):
    fake_cookies({"tokens": ["a", "b"]})
    assert configData.get_token_count() == 2
    # The canonical store is the tokens list; legacy-only files report 0 here
    # even though get_active_token() still reads their single token.
    fake_cookies({"token": "legacy"})
    assert configData.get_token_count() == 0
    fake_cookies({})
    assert configData.get_token_count() == 0


def test_add_token_appends_and_aligns_refresh_tokens(fake_cookies):
    fake_cookies({"tokens": ["a"], "refresh_tokens": ["ra"]})
    assert configData.add_token("b", "rb") is True
    data = configData.load_cookies()
    assert data["tokens"] == ["a", "b"]
    assert data["refresh_tokens"] == ["ra", "rb"]


def test_add_token_without_refresh_keeps_existing_list(fake_cookies):
    fake_cookies({"tokens": ["a"], "refresh_tokens": ["ra"]})
    assert configData.add_token("b") is True
    data = configData.load_cookies()
    assert data["tokens"] == ["a", "b"]
    assert data["refresh_tokens"] == ["ra"]


def test_update_active_token_replaces_slot_and_refresh(fake_cookies):
    fake_cookies({"tokens": ["old", "second"], "refresh_tokens": ["r-old", "r2"]})
    assert configData.update_active_token("new", "r-new") is True
    data = configData.load_cookies()
    assert data["tokens"] == ["new", "second"]
    assert data["refresh_tokens"] == ["r-new", "r2"]


def test_update_active_token_creates_list_when_missing(fake_cookies):
    fake_cookies({"token": "legacy"})
    assert configData.update_active_token("new") is True
    data = configData.load_cookies()
    assert data["tokens"] == ["new"]
    assert "token" not in data


def test_decode_jwt_payload_valid_and_invalid():
    token = "header.eyJleHAiOiAxMjN9.signature"
    assert configData.decode_jwt_payload(token) == {"exp": 123}
    assert configData.decode_jwt_payload("not-a-jwt") == {}
    assert configData.decode_jwt_payload(None) == {}
    assert configData.decode_jwt_payload("a.!!!.c") == {}


def test_get_token_expiry_and_is_token_expired():
    future = int(time.time()) + 3600
    past = int(time.time()) - 3600
    assert configData.get_token_expiry("not-a-jwt") is None
    assert configData.get_token_expiry(make_jwt(future)) == future
    assert configData.is_token_expired(None) is True
    assert configData.is_token_expired(make_jwt(past)) is True
    assert configData.is_token_expired(make_jwt(future)) is False
    # Unknown format is assumed usable.
    assert configData.is_token_expired("opaque") is False


def test_is_token_expired_honors_skew():
    exp = int(time.time()) + 30
    assert configData.is_token_expired(make_jwt(exp), skew=60) is True
    assert configData.is_token_expired(make_jwt(exp), skew=0) is False


def test_refresh_access_token_success_persists(monkeypatch, fake_cookies):
    fake_cookies({"tokens": [make_jwt(int(time.time()) - 10)], "refresh_tokens": ["r"]})
    new_token = make_jwt(int(time.time()) + 3600)

    def fake_get(url, cookies=None, headers=None, timeout=None):
        assert url == configData.AUTH_REFRESH_URL
        assert cookies["refresh_token"] == "r"
        assert headers["Version"] == configData.API_VERSION
        return FakeResponse(
            json_data={
                "success": True,
                "data": {
                    "access_token": new_token,
                    "refresh_token": "r",
                    "id": "id",
                    "email": "a@b.c",
                    "name": "N",
                    "role": "user",
                },
            }
        )

    monkeypatch.setattr(configData.requests, "get", fake_get)
    result = configData.refresh_access_token()
    assert result["access_token"] == new_token
    assert result["email"] == "a@b.c"
    assert configData.get_active_token() == new_token


def test_refresh_access_token_without_refresh_token(monkeypatch, fake_cookies):
    fake_cookies({"tokens": ["access"]})
    monkeypatch.setattr(
        configData.requests,
        "get",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not call")),
    )
    assert configData.refresh_access_token() is None


@pytest.mark.parametrize(
    "response",
    [
        "request-error",
        "http-500",
        "bad-json",
        "success-false",
        "no-access-token",
    ],
)
def test_refresh_access_token_failure_modes(monkeypatch, fake_cookies, response):
    fake_cookies({"tokens": ["access"], "refresh_tokens": ["r"]})

    if response == "request-error":
        def fake_get(*a, **k):
            raise requests.exceptions.RequestException("offline")
        monkeypatch.setattr(configData.requests, "get", fake_get)
    elif response == "http-500":
        monkeypatch.setattr(configData.requests, "get", lambda *a, **k: FakeResponse(status_code=500))
    elif response == "bad-json":
        bad = FakeResponse()
        bad.json = lambda: (_ for _ in ()).throw(ValueError("bad"))
        monkeypatch.setattr(configData.requests, "get", lambda *a, **k: bad)
    elif response == "success-false":
        monkeypatch.setattr(
            configData.requests, "get", lambda *a, **k: FakeResponse(json_data={"success": False})
        )
    else:  # no-access-token
        monkeypatch.setattr(
            configData.requests,
            "get",
            lambda *a, **k: FakeResponse(json_data={"success": True, "data": {}}),
        )

    assert configData.refresh_access_token() is None


def test_ensure_valid_access_token_skips_refresh_when_valid(monkeypatch, fake_cookies):
    token = make_jwt(int(time.time()) + 3600)
    fake_cookies({"tokens": [token]})
    monkeypatch.setattr(
        configData,
        "refresh_access_token",
        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not refresh")),
    )
    assert configData.ensure_valid_access_token() == token


def test_ensure_valid_access_token_refreshes_expired(monkeypatch, fake_cookies):
    fake_cookies(
        {
            "tokens": [make_jwt(int(time.time()) - 10)],
            "refresh_tokens": ["r"],
        }
    )
    fresh = make_jwt(int(time.time()) + 3600)
    monkeypatch.setattr(
        configData,
        "refresh_access_token",
        lambda: {"access_token": fresh, "refresh_token": "r"},
    )
    assert configData.ensure_valid_access_token() == fresh


def test_ensure_valid_access_token_returns_existing_without_refresh_token(
    monkeypatch, fake_cookies
):
    expired = make_jwt(int(time.time()) - 10)
    fake_cookies({"tokens": [expired]})
    monkeypatch.setattr(
        configData,
        "refresh_access_token",
        lambda: (_ for _ in ()).throw(AssertionError("should not refresh")),
    )
    assert configData.ensure_valid_access_token() == expired
