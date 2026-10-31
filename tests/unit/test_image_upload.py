"""Unit tests for the external image uploader."""

from __future__ import annotations

import pytest
import requests

from app.agent.image_upload import ImageUploader, upload_image
from tests.helpers import FakeResponse


def test_get_content_type():
    uploader = ImageUploader()
    assert uploader._get_content_type("a.png") == "image/png"
    assert uploader._get_content_type("a.unknown") == "application/octet-stream"


def test_upload_image_success(tmp_path):
    path = tmp_path / "a.png"
    path.write_bytes(b"png-bytes")
    uploader = ImageUploader(url="https://upload.example/api", api_key="k")
    seen = {}

    class FakeSession:
        def post(self, url, files=None, headers=None, timeout=None):
            seen.update(url=url, files=files, headers=headers, timeout=timeout)
            return FakeResponse(json_data={"fileName": "a.png", "url": "https://cdn/a.png"})

    uploader.session = FakeSession()
    result = uploader.upload_image(str(path))
    assert result["url"] == "https://cdn/a.png"
    assert seen["url"] == "https://upload.example/api"
    assert seen["headers"]["x-api-key"] == "k"
    assert seen["timeout"] == 30
    assert seen["files"]["file"][0] == "a.png"


def test_upload_image_missing_file(tmp_path):
    uploader = ImageUploader()
    with pytest.raises(FileNotFoundError):
        uploader.upload_image(str(tmp_path / "missing.png"))


def test_upload_image_http_error(tmp_path):
    path = tmp_path / "a.png"
    path.write_bytes(b"x")
    uploader = ImageUploader()
    uploader.session = type(
        "S",
        (),
        {"post": lambda self, *a, **k: FakeResponse(status_code=500, text="boom")},
    )()
    with pytest.raises(requests.exceptions.HTTPError):
        uploader.upload_image(str(path))


def test_upload_image_safe_returns_none(tmp_path):
    uploader = ImageUploader()
    assert uploader.upload_image_safe(str(tmp_path / "missing.png")) is None


def test_upload_image_safe_returns_result(tmp_path, monkeypatch):
    uploader = ImageUploader()
    monkeypatch.setattr(uploader, "upload_image", lambda *a, **k: {"url": "u"})
    assert uploader.upload_image_safe(str(tmp_path / "a.png")) == {"url": "u"}


def test_module_level_upload_image(monkeypatch, tmp_path):
    path = tmp_path / "a.png"
    path.write_bytes(b"x")
    seen = {}

    class FakeUploader:
        def __init__(self, url, api_key, timeout):
            seen["init"] = (url, api_key, timeout)

        def upload_image(self, file_path, filename=None):
            seen["file_path"] = file_path
            return {"url": "u"}

    monkeypatch.setattr("app.agent.image_upload.ImageUploader", FakeUploader)
    result = upload_image(str(path), url="https://u", api_key="k", timeout=5)
    assert result == {"url": "u"}
    assert seen["init"] == ("https://u", "k", 5)
    assert seen["file_path"] == str(path)
