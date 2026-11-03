"""Unit tests for module helpers: prompts, upload signing, shell parsing, uploads."""

from __future__ import annotations

import hashlib
import hmac
import json

import pytest

from app.agent import module, qwen_client, system_prompt
from app.agent import workspace as workspace_mod
from app.agent.tools import upload as upload_mod
from tests.helpers import FakeResponse


def test_resolve_cwd_relative_and_absolute(workspace):
    assert module._resolve_cwd(".") == str(workspace)
    assert module._resolve_cwd("sub") == str(workspace / "sub")
    absolute = str(workspace / "abs")
    assert module._resolve_cwd(absolute) == absolute


def test_parse_command_quotes_and_fallback():
    assert module._parse_command('python -c "print(1)"') == (
        ["python", "-c", "print(1)"],
        "python",
    )
    assert module._parse_command("") == ([], "")
    # shlex raises on an unbalanced quote; the fallback splits on whitespace.
    assert module._parse_command('echo "unterminated') == (['echo', '"unterminated'], "echo")


def test_get_workspace_path_is_cached(workspace, monkeypatch):
    first = module._get_workspace_path()
    assert first == str(workspace)
    monkeypatch.setattr(workspace_mod, "CURRENT_PATH", str(workspace / "other"))
    second = module._get_workspace_path()
    assert second == str(workspace / "other")


def test_get_system_prompt_filename_and_path():
    assert module.get_system_prompt_filename("1") == "system_software_engineer.md"
    assert module.get_system_prompt_filename("2") == "system_cyber_security.md"
    assert module.get_system_prompt_filename("software_engineer") == "system_software_engineer.md"
    assert module.get_system_prompt_filename("cyber_security") == "system_cyber_security.md"
    assert module.get_system_prompt_filename("unknown") == "system_software_engineer.md"
    assert module.get_system_prompt_filename(None) == "system_software_engineer.md"
    assert module.get_system_prompt_path("1").name == "system_software_engineer.md"


def test_load_system_prompt_by_choice_reads_real_prompts():
    prompt = module.load_system_prompt_by_choice("1")
    assert "software" in prompt.lower() or len(prompt) > 1000
    assert len(module.load_system_prompt_by_choice("2")) > 1000


def test_load_system_prompt_legacy_falls_back(tmp_path, monkeypatch):
    monkeypatch.setattr(system_prompt, "_BASE", tmp_path)
    (tmp_path / "system_software_engineer.md").write_text("fallback", encoding="utf-8")
    assert module.load_system_prompt("missing.md") == "fallback"
    assert module.load_system_prompt("system_software_engineer.md") == "fallback"


def test_signature_v4_matches_independent_hmac_chain():
    secret = "secret"
    date_string = "20260101T000000Z"
    region = "us-east-1"
    product = "oss"
    canonical_request = "PUT\n/bucket/key\n\nhost:bucket.example.com\n\nUNSIGNED-PAYLOAD"

    date = date_string.split("T")[0]
    hashed = hashlib.sha256(canonical_request.encode()).hexdigest()
    string_to_sign = (
        f"OSS4-HMAC-SHA256\n{date_string}\n{date}/{region}/{product}/aliyun_v4_request\n{hashed}"
    )
    s = hmac.new(("aliyun_v4" + secret).encode(), date.encode(), hashlib.sha256).digest()
    a = hmac.new(s, region.encode(), hashlib.sha256).digest()
    u = hmac.new(a, product.encode(), hashlib.sha256).digest()
    c = hmac.new(u, b"aliyun_v4_request", hashlib.sha256).digest()
    expected = hmac.new(c, string_to_sign.encode(), hashlib.sha256).hexdigest()

    assert module._compute_signature_v4(secret, date_string, region, product, canonical_request) == expected


def test_build_upload_canonical_request_filters_and_sorts_headers():
    canonical = module._build_upload_canonical_request(
        "put",
        "bucket",
        "dir/my file.txt",
        {
            "Host": "bucket.example.com",
            "Content-Type": "text/plain",
            "x-oss-date": "20260101T000000Z",
            "X-Custom": "ignored",
        },
        "UNSIGNED-PAYLOAD",
    )
    assert canonical.startswith("PUT\n/bucket/dir/my%20file.txt\n\n")
    assert "content-type:text/plain\n" in canonical
    assert "x-oss-date:20260101T000000Z\n" in canonical
    assert "host" not in canonical  # Host is not part of the signed header set
    assert canonical.endswith("\n\nUNSIGNED-PAYLOAD")


def test_get_sts_token_posts_and_returns_data(monkeypatch):
    seen = {}

    def fake_post(url, **kwargs):
        seen["url"] = url
        seen["json"] = kwargs["json"]
        seen["headers"] = kwargs["headers"]
        return FakeResponse(json_data={"data": {"access_key_id": "ak"}})

    monkeypatch.setattr(upload_mod.requests, "post", fake_post)
    monkeypatch.setattr(upload_mod, "ensure_valid_access_token", lambda: "tok")
    result = module._get_sts_token("a.txt", 12)
    assert result == {"access_key_id": "ak"}
    assert seen["url"].endswith("/api/v2/files/getstsToken")
    assert seen["json"] == {"filename": "a.txt", "filesize": "12", "filetype": "file"}
    assert seen["headers"]["Authorization"] == "Bearer tok"


def test_upload_to_oss_signs_and_puts(monkeypatch):
    seen = {}

    def fake_put(url, **kwargs):
        seen["url"] = url
        seen["headers"] = kwargs["headers"]
        seen["data"] = kwargs["data"]
        return FakeResponse(status_code=200)

    monkeypatch.setattr(upload_mod.requests, "put", fake_put)
    sts = {
        "access_key_id": "ak",
        "access_key_secret": "secret",
        "security_token": "sts",
        "bucketname": "bucket",
        "file_path": "user/file_a.txt",
        "region": "oss-us-east-1",
        "endpoint": "oss.example.com",
    }
    response = module._upload_to_oss(sts, b"payload", content_type="text/plain")
    assert response.status_code == 200
    assert seen["url"] == "https://bucket.oss.example.com/user/file_a.txt"
    assert seen["headers"]["authorization"].startswith("OSS4-HMAC-SHA256 Credential=ak/")
    assert seen["data"] == b"payload"


def test_handle_file_upload_success(monkeypatch):
    monkeypatch.setattr(
        upload_mod,
        "_get_sts_token",
        lambda filename, filesize, filetype="file": {
            "file_path": "user/abc_a.txt",
            "file_url": "https://cdn/a.txt",
            "user_id": "u1",
        },
    )
    uploaded = {}
    monkeypatch.setattr(upload_mod, "_upload_to_oss", lambda sts, data, content_type="text/plain": uploaded.update(data=data) or FakeResponse())

    result = module._handle_file_upload({"content": "hello", "filename": "a.txt"})
    assert result["status"] == "success"
    assert uploaded["data"] == b"hello"
    assert result["result"]["file"]["file"]["filename"] == "a.txt"
    assert result["result"]["file"]["file"]["meta"]["content_type"] == "text/plain"
    assert result["result"]["file"]["file"]["id"] == "abc"


def test_handle_file_upload_missing_content():
    result = module._handle_file_upload({})
    assert result["status"] == "error"
    assert "Missing 'content'" in result["result"]["error_msg"]


def test_handle_file_upload_failure(monkeypatch):
    monkeypatch.setattr(
        upload_mod,
        "_get_sts_token",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("no sts")),
    )
    result = module._handle_file_upload({"content": "x", "filename": "a.txt"})
    assert result["status"] == "error"
    assert "no sts" in result["result"]["error_msg"]


def test_upload_file_content_wrapper(monkeypatch):
    monkeypatch.setattr(
        upload_mod,
        "_handle_file_upload",
        lambda args: {"status": "success", "result": {"file": {"id": "f1"}}},
    )
    assert module.upload_file_content("data", "x.txt") == {"id": "f1"}


def test_upload_file_content_raises(monkeypatch):
    monkeypatch.setattr(
        upload_mod,
        "_handle_file_upload",
        lambda args: {"status": "error", "result": {"error_msg": "bad"}},
    )
    with pytest.raises(RuntimeError, match="bad"):
        module.upload_file_content("data")


def test_trigger_file_parse(monkeypatch):
    seen = {}

    def fake_post(url, **kwargs):
        seen["url"] = url
        seen["json"] = kwargs["json"]
        return FakeResponse(json_data={"success": True})

    monkeypatch.setattr(upload_mod.requests, "post", fake_post)
    monkeypatch.setattr(upload_mod, "ensure_valid_access_token", lambda: None)
    assert module._trigger_file_parse("f1") == {"success": True}
    assert seen["url"].endswith("/api/v2/files/parse")
    assert seen["json"] == {"file_id": "f1"}


def test_wait_for_file_parse_status_polls_until_success(monkeypatch):
    responses = iter(
        [
            FakeResponse(json_data={"data": [{"status": "pending"}]}),
            FakeResponse(json_data={"data": [{"status": "success"}]}),
        ]
    )
    monkeypatch.setattr(upload_mod.requests, "post", lambda *a, **k: next(responses))
    monkeypatch.setattr(upload_mod.time, "sleep", lambda seconds: None)
    result = module._wait_for_file_parse_status("f1")
    assert result["data"][0]["status"] == "success"


def test_expected_tools_and_create_client(monkeypatch):
    assert any(tool["tool"] == "read_file" for tool in module.EXPECTED_TOOLS)
    created = {}

    class FakeClient:
        def __init__(self, model="qwen3.8-max", mode="normal"):
            created["model"] = model
            created["mode"] = mode

    monkeypatch.setattr(qwen_client, "QwenClient", FakeClient)
    client = module.create_client(mode="thinking", model="qwen3.7-plus")
    assert isinstance(client, FakeClient)
    assert created == {"model": "qwen3.7-plus", "mode": "thinking"}
