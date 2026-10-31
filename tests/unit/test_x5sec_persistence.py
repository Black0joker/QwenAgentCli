"""Tests for x5sec persistence and cookie domain scoping."""

from __future__ import annotations

import json

import pytest
import requests

from app.agent import configData, module


@pytest.fixture
def cookie_store(tmp_path, monkeypatch):
    path = tmp_path / "cookies.json"
    path.write_text(
        json.dumps(
            [
                {
                    "access_token": "access-token",
                    "refresh_token": "refresh-token",
                    "x5sec": "",
                }
            ]
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(configData, "COOKIE_FILE", path)
    return path


# ---------------------------------------------------------------------------
# Persistence helpers
# ---------------------------------------------------------------------------

def test_get_x5sec_absent(cookie_store):
    assert configData.get_x5sec() is None


def test_save_and_get_x5sec(cookie_store):
    assert configData.save_x5sec("value-123") is True
    assert configData.get_x5sec() == "value-123"
    stored = json.loads(cookie_store.read_text(encoding="utf-8"))
    assert isinstance(stored, list)
    entry = stored[0]
    assert entry["x5sec"] == "value-123"
    # Credentials must be preserved, not replaced.
    assert entry["access_token"] == "access-token"
    assert entry["refresh_token"] == "refresh-token"


def test_save_x5sec_strips_whitespace(cookie_store):
    configData.save_x5sec("  padded  ")
    assert configData.get_x5sec() == "padded"


def test_save_x5sec_ignores_blank(cookie_store):
    configData.save_x5sec("good-value")
    # A failed solve must never destroy a working cookie.
    assert configData.save_x5sec("") is False
    assert configData.save_x5sec(None) is False
    assert configData.save_x5sec("   ") is False
    assert configData.get_x5sec() == "good-value"


def test_save_x5sec_overwrites_expired_value(cookie_store):
    configData.save_x5sec("old")
    configData.save_x5sec("new")
    assert configData.get_x5sec() == "new"


def test_clear_x5sec(cookie_store):
    configData.save_x5sec("value")
    assert configData.clear_x5sec() is True
    assert configData.get_x5sec() is None
    assert configData.clear_x5sec() is False  # already gone


def test_get_x5sec_tolerates_corrupt_file(cookie_store):
    cookie_store.write_text("{not json", encoding="utf-8")
    assert configData.get_x5sec() is None


# ---------------------------------------------------------------------------
# Domain scoping
# ---------------------------------------------------------------------------

def test_build_cookies_excludes_x5sec(cookie_store):
    configData.save_x5sec("value")
    built = configData.build_cookies_with_active_token()
    # x5sec is applied domain-scoped, never through the bare dict.
    assert "x5sec" not in built


def test_apply_qwen_cookies_scopes_every_credential(cookie_store):
    configData.save_x5sec("x5sec-value")
    session = requests.Session()
    configData.apply_qwen_cookies(session)

    domains = {cookie.domain for cookie in session.cookies}
    assert domains == {configData.X5SEC_DOMAIN}

    names = {cookie.name for cookie in session.cookies}
    assert {"token", "refresh_token", "x5sec"} <= names


def test_apply_qwen_cookies_omits_x5sec_when_absent(cookie_store):
    session = requests.Session()
    configData.apply_qwen_cookies(session)
    names = {cookie.name for cookie in session.cookies}
    assert "x5sec" not in names


# ---------------------------------------------------------------------------
# End-to-end through QwenClient
# ---------------------------------------------------------------------------

def _cookie_header(session, url):
    prepared = session.prepare_request(requests.Request("GET", url))
    return prepared.headers.get("Cookie") or ""


def test_client_sends_stored_x5sec_to_qwen(cookie_store):
    configData.save_x5sec("persisted-value")
    client = module.QwenClient()
    header = _cookie_header(client.session, "https://chat.qwen.ai/api/v2/chat/completions")
    assert "x5sec=persisted-value" in header


def test_client_does_not_leak_credentials_to_third_parties(cookie_store):
    """Regression: a global Host header used to defeat cookie scoping."""
    configData.save_x5sec("persisted-value")
    client = module.QwenClient()

    for url in ("https://example.com/", "https://api.github.com/", "https://evil.test/"):
        header = _cookie_header(client.session, url)
        assert "x5sec" not in header, f"x5sec leaked to {url}"
        assert "access-token" not in header, f"JWT leaked to {url}"
        assert "refresh-token" not in header, f"refresh token leaked to {url}"


def test_static_headers_do_not_pin_host():
    """A fixed Host header makes http.cookiejar ignore domain rules."""
    assert "Host" not in configData._STATIC_HEADERS


def test_apply_token_keeps_scoping(cookie_store):
    client = module.QwenClient()
    client._apply_token("rotated-access-token")

    qwen = _cookie_header(client.session, "https://chat.qwen.ai/api/v2/chats/new")
    assert "rotated-access-token" in qwen

    other = _cookie_header(client.session, "https://example.com/")
    assert "rotated-access-token" not in other


def test_apply_token_without_refresh_clears_it(cookie_store):
    cookie_store.write_text(
        json.dumps({"tokens": ["only-access"]}), encoding="utf-8"
    )
    client = module.QwenClient()
    client._apply_token("only-access")
    header = _cookie_header(client.session, "https://chat.qwen.ai/")
    assert "refresh_token" not in header
