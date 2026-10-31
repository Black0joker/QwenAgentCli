"""Unit tests for the account-creation helpers (all network mocked)."""

from __future__ import annotations

import hashlib
import string
from types import SimpleNamespace

import pytest
import requests

from app.agent import qwen_account_creator as qac
from tests.helpers import FakeResponse


WAF_HTML = (
    '<textarea id="renderData" style="display:none">'
    'var requestInfo = {"token":"tok","traceid":"trace","refer":"ref",'
    '"userId":"u","userUserId":"uu","sceneId":"scene","region":"cn"};'
    "</textarea>"
    '<script src="//o.alicdn.com/captcha/AliyunCaptcha.js?x=1"></script>'
    '<script>window.__cfg = {"captchaEndpoint": ["https://a", "https://b"]};</script>'
    '<meta name="aliyun_waf_aa" content="aa">'
    '<meta name="aliyun_waf_bb" content="bb">'
)


class FakeSession:
    """Session double exposing only get/post used by the retry helper."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def _next(self):
        item = self.responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def get(self, url, headers=None, timeout=None):
        self.calls.append(("GET", url))
        return self._next()

    def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append(("POST", url))
        return self._next()


def test_password_hash_and_random_string():
    assert qac.hash_password_sha256("secret") == hashlib.sha256(b"secret").hexdigest()

    value = qac.generate_random_string(20)
    assert len(value) == 20
    assert all(char in string.ascii_lowercase + string.digits for char in value)
    custom = qac.generate_random_string(5, "AB")
    assert len(custom) == 5
    assert set(custom) <= {"A", "B"}


def test_signup_request_and_headers():
    payload = qac._qwen_create_signup_request("Name", "a@b.com", "pw")
    assert payload["name"] == "Name"
    assert payload["email"] == "a@b.com"
    assert payload["password"] == qac.hash_password_sha256("pw")
    assert payload["agree"] is True
    assert payload["module"] == "chat"
    assert payload["profile_image_url"].startswith("https://")

    headers = qac._qwen_get_headers()
    assert headers["Host"] == "chat.qwen.ai"
    assert headers["Version"] == "0.2.76"
    assert headers["source"] == "web"
    assert headers["Timezone"].endswith("GMT+0000") or "GMT" in headers["Timezone"]
    assert headers["X-Request-Id"] != qac._qwen_get_headers()["X-Request-Id"]


def test_create_session_sets_default_cookies():
    session = qac._qwen_create_session()
    assert session.cookies.get("qwen-theme") == "light"
    assert session.cookies.get("qwen-locale") == "en-US"
    assert session.cookies.get("x-ap") == "na-vancouver-pop"


def test_extract_waf_tokens_success():
    tokens = qac._qwen_extract_waf_tokens(WAF_HTML)

    assert tokens["u_atoken"] == "tok"
    assert tokens["u_asig"] == "trace"
    assert tokens["u_aref"] == "ref"
    assert tokens["request_info"]["sceneId"] == "scene"
    assert tokens["captcha_js_url"] == "https://o.alicdn.com/captcha/AliyunCaptcha.js?x=1"
    assert tokens["captcha_endpoint"] == ["https://a", "https://b"]
    assert tokens["captcha_config"]["token"] == "tok"
    assert tokens["waf_aa"] == "aa"
    assert tokens["waf_bb"] == "bb"


def test_extract_waf_tokens_rejects_missing_or_invalid_data():
    assert qac._qwen_extract_waf_tokens("<html></html>") is None
    assert (
        qac._qwen_extract_waf_tokens(
            '<textarea id="renderData" style="display:none">'
            "var requestInfo = not-json;</textarea>"
        )
        is None
    )
    assert (
        qac._qwen_extract_waf_tokens(
            '<textarea id="renderData" style="display:none">'
            'var requestInfo = {"traceid":"trace"};</textarea>'
        )
        is None
    )


def test_extract_waf_tokens_optional_fields_default():
    html = (
        '<textarea id="renderData" style="display:none">'
        'var requestInfo = {"token":"tok","traceid":"trace"};</textarea>'
    )
    tokens = qac._qwen_extract_waf_tokens(html)

    assert tokens["u_aref"] == "undefined"
    assert tokens["captcha_js_url"] is None
    assert tokens["captcha_endpoint"] is None
    assert tokens["waf_aa"] is None
    assert tokens["waf_bb"] is None


def test_qwen_request_with_retry_success_and_get():
    response = FakeResponse(status_code=200)
    session = FakeSession([response])

    assert qac._qwen_request_with_retry(session, "GET", "https://x", {}) is response
    assert session.calls == [("GET", "https://x")]


def test_qwen_request_with_retry_honors_retry_after(monkeypatch):
    sleeps = []
    monkeypatch.setattr(qac.time, "sleep", lambda seconds: sleeps.append(seconds))
    session = FakeSession(
        [
            FakeResponse(status_code=429, headers={"retry-after": "0"}),
            FakeResponse(status_code=200),
        ]
    )

    response = qac._qwen_request_with_retry(session, "POST", "https://x", {})

    assert response.status_code == 200
    assert sleeps == [0.0]


def test_qwen_request_with_retry_exhausts_and_returns_last_response(monkeypatch):
    sleeps = []
    monkeypatch.setattr(qac.time, "sleep", lambda seconds: sleeps.append(seconds))
    session = FakeSession(
        [
            FakeResponse(status_code=429, headers={}),
            FakeResponse(status_code=429, headers={}),
        ]
    )

    response = qac._qwen_request_with_retry(
        session, "POST", "https://x", {}, max_retries=1, base_delay=1.0
    )

    assert response.status_code == 429
    assert sleeps == [1.0, 2.0]


def test_qwen_request_with_retry_reraises_last_request_error(monkeypatch):
    sleeps = []
    monkeypatch.setattr(qac.time, "sleep", lambda seconds: sleeps.append(seconds))
    session = FakeSession(
        [
            requests.exceptions.ConnectionError("first"),
            requests.exceptions.ConnectionError("second"),
        ]
    )

    with pytest.raises(requests.exceptions.ConnectionError, match="second"):
        qac._qwen_request_with_retry(
            session, "POST", "https://x", {}, max_retries=1, base_delay=1.0
        )
    assert sleeps == [1.0, 2.0]


def test_mailcreator_request_with_retry(monkeypatch):
    sleeps = []
    monkeypatch.setattr(qac.time, "sleep", lambda seconds: sleeps.append(seconds))
    responses = [
        FakeResponse(status_code=429, headers={"retry-after": "3"}),
        FakeResponse(status_code=200),
    ]
    monkeypatch.setattr(qac.requests, "post", lambda *a, **k: responses.pop(0))

    mail = qac.MailCreator()
    response = mail._request_with_retry("POST", "https://mail", {}, json_payload={})

    assert response.status_code == 200
    assert sleeps == [3.0]


def test_mailcreator_domains_and_account(monkeypatch):
    monkeypatch.setattr(
        qac.requests,
        "get",
        lambda *a, **k: FakeResponse(
            json_data={
                "hydra:member": [
                    {"domain": "active.test", "isActive": True},
                    {"domain": "inactive.test", "isActive": False},
                ]
            }
        ),
    )
    mail = qac.MailCreator()
    assert mail.get_domains() == ["active.test"]

    sent = {}

    def fake_post(url, headers=None, json=None, timeout=None):
        sent.update({"url": url, "json": json})
        return FakeResponse(json_data={"id": "account-1"})

    monkeypatch.setattr(qac.requests, "post", fake_post)
    result = mail.create_account(email="user@active.test", password="pw")

    assert result == {"id": "account-1", "email": "user@active.test", "password": "pw"}
    assert mail.account_id == "account-1"
    assert sent["json"] == {"address": "user@active.test", "password": "pw"}


def test_mailcreator_random_account_and_login(monkeypatch):
    monkeypatch.setattr(qac.requests, "post", lambda *a, **k: FakeResponse(json_data={"id": "id-1"}))
    mail = qac.MailCreator()
    monkeypatch.setattr(mail, "get_domains", lambda: ["mail.test"])
    account = mail.create_account()

    assert account["email"].endswith("@mail.test")
    local_part = account["email"].split("@")[0]
    assert len(local_part) == 12
    assert all(char in string.ascii_lowercase + string.digits for char in local_part)
    assert len(account["password"]) == 16

    monkeypatch.setattr(
        qac.requests,
        "post",
        lambda *a, **k: FakeResponse(json_data={"token": "token-1", "id": "id-1"}),
    )
    login = mail.login()
    assert login == {"token": "token-1", "account_id": "id-1"}


def test_mailcreator_requires_credentials_and_token():
    mail = qac.MailCreator()
    with pytest.raises(Exception, match="Create an account first"):
        mail.login()
    with pytest.raises(Exception, match="Login first"):
        mail.get_messages()
    with pytest.raises(Exception, match="Login first"):
        mail.get_message("m1")


def test_mailcreator_messages(monkeypatch):
    captured = {}

    def fake_get(url, headers=None, timeout=None):
        captured.update({"url": url, "headers": headers})
        return FakeResponse(json_data={"hydra:member": [{"id": "m1"}]})

    monkeypatch.setattr(qac.requests, "get", fake_get)
    mail = qac.MailCreator()
    mail.token = "token-1"

    assert mail.get_messages() == [{"id": "m1"}]
    assert captured["headers"]["authorization"] == "Bearer token-1"

    monkeypatch.setattr(
        qac.requests, "get", lambda *a, **k: FakeResponse(json_data={"id": "m1", "text": "body"})
    )
    assert mail.get_message("m1") == {"id": "m1", "text": "body"}


def test_find_qwen_activation_email(monkeypatch):
    mail = qac.MailCreator()
    mail.token = "token-1"
    link = "https://chat.qwen.ai/api/v1/auths/activate?id=abc-123&token=TOKEN"
    monkeypatch.setattr(
        mail,
        "get_messages",
        lambda: [
            {"id": "1", "from": {"address": "other@example.com"}},
            {"id": "2", "from": {"address": "qwenlm@service.qwenlm.ai"}},
        ],
    )
    monkeypatch.setattr(
        mail,
        "get_message",
        lambda message_id: {
            "id": message_id,
            "subject": "Activate",
            "text": f"Activate here: {link}",
            "html": [],
        },
    )
    monkeypatch.setattr(qac.time, "sleep", lambda seconds: None)

    result = mail.find_qwen_activation_email(max_wait=10, poll_interval=0)

    assert result["activation_link"] == link
    assert result["sender"] == "qwenlm@service.qwenlm.ai"
    assert result["subject"] == "Activate"


def test_find_qwen_activation_email_timeout(monkeypatch):
    mail = qac.MailCreator()
    mail.token = "token-1"
    monkeypatch.setattr(mail, "get_messages", lambda: [])
    monkeypatch.setattr(qac.time, "sleep", lambda seconds: None)
    ticks = iter([0.0, 0.0, 0.0, 2.0])
    monkeypatch.setattr(qac.time, "time", lambda: next(ticks))

    assert mail.find_qwen_activation_email(max_wait=1, poll_interval=0) is None


def test_activate_account_success_and_redirect(monkeypatch):
    response = FakeResponse(status_code=200, text="activated")
    response.url = "https://chat.qwen.ai/final"
    monkeypatch.setattr(qac.requests, "get", lambda *a, **k: response)

    creator = qac.QwenAccountCreator()
    result = creator.activate_account("https://chat.qwen.ai/activate")

    assert result["success"] is True
    assert result["status_code"] == 200
    assert result["response_text"] == "activated"
    assert result["final_url"] == "https://chat.qwen.ai/final"

    response.status_code = 302
    assert creator.activate_account("https://chat.qwen.ai/activate")["success"] is True

    response.status_code = 400
    assert creator.activate_account("https://chat.qwen.ai/activate")["success"] is False


def test_activate_account_network_error(monkeypatch):
    def boom(*args, **kwargs):
        raise requests.exceptions.Timeout("timed out")

    monkeypatch.setattr(qac.requests, "get", boom)

    result = qac.QwenAccountCreator().activate_account("https://chat.qwen.ai/activate")

    assert result == {
        "success": False,
        "status_code": None,
        "response_text": "timed out",
        "error": "network_error",
    }


def test_signup_helpers_build_urls_and_payloads(monkeypatch):
    calls = []

    def fake_request(session, method, url, headers, json_payload=None):
        calls.append({"session": session, "method": method, "url": url, "payload": json_payload})
        return "response"

    monkeypatch.setattr(qac, "_qwen_request_with_retry", fake_request)

    assert qac._qwen_signup_without_captcha("s", "n", "e", "p") == "response"
    assert calls[-1]["url"] == "https://chat.qwen.ai/api/v1/auths/signup"
    assert calls[-1]["payload"]["password"] == qac.hash_password_sha256("p")

    assert qac._qwen_signup_with_captcha("s", "n", "e", "p", "tok", "sig", "ref") == "response"
    assert calls[-1]["url"].endswith("?u_atoken=tok&u_asig=sig&u_aref=ref")


def test_signup_full_flow_without_waf(monkeypatch):
    monkeypatch.setattr(qac, "_qwen_create_session", lambda: "session")
    monkeypatch.setattr(
        qac,
        "_qwen_signup_without_captcha",
        lambda *a: FakeResponse(status_code=200, text='{"ok": 1}', json_data={"ok": 1}),
    )

    result = qac.qwen_signup_full_flow("n", "e", "p")

    assert result["success"] is True
    assert result["status_code"] == 200
    assert result["session"] == "session"


def test_signup_full_flow_rejects_non_json(monkeypatch):
    monkeypatch.setattr(qac, "_qwen_create_session", lambda: "session")
    monkeypatch.setattr(
        qac,
        "_qwen_signup_without_captcha",
        lambda *a: FakeResponse(status_code=200, text="<html>oops</html>"),
    )

    result = qac.qwen_signup_full_flow("n", "e", "p")

    assert result["success"] is False
    assert result["status_code"] == 200


def test_signup_full_flow_waf_without_tokens(monkeypatch):
    monkeypatch.setattr(qac, "_qwen_create_session", lambda: "session")
    monkeypatch.setattr(
        qac,
        "_qwen_signup_without_captcha",
        lambda *a: FakeResponse(
            status_code=200,
            text='<textarea id="renderData" style="display:none">'
            "var requestInfo = nope;</textarea>",
        ),
    )

    result = qac.qwen_signup_full_flow("n", "e", "p")

    assert result["success"] is False
    assert result["error"] == "Failed to extract WAF tokens"


def test_signup_full_flow_waf_non_interactive(monkeypatch):
    monkeypatch.setattr(qac, "_qwen_create_session", lambda: "session")
    monkeypatch.setattr(
        qac,
        "_qwen_signup_without_captcha",
        lambda *a: FakeResponse(status_code=200, text=WAF_HTML),
    )

    result = qac.qwen_signup_full_flow("n", "e", "p", interactive=False)

    assert result["success"] is False
    assert result["needs_captcha_solve"] is True
    assert result["tokens"]["u_atoken"] == "tok"


def test_signup_full_flow_interactive_captcha(monkeypatch):
    monkeypatch.setattr(qac, "_qwen_create_session", lambda: "session")
    monkeypatch.setattr(
        qac,
        "_qwen_signup_without_captcha",
        lambda *a: FakeResponse(status_code=200, text=WAF_HTML),
    )
    monkeypatch.setattr(qac.webbrowser, "open", lambda url: True)

    def fake_server(html, port, shutdown_event):
        shutdown_event.set()
        return (
            SimpleNamespace(shutdown=lambda: None),
            None,
            {"u_atoken": "solved", "u_asig": "sig", "u_aref": "ref"},
        )

    monkeypatch.setattr(qac, "_qwen_start_local_server", fake_server)
    monkeypatch.setattr(
        qac,
        "_qwen_signup_with_captcha",
        lambda *a: FakeResponse(status_code=200, text='{"ok": 1}', json_data={"ok": 1}),
    )

    result = qac.qwen_signup_full_flow("n", "e", "p", interactive=True)

    assert result["success"] is True
    assert result["tokens"]["solved_u_atoken"] == "solved"
    assert result["tokens"]["solved_u_asig"] == "sig"
