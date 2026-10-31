"""Unit tests for app.agent.configData (account-array persistence + JWT)."""

from __future__ import annotations

import json
import re
import time

import pytest
import requests

from app.agent import configData
from tests.helpers import FakeResponse, make_jwt


def account(access="", refresh="", x5sec=""):
    """Build a canonical account object."""
    return {"access_token": access, "refresh_token": refresh, "x5sec": x5sec}


def read_array(cookie_file):
    """Read cookies.json and return the account array."""
    raw = json.loads(cookie_file.read_text(encoding="utf-8"))
    assert isinstance(raw, list), "cookies.json must be an array of account objects"
    return raw


# ---------------------------------------------------------------------------
# Headers
# ---------------------------------------------------------------------------

def test_build_headers_includes_request_id_and_timezone():
    headers = configData.build_headers("tok")
    assert headers["Authorization"] == "Bearer tok"
    assert headers["Version"] == configData.API_VERSION
    assert headers["bx-v"] == configData.BX_VERSION
    assert re.match(r"^[0-9a-f-]{36}$", headers["X-Request-Id"])
    assert headers["Timezone"].startswith(("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"))


def test_build_headers_omits_authorization_without_token():
    assert "Authorization" not in configData.build_headers()


def test_build_headers_generates_unique_request_ids():
    assert configData.build_headers()["X-Request-Id"] != configData.build_headers()["X-Request-Id"]


# ---------------------------------------------------------------------------
# Array schema: load / save
# ---------------------------------------------------------------------------

def test_save_and_load_array_roundtrip(cookie_file):
    accounts = [
        account("a1", "r1", "x1"),
        account("a2", "r2", ""),
    ]
    assert configData.save_accounts(accounts) is True
    assert configData.load_accounts() == accounts
    assert read_array(cookie_file) == accounts


def test_saved_file_is_a_json_array(cookie_file):
    configData.save_accounts([account("a", "r")])
    raw = read_array(cookie_file)
    assert raw[0]["access_token"] == "a"


def test_every_saved_account_has_all_three_keys(cookie_file):
    configData.save_accounts([{"access_token": "only-access"}])
    assert set(read_array(cookie_file)[0]) == {"access_token", "refresh_token", "x5sec"}


def test_save_cookies_is_alias_for_array_writer(cookie_file):
    configData.save_cookies([account("a", "r", "x")])
    assert read_array(cookie_file)[0]["x5sec"] == "x"


def test_load_cookies_returns_array(cookie_file):
    configData.save_accounts([account("a", "r")])
    loaded = configData.load_cookies()
    assert isinstance(loaded, list)
    assert loaded[0]["access_token"] == "a"


def test_save_accounts_returns_false_on_io_error(monkeypatch):
    def boom(*args, **kwargs):
        raise IOError("disk full")

    monkeypatch.setattr(configData.json, "dump", boom)
    assert configData.save_accounts([account("a")]) is False


def test_load_accounts_tolerates_corrupt_file(cookie_file):
    cookie_file.write_text("{not json", encoding="utf-8")
    assert configData.load_accounts() == []


# ---------------------------------------------------------------------------
# Legacy migration
# ---------------------------------------------------------------------------

def test_normalize_migrates_tokens_list(fake_cookies):
    fake_cookies({"tokens": ["a", "b"], "refresh_tokens": ["ra", "rb"], "x5sec": "shared"})
    assert configData.load_accounts() == [
        account("a", "ra", "shared"),
        account("b", "rb", ""),
    ]


def test_normalize_migrates_scalar_legacy(fake_cookies):
    fake_cookies({"token": "acc", "refresh_token": "ref", "x5sec": "x"})
    assert configData.load_accounts() == [account("acc", "ref", "x")]


def test_normalize_pads_missing_refresh_tokens(fake_cookies):
    fake_cookies({"tokens": ["a", "b"], "refresh_tokens": ["ra"]})
    accounts = configData.load_accounts()
    assert [a["refresh_token"] for a in accounts] == ["ra", ""]


def test_normalize_empty_document(fake_cookies):
    fake_cookies({})
    assert configData.load_accounts() == []
    fake_cookies([])
    assert configData.load_accounts() == []


def test_legacy_is_rewritten_as_array_on_save(fake_cookies, cookie_file):
    fake_cookies({"tokens": ["a"], "refresh_tokens": ["ra"], "x5sec": "x"})
    assert configData.add_token("b", "rb") is True
    raw = read_array(cookie_file)
    assert len(raw) == 2
    assert all(set(e) == {"access_token", "refresh_token", "x5sec"} for e in raw)


def test_normalize_drops_unknown_keys(fake_cookies):
    fake_cookies([{"access_token": "a", "refresh_token": "r", "x5sec": "", "qwen-theme": "dark"}])
    assert configData.load_accounts() == [account("a", "r")]


# ---------------------------------------------------------------------------
# Active account accessors
# ---------------------------------------------------------------------------

def test_active_token_is_first_account(fake_cookies):
    fake_cookies([account("first", "r1"), account("second", "r2")])
    assert configData.get_active_token() == "first"
    assert configData.get_active_refresh_token() == "r1"


def test_active_accessors_empty(fake_cookies):
    fake_cookies([])
    assert configData.get_active_token() is None
    assert configData.get_active_refresh_token() is None
    assert configData.get_active_account() is None


def test_token_count_counts_accounts(fake_cookies):
    fake_cookies([account("a"), account("b")])
    assert configData.get_token_count() == 2
    fake_cookies([])
    assert configData.get_token_count() == 0


def test_add_token_appends_account(fake_cookies, cookie_file):
    fake_cookies([account("a", "ra", "x")])
    assert configData.add_token("b", "rb") is True
    raw = read_array(cookie_file)
    assert [e["access_token"] for e in raw] == ["a", "b"]
    assert [e["refresh_token"] for e in raw] == ["ra", "rb"]
    assert raw[1]["x5sec"] == "", "a new account has no captcha cookie"


def test_add_token_without_refresh(fake_cookies, cookie_file):
    fake_cookies([])
    assert configData.add_token("only") is True
    assert read_array(cookie_file)[0]["refresh_token"] == ""


def test_add_token_rejects_blank(fake_cookies):
    fake_cookies([])
    assert configData.add_token("") is False
    assert configData.add_token(None) is False
    assert configData.get_token_count() == 0


def test_update_active_token_replaces_first_only(fake_cookies, cookie_file):
    fake_cookies([account("old", "r-old", "keep"), account("second", "r2")])
    assert configData.update_active_token("new", "r-new") is True
    raw = read_array(cookie_file)
    assert raw[0]["access_token"] == "new"
    assert raw[0]["refresh_token"] == "r-new"
    # The captcha cookie belongs to the account, not the token.
    assert raw[0]["x5sec"] == "keep"
    assert raw[1]["access_token"] == "second"


def test_update_active_token_creates_account_when_missing(fake_cookies, cookie_file):
    fake_cookies([])
    assert configData.update_active_token("new") is True
    assert read_array(cookie_file) == [account("new")]


def test_remove_first_token_promotes_next_account(fake_cookies, cookie_file):
    fake_cookies([account("a", "ra", "xa"), account("b", "rb", "xb")])
    assert configData.remove_first_token() is True
    raw = read_array(cookie_file)
    assert len(raw) == 1
    assert raw[0]["access_token"] == "b"
    assert raw[0]["x5sec"] == "xb"


def test_remove_first_token_empties_single_account(fake_cookies):
    fake_cookies([account("a", "r")])
    assert configData.remove_first_token() is True
    assert configData.load_accounts() == []


def test_remove_first_token_without_accounts(fake_cookies):
    fake_cookies([])
    assert configData.remove_first_token() is False


def test_rotate_first_token_is_alias(fake_cookies, cookie_file):
    fake_cookies([account("a"), account("b")])
    assert configData.rotate_first_token() is True
    assert [e["access_token"] for e in read_array(cookie_file)] == ["b"]


# ---------------------------------------------------------------------------
# x5sec lives on the account
# ---------------------------------------------------------------------------

def test_get_x5sec_reads_active_account(fake_cookies):
    fake_cookies([account("a", "r", "active-x"), account("b", "r", "other-x")])
    assert configData.get_x5sec() == "active-x"


def test_save_x5sec_writes_active_account_only(fake_cookies, cookie_file):
    fake_cookies([account("a", "r"), account("b", "r", "keep-me")])
    assert configData.save_x5sec("solved") is True
    raw = read_array(cookie_file)
    assert raw[0]["x5sec"] == "solved"
    assert raw[1]["x5sec"] == "keep-me"


def test_save_x5sec_ignores_blank(fake_cookies):
    fake_cookies([account("a", "r", "good")])
    assert configData.save_x5sec("") is False
    assert configData.save_x5sec(None) is False
    assert configData.get_x5sec() == "good"


def test_clear_x5sec_clears_active_only(fake_cookies, cookie_file):
    fake_cookies([account("a", "r", "active"), account("b", "r", "other")])
    assert configData.clear_x5sec() is True
    raw = read_array(cookie_file)
    assert raw[0]["x5sec"] == ""
    assert raw[1]["x5sec"] == "other"
    assert configData.clear_x5sec() is False


def test_x5sec_survives_token_rotation(fake_cookies):
    """The captcha cookie belongs to the account, so promoting it keeps it."""
    fake_cookies([account("rate-limited", "r"), account("fresh", "r", "solved-on-b")])
    configData.remove_first_token()
    assert configData.get_x5sec() == "solved-on-b"


# ---------------------------------------------------------------------------
# Session cookie construction
# ---------------------------------------------------------------------------

def test_build_cookies_uses_active_account(fake_cookies):
    fake_cookies([account("access", "refresh", "x")])
    result = configData.build_cookies_with_active_token()
    assert result["token"] == "access"
    assert result["refresh_token"] == "refresh"
    assert result["qwen-theme"] == "dark"
    # Credentials are never bare jar entries; x5sec is applied domain-scoped.
    assert "x5sec" not in result
    assert "access_token" not in result


def test_build_cookies_without_accounts_is_empty(fake_cookies):
    fake_cookies([])
    assert configData.build_cookies_with_active_token() == {}


# ---------------------------------------------------------------------------
# JWT helpers
# ---------------------------------------------------------------------------

def test_decode_jwt_payload_valid_and_invalid():
    token = "header.eyJleHAiOiAxMjN9.signature"
    assert configData.decode_jwt_payload(token) == {"exp": 123}
    assert configData.decode_jwt_payload("not-a-jwt") == {}
    assert configData.decode_jwt_payload(None) == {}
    assert configData.decode_jwt_payload("a.!!!.c") == {}


def test_get_token_expiry_and_is_token_expired():
    future = make_jwt(int(time.time()) + 3600)
    past = make_jwt(int(time.time()) - 3600)
    assert configData.get_token_expiry(future) > time.time()
    assert configData.get_token_expiry("opaque") is None
    assert configData.is_token_expired(future) is False
    assert configData.is_token_expired(past) is True
    assert configData.is_token_expired(None) is True
    assert configData.is_token_expired("opaque-token") is False


def test_is_token_expired_honors_skew():
    almost = make_jwt(int(time.time()) + 30)
    assert configData.is_token_expired(almost, skew=60) is True
    assert configData.is_token_expired(almost, skew=0) is False


# ---------------------------------------------------------------------------
# Refresh
# ---------------------------------------------------------------------------

def test_refresh_access_token_success_persists(monkeypatch, fake_cookies, cookie_file):
    fake_cookies([account("old", "refresh", "keep")])
    new_access = make_jwt(int(time.time()) + 3600)

    def fake_get(url, **kwargs):
        assert url == configData.AUTH_REFRESH_URL
        assert kwargs["cookies"]["refresh_token"] == "refresh"
        assert kwargs["headers"]["Version"] == configData.API_VERSION
        return FakeResponse(
            status_code=200,
            json_data={
                "success": True,
                "data": {
                    "access_token": new_access,
                    "refresh_token": "refresh",
                    "id": "u1",
                    "email": "a@b.c",
                    "name": "n",
                    "role": "user",
                },
            },
        )

    monkeypatch.setattr(configData.requests, "get", fake_get)
    result = configData.refresh_access_token()
    assert result["access_token"] == new_access
    assert result["email"] == "a@b.c"

    entry = read_array(cookie_file)[0]
    assert entry["access_token"] == new_access
    assert entry["refresh_token"] == "refresh"
    assert entry["x5sec"] == "keep", "refresh must not clobber the captcha cookie"


def test_refresh_access_token_without_refresh_token(fake_cookies):
    fake_cookies([account("a", "")])
    assert configData.refresh_access_token() is None


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(status_code=401, json_data={"success": False}),
        FakeResponse(status_code=200, json_data={"success": False}),
        FakeResponse(status_code=200, json_data={"success": True, "data": {}}),
        FakeResponse(status_code=200, text="not json"),
    ],
)
def test_refresh_access_token_failure_modes(monkeypatch, fake_cookies, response):
    fake_cookies([account("old", "refresh")])
    monkeypatch.setattr(configData.requests, "get", lambda *a, **k: response)
    assert configData.refresh_access_token() is None
    assert configData.get_active_token() == "old"


def test_refresh_access_token_network_error(monkeypatch, fake_cookies):
    fake_cookies([account("old", "refresh")])

    def boom(*a, **k):
        raise requests.exceptions.ConnectionError("no network")

    monkeypatch.setattr(configData.requests, "get", boom)
    assert configData.refresh_access_token() is None


# ---------------------------------------------------------------------------
# ensure_valid_access_token
# ---------------------------------------------------------------------------

def test_ensure_valid_access_token_skips_refresh_when_valid(monkeypatch, fake_cookies):
    fake_cookies([account(make_jwt(int(time.time()) + 3600), "r")])
    calls = []
    monkeypatch.setattr(configData, "refresh_access_token", lambda *a, **k: calls.append(1))
    token = configData.ensure_valid_access_token()
    assert token and calls == []


def test_ensure_valid_access_token_refreshes_expired(monkeypatch, fake_cookies):
    fake_cookies([account(make_jwt(int(time.time()) - 3600), "r")])
    new_token = make_jwt(int(time.time()) + 3600)
    monkeypatch.setattr(
        configData, "refresh_access_token", lambda *a, **k: {"access_token": new_token}
    )
    assert configData.ensure_valid_access_token() == new_token


def test_ensure_valid_access_token_returns_existing_without_refresh_token(
    monkeypatch, fake_cookies
):
    expired = make_jwt(int(time.time()) - 3600)
    fake_cookies([account(expired, "")])
    monkeypatch.setattr(
        configData, "refresh_access_token", lambda *a, **k: pytest.fail("must not refresh")
    )
    assert configData.ensure_valid_access_token() == expired
