"""Unit tests for ``QwenClient`` API methods with all HTTP mocked.

The autouse ``isolated_runtime`` fixture already points cookie/log paths at a
temporary directory and blocks real ``requests.Session.request`` calls. These
tests go one step further: they replace the client's session with a scripted
in-memory double and patch the token helpers imported into ``app.agent.qwen_client``.
"""

from __future__ import annotations

import json

import pytest
import requests

from app.agent import qwen_client
from app.agent.qwen_client import QwenClient
from tests.helpers import FakeResponse


UNAUTHORIZED_BODY = {
    "success": False,
    "request_id": "req-unauthorized",
    "data": {
        "code": "unauthorized",
        "details": "Token has expired, please log in again.",
    },
}


class ScriptedSession:
    """In-memory stand-in for ``requests.Session``.

    ``responses`` is a list of ``FakeResponse`` objects or exceptions. Every
    call is recorded; ``request`` and ``post`` consume the next scripted item.
    """

    def __init__(self, responses=None):
        self.responses = list(responses or [])
        self.headers = {}
        self.cookies = {}
        self.verify = None
        self.calls = []
        self.uploaded = None
        self.closed = False

    def _next(self):
        if not self.responses:
            raise AssertionError("No scripted response left")
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def request(self, method, url, **kwargs):
        self.calls.append({"method": method, "url": url, **kwargs})
        return self._next()

    def post(self, url, **kwargs):
        self.calls.append({"method": "POST", "url": url, **kwargs})
        files = kwargs.get("files")
        if files:
            name, file_obj, content_type = files["file"]
            self.uploaded = {
                "name": name,
                "content": file_obj.read(),
                "content_type": content_type,
            }
        return self._next()

    def close(self):
        self.closed = True


@pytest.fixture
def make_client(monkeypatch):
    """Factory returning a ``QwenClient`` with token helpers and session faked."""
    state = {
        "active_token": "active-token",
        "refresh_token": "refresh-token",
        "next_token": "next-token",
        "next_refresh": "next-refresh-token",
        "token_count": 1,
        "remove_result": False,
        "remove_calls": 0,
        "ensure_calls": 0,
        "refresh_result": None,
        "refresh_calls": 0,
    }

    def fake_ensure():
        state["ensure_calls"] += 1
        return state["active_token"]

    def fake_refresh(*args, **kwargs):
        state["refresh_calls"] += 1
        return state["refresh_result"]

    def fake_remove():
        state["remove_calls"] += 1
        if not state["remove_result"]:
            return False
        state["active_token"] = state["next_token"]
        state["refresh_token"] = state["next_refresh"]
        state["token_count"] = max(0, state["token_count"] - 1)
        return True

    monkeypatch.setattr(
        qwen_client,
        "build_cookies_with_active_token",
        lambda: {"token": state["active_token"], "qwen-theme": "dark"},
    )
    monkeypatch.setattr(qwen_client, "get_active_token", lambda: state["active_token"])
    monkeypatch.setattr(
        qwen_client,
        "build_headers",
        lambda token=None: (
            {"Authorization": f"Bearer {token}"} if token else {}
        ),
    )
    monkeypatch.setattr(qwen_client, "ensure_valid_access_token", fake_ensure)
    monkeypatch.setattr(
        qwen_client, "get_active_refresh_token", lambda: state["refresh_token"]
    )
    monkeypatch.setattr(qwen_client, "refresh_access_token", fake_refresh)
    monkeypatch.setattr(qwen_client, "get_token_count", lambda: state["token_count"])
    monkeypatch.setattr(qwen_client, "remove_first_token", fake_remove)

    def _make(mode="thinking", model="qwen3.8-max"):
        client = QwenClient(model=model, mode=mode)
        real_session = client.session
        client.session = ScriptedSession()
        # Preserve the headers/cookies the constructor installed so the
        # initialization test observes real behavior.
        client.session.headers.update(real_session.headers)
        client.session.cookies.update(real_session.cookies)
        real_session.close()
        client._test_state = state
        return client

    return _make


def script(client, *responses):
    client.session.responses = list(responses)
    return client


# ---------------------------------------------------------------------------
# Construction / request plumbing
# ---------------------------------------------------------------------------


def test_client_initialization_sets_defaults(make_client):
    client = make_client(mode="thinking", model="qwen3.7-plus")

    assert client.model == "qwen3.7-plus"
    assert client.Mode == "thinking"
    assert client.new_chat_url == "https://chat.qwen.ai/api/v2/chats/new"
    assert client.completion_url == "https://chat.qwen.ai/api/v2/chat/completions"
    assert client._token == "active-token"
    assert client._cookies["token"] == "active-token"
    assert client.session.headers["Authorization"] == "Bearer active-token"
    assert client.session.cookies["token"] == "active-token"
    assert client.session.cookies["qwen-theme"] == "dark"
    assert client.session.verify is None


def test_request_refreshes_headers_and_raises_for_status(make_client):
    client = make_client()
    response = FakeResponse(status_code=200, json_data={"ok": True})
    script(client, response)

    result = client._request("GET", "https://chat.qwen.ai/api/v2/test")

    assert result is response
    assert response.raise_for_status_called is True
    assert client.session.headers["Authorization"] == "Bearer active-token"
    call = client.session.calls[0]
    assert call["method"] == "GET"
    assert call["url"] == "https://chat.qwen.ai/api/v2/test"


def test_request_401_refreshes_token_and_retries_once(make_client):
    client = make_client()
    client._test_state["refresh_result"] = {"access_token": "new-token"}
    first = FakeResponse(status_code=401)
    second = FakeResponse(status_code=200, json_data={"ok": True})
    script(client, first, second)

    result = client._request("POST", "https://chat.qwen.ai/api/v2/test", json={"a": 1})

    assert result is second
    assert len(client.session.calls) == 2
    assert client._token == "new-token"
    assert client._cookies["token"] == "new-token"
    assert client._cookies["refresh_token"] == "refresh-token"
    assert client.session.headers["Authorization"] == "Bearer new-token"
    assert client.session.cookies["token"] == "new-token"


def test_request_401_without_refresh_raises(make_client):
    client = make_client()
    client._test_state["refresh_result"] = None
    script(client, FakeResponse(status_code=401))

    with pytest.raises(requests.exceptions.HTTPError, match="HTTP 401"):
        client._request("GET", "https://chat.qwen.ai/api/v2/test")

    assert len(client.session.calls) == 1
    assert client._test_state["refresh_calls"] == 1


def test_request_network_error_is_reraised(make_client):
    client = make_client()
    script(client, requests.exceptions.ConnectionError("network down"))

    with pytest.raises(requests.exceptions.ConnectionError, match="network down"):
        client._request("GET", "https://chat.qwen.ai/api/v2/test")


def test_is_unauthorized_payload_detection():
    assert qwen_client._is_unauthorized_payload(UNAUTHORIZED_BODY) is True
    assert (
        qwen_client._is_unauthorized_payload(
            {"success": False, "data": {"code": "Unauthorized"}}
        )
        is True
    )
    assert (
        qwen_client._is_unauthorized_payload(
            {
                "success": False,
                "data": {"details": "Token has expired, please log in again."},
            }
        )
        is True
    )
    assert (
        qwen_client._is_unauthorized_payload(
            {"success": True, "data": {"code": "unauthorized"}}
        )
        is False
    )
    assert (
        qwen_client._is_unauthorized_payload(
            {"success": False, "data": {"code": "rate_limited"}}
        )
        is False
    )
    assert qwen_client._is_unauthorized_payload("not a dict") is False


def test_request_200_unauthorized_refreshes_and_retries(make_client):
    client = make_client()
    client._test_state["refresh_result"] = {"access_token": "new-token"}
    first = FakeResponse(status_code=200, json_data=UNAUTHORIZED_BODY)
    second = FakeResponse(status_code=200, json_data={"success": True, "data": []})
    script(client, first, second)

    result = client._request("GET", "https://chat.qwen.ai/api/v2/chats/")

    assert result is second
    assert len(client.session.calls) == 2
    assert client._test_state["refresh_calls"] == 1
    assert client._token == "new-token"
    assert client._cookies["token"] == "new-token"
    assert client.session.headers["Authorization"] == "Bearer new-token"


def test_request_200_unauthorized_rotates_when_refresh_fails(make_client):
    client = make_client()
    state = client._test_state
    state["token_count"] = 2
    state["remove_result"] = True
    first = FakeResponse(status_code=200, json_data=UNAUTHORIZED_BODY)
    second = FakeResponse(status_code=200, json_data={"success": True, "data": []})
    script(client, first, second)

    result = client._request("GET", "https://chat.qwen.ai/api/v2/chats/")

    assert result is second
    assert state["remove_calls"] == 1
    assert state["token_count"] == 1
    assert client._token == "next-token"
    assert client._cookies["token"] == "next-token"
    assert client._cookies["refresh_token"] == "next-refresh-token"
    assert client.session.cookies["token"] == "next-token"
    assert client.session.cookies["refresh_token"] == "next-refresh-token"


def test_request_200_unauthorized_without_recovery_raises(make_client):
    client = make_client()
    script(client, FakeResponse(status_code=200, json_data=UNAUTHORIZED_BODY))

    with pytest.raises(requests.exceptions.HTTPError, match="no usable token"):
        client._request("GET", "https://chat.qwen.ai/api/v2/chats/")

    assert len(client.session.calls) == 1
    assert client._test_state["refresh_calls"] == 1
    assert client._test_state["remove_calls"] == 0


def test_request_200_unauthorized_retries_only_once(make_client):
    client = make_client()
    client._test_state["refresh_result"] = {"access_token": "new-token"}
    script(
        client,
        FakeResponse(status_code=200, json_data=UNAUTHORIZED_BODY),
        FakeResponse(status_code=200, json_data=UNAUTHORIZED_BODY),
    )

    with pytest.raises(requests.exceptions.HTTPError, match="no usable token"):
        client._request("GET", "https://chat.qwen.ai/api/v2/chats/")

    assert len(client.session.calls) == 2
    assert client._test_state["refresh_calls"] == 1


def test_apply_token_ignores_empty_value(make_client):
    client = make_client()
    before = client._token

    client._apply_token(None)
    client._apply_token("")

    assert client._token == before


def test_ensure_token_keeps_existing_token_when_refresh_returns_none(make_client, monkeypatch):
    client = make_client()
    monkeypatch.setattr(qwen_client, "ensure_valid_access_token", lambda: None)

    assert client._ensure_token() == "active-token"


# ---------------------------------------------------------------------------
# Chat CRUD
# ---------------------------------------------------------------------------


def test_create_chat_returns_id_and_sends_model(make_client):
    client = make_client(model="qwen3.7-plus")
    script(client, FakeResponse(json_data={"data": {"id": "chat-1"}}))

    chat_id = client.create_chat()

    assert chat_id == "chat-1"
    call = client.session.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == client.new_chat_url
    payload = call["json"]
    assert payload["title"] == "New Chat"
    assert payload["models"] == ["qwen3.7-plus"]
    assert payload["chat_mode"] == "normal"
    assert payload["chat_type"] == "t2t"
    assert payload["project_id"] == ""
    assert isinstance(payload["timestamp"], int)


def test_fetch_chats_returns_list_and_sends_pagination(make_client):
    chats = [{"id": "a"}, {"id": "b"}]
    client = make_client()
    script(client, FakeResponse(json_data={"data": chats}))

    assert client.fetch_chats() == chats
    call = client.session.calls[0]
    assert call["method"] == "GET"
    assert call["url"] == "https://chat.qwen.ai/api/v2/chats/"
    assert call["params"] == {"page": "1", "exclude_project": "true"}


def test_fetch_all_chats_returns_payload(make_client):
    payload = {
        "success": True,
        "request_id": "req-1",
        "data": [{"id": "a", "chat": {"messages": []}}],
    }
    client = make_client()
    script(client, FakeResponse(json_data=payload))

    assert client.fetch_all_chats() == payload
    assert client.session.calls[0]["url"] == "https://chat.qwen.ai/api/v2/chats/all"


def test_fetch_chats_recovers_from_unauthorized_body(make_client):
    """Regression: HTTP 200 + success=false/code=unauthorized must rotate."""
    client = make_client()
    client._test_state["refresh_result"] = {"access_token": "new-token"}
    script(
        client,
        FakeResponse(status_code=200, json_data=UNAUTHORIZED_BODY),
        FakeResponse(status_code=200, json_data={"data": [{"id": "chat-1"}]}),
    )

    assert client.fetch_chats() == [{"id": "chat-1"}]
    assert len(client.session.calls) == 2
    assert client._token == "new-token"


def test_fetch_all_chats_raises_when_unsuccessful(make_client):
    client = make_client()
    script(client, FakeResponse(json_data={"success": False, "data": []}))

    with pytest.raises(RuntimeError, match="success=false"):
        client.fetch_all_chats()


def test_get_chat_parent_id_returns_current_id(make_client):
    client = make_client()
    script(client, FakeResponse(json_data={"data": {"currentId": "parent-1"}}))

    assert client.get_chat_parent_Id("chat-1") == "parent-1"
    assert (
        client.session.calls[0]["url"]
        == "https://chat.qwen.ai/api/v2/chats/chat-1"
    )


def test_get_chat_history_returns_full_payload(make_client):
    payload = {"data": {"id": "chat-1", "history": []}}
    client = make_client()
    script(client, FakeResponse(json_data=payload))

    assert client.get_chat_history("chat-1") == payload


def test_get_chat_messages_wraps_data_in_list(make_client):
    client = make_client()
    script(client, FakeResponse(json_data={"data": {"id": "chat-1", "messages": []}}))

    result = client.get_chat_messages("chat-1")

    assert result["data"] == [{"id": "chat-1", "messages": []}]


def test_delete_chat_returns_response_payload(make_client):
    client = make_client()
    script(client, FakeResponse(json_data={"success": True, "data": {"status": True}}))

    result = client.delete_chat("chat-1")

    assert result == {"success": True, "data": {"status": True}}
    call = client.session.calls[0]
    assert call["method"] == "DELETE"
    assert call["url"] == "https://chat.qwen.ai/api/v2/chats/chat-1"


def test_delete_all_chats_returns_response_payload(make_client):
    payload = {"success": True, "request_id": "r", "data": {"status": True}}
    client = make_client()
    script(client, FakeResponse(json_data=payload))

    assert client.delete_all_chats() == payload
    call = client.session.calls[0]
    assert call["method"] == "DELETE"
    assert call["url"] == "https://chat.qwen.ai/api/v2/chats/"


# ---------------------------------------------------------------------------
# Uploads
# ---------------------------------------------------------------------------


def test_upload_chat_from_in_memory_dict(make_client):
    client = make_client()
    payload = {"success": True, "data": [{"id": "a"}]}
    script(client, FakeResponse(json_data={"success": True}))

    result = client.upload_chat(payload)

    assert result == {"success": True}
    call = client.session.calls[0]
    assert call["url"] == "https://chat.qwen.ai/api/v2/chats/import"
    assert call["headers"] == {"Content-Type": None}
    assert client.session.uploaded["name"] == "upload.json"
    assert client.session.uploaded["content_type"] == "application/json"
    assert json.loads(client.session.uploaded["content"]) == payload


def test_upload_chat_from_path(make_client, tmp_path):
    client = make_client()
    path = tmp_path / "chat.json"
    path.write_text('{"hello": "world"}', encoding="utf-8")
    script(client, FakeResponse(json_data={"success": True}))

    client.upload_chat(str(path))

    assert client.session.uploaded["name"] == "chat.json"
    assert json.loads(client.session.uploaded["content"]) == {"hello": "world"}


def test_upload_chat_missing_path_raises(make_client, tmp_path):
    client = make_client()

    with pytest.raises(FileNotFoundError):
        client.upload_chat(str(tmp_path / "missing.json"))

    assert client.session.calls == []


def test_upload_image_builds_vision_file_object(make_client, tmp_path, monkeypatch):
    client = make_client()
    image = tmp_path / "photo.png"
    image.write_bytes(b"\x89PNG-data")

    sts_data = {
        "file_path": "user-1/file-abc_photo.png",
        "file_url": "https://oss.example/photo.png",
        "user_id": "user-1",
    }
    monkeypatch.setattr(qwen_client, "_get_sts_token", lambda *a, **k: sts_data)
    uploaded = {}

    def fake_upload(sts, data, content_type="text/plain"):
        uploaded.update({"sts": sts, "data": data, "content_type": content_type})

    monkeypatch.setattr(qwen_client, "_upload_to_oss", fake_upload)

    file_obj = client.upload_image(str(image))

    assert uploaded["data"] == b"\x89PNG-data"
    assert uploaded["content_type"] == "image/png"
    assert uploaded["sts"] is sts_data
    assert file_obj["type"] == "image"
    assert file_obj["id"] == "file-abc"
    assert file_obj["name"] == "photo.png"
    assert file_obj["url"] == "https://oss.example/photo.png"
    assert file_obj["size"] == len(b"\x89PNG-data")
    assert file_obj["file_type"] == "image/png"
    assert file_obj["file"]["user_id"] == "user-1"
    assert file_obj["file"]["meta"] == {
        "name": "photo.png",
        "size": len(b"\x89PNG-data"),
        "content_type": "image/png",
    }


def test_upload_image_missing_file_raises(make_client, tmp_path):
    client = make_client()

    with pytest.raises(FileNotFoundError, match="Image file not found"):
        client.upload_image(str(tmp_path / "nope.png"))


# ---------------------------------------------------------------------------
# Prompt streaming
# ---------------------------------------------------------------------------


def test_stop_sending_prompt_sends_chat_and_response_ids(make_client):
    client = make_client()
    script(client, FakeResponse(json_data={"success": True}))

    assert client.StopSendingPrompt("chat-1", "resp-1") is None

    call = client.session.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "https://chat.qwen.ai/api/v2/chat/completions/stop"
    assert call["params"] == {"chat_id": "chat-1"}
    assert call["json"] == {"chat_id": "chat-1", "response_id": "resp-1"}


def test_send_prompt_thinking_mode_payload(make_client):
    client = make_client(mode="thinking", model="qwen3.7-plus")
    stream = FakeResponse(headers={"Content-Type": "text/event-stream"})
    script(client, stream)

    result = client.send_prompt("hello", "chat-1", parent_message_id="parent-1")

    assert result is stream
    call = client.session.calls[0]
    assert call["url"] == "https://chat.qwen.ai/api/v2/chat/completions"
    assert call["params"] == {"chat_id": "chat-1"}
    assert call["stream"] is True
    payload = call["json"]
    assert payload["stream"] is True
    assert payload["incremental_output"] is True
    assert payload["model"] == "qwen3.7-plus"
    assert payload["parent_id"] == "parent-1"
    message = payload["messages"][0]
    assert message["role"] == "user"
    assert message["content"] == "hello"
    assert message["files"] == []
    assert message["parentId"] == "parent-1"
    assert message["models"] == ["qwen3.7-plus"]
    assert message["feature_config"]["thinking_enabled"] is True
    assert message["feature_config"]["thinking_mode"] == "Thinking"
    assert payload["timestamp"] == message["timestamp"] + 1


def test_send_prompt_normal_mode_and_files(make_client):
    client = make_client(mode="normal")
    files = [{"id": "file-1", "name": "a.txt"}]
    script(client, FakeResponse(headers={"Content-Type": "text/event-stream"}))

    client.send_prompt("hello", "chat-1", files=files)

    message = client.session.calls[0]["json"]["messages"][0]
    assert message["files"] == files
    assert message["feature_config"]["thinking_enabled"] is False
    assert message["feature_config"]["thinking_mode"] == "Fast"
    assert message["feature_config"]["auto_thinking"] is False


def test_send_prompt_401_refreshes_and_resends(make_client):
    client = make_client()
    client._test_state["refresh_result"] = {"access_token": "new-token"}
    first = FakeResponse(status_code=401, headers={"Content-Type": "text/plain"})
    second = FakeResponse(headers={"Content-Type": "text/event-stream"})
    script(client, first, second)

    result = client.send_prompt("hello", "chat-1")

    assert result is second
    assert len(client.session.calls) == 2
    assert client._token == "new-token"
    assert client.session.headers["Authorization"] == "Bearer new-token"
    assert client.session.calls[0]["json"] == client.session.calls[1]["json"]


def test_send_prompt_200_unauthorized_refreshes_and_resends(make_client):
    client = make_client()
    client._test_state["refresh_result"] = {"access_token": "new-token"}
    first = FakeResponse(
        headers={"Content-Type": "application/json"}, json_data=UNAUTHORIZED_BODY
    )
    second = FakeResponse(headers={"Content-Type": "text/event-stream"})
    script(client, first, second)

    result = client.send_prompt("hello", "chat-1")

    assert result is second
    assert len(client.session.calls) == 2
    assert client._token == "new-token"
    assert client.session.calls[0]["json"] == client.session.calls[1]["json"]


def test_send_prompt_200_unauthorized_rotates_when_refresh_fails(make_client):
    client = make_client()
    state = client._test_state
    state["token_count"] = 2
    state["remove_result"] = True
    first = FakeResponse(
        headers={"Content-Type": "application/json"}, json_data=UNAUTHORIZED_BODY
    )
    second = FakeResponse(headers={"Content-Type": "text/event-stream"})
    script(client, first, second)

    result = client.send_prompt("hello", "chat-1")

    assert result is second
    assert state["remove_calls"] == 1
    assert client._token == "next-token"


def test_send_prompt_200_unauthorized_without_recovery_returns_error(make_client):
    client = make_client()
    script(
        client,
        FakeResponse(
            headers={"Content-Type": "application/json"},
            json_data=UNAUTHORIZED_BODY,
        ),
    )

    result = client.send_prompt("hello", "chat-1")

    assert result == {
        "error": "unauthorized",
        "code": "unauthorized",
        "details": "Token has expired, please log in again.",
        "raw": UNAUTHORIZED_BODY,
    }
    assert len(client.session.calls) == 1


def test_send_prompt_json_captcha_response(make_client):
    client = make_client()
    script(
        client,
        FakeResponse(
            headers={"Content-Type": "application/json"},
            json_data={"ret": "captcha", "data": {"url": "https://captcha.example"}},
        ),
    )

    result = client.send_prompt("hello", "chat-1")

    assert result == {"error": "captcha", "url": "https://captcha.example"}


def test_send_prompt_json_api_error_response(make_client):
    client = make_client()
    data = {"data": {"code": "RateLimited", "details": "slow down"}}
    script(
        client,
        FakeResponse(headers={"Content-Type": "application/json"}, json_data=data),
    )

    result = client.send_prompt("hello", "chat-1")

    assert result == {
        "error": "api",
        "code": "RateLimited",
        "details": "slow down",
        "raw": data,
    }


def test_send_prompt_json_without_data_code_uses_unknown_error(make_client):
    client = make_client()
    script(
        client,
        FakeResponse(headers={"Content-Type": "application/json"}, json_data={}),
    )

    result = client.send_prompt("hello", "chat-1")

    assert result["error"] == "api"
    assert result["code"] == "unknown_error"
    assert result["details"] == ""


# ---------------------------------------------------------------------------
# Account settings / lifecycle
# ---------------------------------------------------------------------------


def test_me_returns_account_payload(make_client):
    client = make_client()
    script(client, FakeResponse(json_data={"id": "u1", "email": "a@b.com"}))

    assert client.Me() == {"id": "u1", "email": "a@b.com"}
    call = client.session.calls[0]
    assert call["method"] == "GET"
    assert call["url"] == "https://chat.qwen.ai/api/v1/auths/"


def test_update_system_prompt_sends_instruction(make_client):
    client = make_client()
    script(client, FakeResponse(json_data={"success": True}))

    result = client.update_system_prompt("be helpful")

    assert result == {"success": True}
    call = client.session.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == "https://chat.qwen.ai/api/v2/users/user/settings/update"
    assert call["json"] == {
        "personalization": {
            "name": "",
            "description": "",
            "instruction": "be helpful",
        }
    }


def test_update_settings_disables_all_tools(make_client):
    client = make_client()
    script(client, FakeResponse(json_data={"success": True}))

    assert client.update_settings() == {"success": True}

    call = client.session.calls[0]
    assert call["url"] == "https://chat.qwen.ai/api/v2/users/user/settings/update"
    tools = call["json"]["tools_enabled"]
    assert set(tools) == {
        "web_extractor",
        "web_search_image",
        "web_search",
        "image_gen_tool",
        "code_interpreter",
        "history_retriever",
        "image_edit_tool",
        "bio",
        "image_zoom_in_tool",
    }
    assert all(value is False for value in tools.values())


def test_close_closes_session_and_tolerates_none(make_client):
    client = make_client()
    session = client.session

    client.close()
    assert session.closed is True

    client.session = None
    client.close()  # must not raise
