"""Unit tests for app.agent.file_upload helpers."""

from __future__ import annotations

import hashlib
import hmac

import pytest

from app.agent import file_upload
from tests.helpers import FakeResponse


def test_get_cookies_and_headers_use_fresh_active_token(monkeypatch):
    monkeypatch.setattr(file_upload, "build_cookies_with_active_token", lambda: {"token": "t"})
    monkeypatch.setattr(file_upload, "ensure_valid_access_token", lambda: "tok")
    assert file_upload._get_cookies() == {"token": "t"}
    headers = file_upload._get_headers()
    assert headers["Authorization"] == "Bearer tok"
    assert headers["X-Request-Id"]


def test_get_headers_without_token(monkeypatch):
    monkeypatch.setattr(file_upload, "ensure_valid_access_token", lambda: None)
    assert "Authorization" not in file_upload._get_headers()


def test_get_sts_token_posts(monkeypatch):
    seen = {}

    def fake_post(url, **kwargs):
        seen["url"] = url
        seen["json"] = kwargs["json"]
        return FakeResponse(json_data={"data": {"file_path": "x"}})

    monkeypatch.setattr(file_upload.requests, "post", fake_post)
    monkeypatch.setattr(file_upload, "_get_cookies", lambda: {"token": "t"})
    monkeypatch.setattr(file_upload, "_get_headers", lambda: {"H": "v"})
    assert file_upload.get_sts_token("a.txt", 5) == {"file_path": "x"}
    assert seen["url"] == "https://chat.qwen.ai/api/v2/files/getstsToken"
    assert seen["json"] == {"filename": "a.txt", "filesize": "5", "filetype": "file"}


def test_compute_signature_v4_matches_manual_chain():
    secret = "s"
    date_string = "20260101T000000Z"
    region = "us-east-1"
    product = "oss"
    canonical = "PUT\n/b/k\n\n\n\nUNSIGNED-PAYLOAD"

    date = date_string.split("T")[0]
    hashed = hashlib.sha256(canonical.encode()).hexdigest()
    string_to_sign = (
        f"OSS4-HMAC-SHA256\n{date_string}\n{date}/{region}/{product}/aliyun_v4_request\n{hashed}"
    )
    key = hmac.new(("aliyun_v4" + secret).encode(), date.encode(), hashlib.sha256).digest()
    key = hmac.new(key, region.encode(), hashlib.sha256).digest()
    key = hmac.new(key, product.encode(), hashlib.sha256).digest()
    key = hmac.new(key, b"aliyun_v4_request", hashlib.sha256).digest()
    expected = hmac.new(key, string_to_sign.encode(), hashlib.sha256).hexdigest()

    assert file_upload.compute_signature_v4(secret, date_string, region, product, canonical) == expected


def test_build_upload_canonical_request_structure():
    canonical = file_upload.build_upload_canonical_request(
        "put",
        "bucket",
        "a/b.txt",
        {"content-type": "text/plain", "x-oss-date": "20260101T000000Z", "ignored": "x"},
        "UNSIGNED-PAYLOAD",
    )
    assert canonical.startswith("PUT\n/bucket/a/b.txt\n\n")
    assert "content-type:text/plain\n" in canonical
    assert "ignored" not in canonical
    assert canonical.endswith("\n\nUNSIGNED-PAYLOAD")


def test_upload_to_oss_puts_with_authorization(monkeypatch):
    seen = {}

    def fake_put(url, **kwargs):
        seen["url"] = url
        seen["headers"] = kwargs["headers"]
        seen["data"] = kwargs["data"]
        return FakeResponse(status_code=200)

    monkeypatch.setattr(file_upload.requests, "put", fake_put)
    sts = {
        "access_key_id": "ak",
        "access_key_secret": "secret",
        "security_token": "sts",
        "bucketname": "bucket",
        "file_path": "user/f.txt",
        "region": "oss-us-east-1",
        "endpoint": "oss.example.com",
    }
    response = file_upload.upload_to_oss(sts, b"data")
    assert response.status_code == 200
    assert seen["url"] == "https://bucket.oss.example.com/user/f.txt"
    assert seen["headers"]["authorization"].startswith("OSS4-HMAC-SHA256 Credential=ak/")
    assert seen["data"] == b"data"


def test_upload_to_oss_raises_on_http_error(monkeypatch):
    monkeypatch.setattr(
        file_upload.requests,
        "put",
        lambda *a, **k: FakeResponse(status_code=500),
    )
    sts = {
        "access_key_id": "ak",
        "access_key_secret": "secret",
        "security_token": "sts",
        "bucketname": "bucket",
        "file_path": "f",
        "region": "oss-us-east-1",
        "endpoint": "oss.example.com",
    }
    with pytest.raises(Exception):
        file_upload.upload_to_oss(sts, b"data")
