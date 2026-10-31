"""Unit tests for the hybrid captcha solver (HTTP + fake browser phases).

No Selenium driver is ever created and no HTTP request leaves the process:
sessions are scripted doubles and ``_create_driver`` is patched.
"""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from app.agent import captcha_solver, captcha_solver_hybrid as hybrid
from tests.helpers import FakeResponse


CONFIG = {"NCTOKENSTR": "tok", "NCAPPKEY": "appkey", "SECDATA": "sec-data"}
CONFIG_HTML = f"<script>window._config_ = {json.dumps(CONFIG)};</script>"


class FakeHTTPSession:
    def __init__(self, response):
        self.response = response
        self.calls = []
        self.cookie_sets = []
        self.cookies = SimpleNamespace(
            set=lambda *args, **kwargs: self.cookie_sets.append((args, kwargs))
        )

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


class FakeDriver:
    def __init__(self, *, slider=True, cdp_cookies=None, page_cookies=None):
        self.slider = slider
        self.cdp_cookies = cdp_cookies or []
        self.page_cookies = page_cookies or []
        self.cdp_calls = []
        self.get_calls = []
        self.quit_called = False
        self.current_url = "https://chat.qwen.ai/_____tmd_____/punish"

    def execute_cdp_cmd(self, command, params):
        self.cdp_calls.append((command, params))
        if command == "Network.getAllCookies":
            return {"cookies": self.cdp_cookies}
        return {}

    def get(self, url):
        self.get_calls.append(url)

    def find_element(self, by, selector):
        if selector == "#nc_1_n1z" and self.slider:
            return SimpleNamespace(size={"width": 40}, location={"x": 10, "y": 20})
        if selector == "#nc_1_n1t":
            return SimpleNamespace(size={"width": 300})
        raise RuntimeError(f"no element: {selector}")

    def get_cookies(self):
        return self.page_cookies

    def quit(self):
        self.quit_called = True


def test_send_report_swallows_request_errors():
    class Boom:
        def get(self, *args, **kwargs):
            raise RuntimeError("network down")

    hybrid._send_report(Boom(), "https://x", {}, {})  # must not raise


def test_http_phase_success_extracts_config_and_sends_reports(monkeypatch):
    session = FakeHTTPSession(FakeResponse(status_code=200, text=CONFIG_HTML))
    sent = []
    monkeypatch.setattr(
        hybrid,
        "_send_report",
        lambda sess, url, params, headers: sent.append((url, params, headers)),
    )
    progress = []

    phase_data = hybrid._http_phase(session, "https://chat.qwen.ai/punish", progress.append)

    assert phase_data["config"] == CONFIG
    assert phase_data["nc_token"] == "tok"
    assert phase_data["nc_appkey"] == "appkey"
    assert phase_data["sec_data"] == "sec-data"
    assert phase_data["referer"] == "https://chat.qwen.ai/punish"
    assert session.calls[0][0] == "https://chat.qwen.ai/punish"
    assert session.cookie_sets == [
        (("bx-cookie-test", "1"), {"domain": "chat.qwen.ai"})
    ]
    assert len(sent) == 3
    assert sent[0][0].endswith("/punishTextFetch")
    assert sent[1][0].endswith("/report")
    assert sent[2][0].endswith("/report")
    assert sent[1][1]["type"] == "loadPageSuccess"
    assert sent[2][1]["type"] == "loadSuccessAWSC"
    assert any("Config extracted" in message for message in progress)


def test_http_phase_returns_none_on_non_200(monkeypatch):
    session = FakeHTTPSession(FakeResponse(status_code=403, text="blocked"))

    assert hybrid._http_phase(session, "https://x", lambda msg: None) is None


def test_http_phase_returns_none_on_network_error():
    session = FakeHTTPSession(RuntimeError("offline"))

    assert hybrid._http_phase(session, "https://x", lambda msg: None) is None


def test_http_phase_returns_none_without_config():
    session = FakeHTTPSession(FakeResponse(status_code=200, text="<html></html>"))

    assert hybrid._http_phase(session, "https://x", lambda msg: None) is None


def test_http_phase_returns_none_without_required_tokens():
    html = "<script>window._config_ = " + json.dumps({"SECDATA": "sec"}) + ";</script>"
    session = FakeHTTPSession(FakeResponse(status_code=200, text=html))

    assert hybrid._http_phase(session, "https://x", lambda msg: None) is None


def test_browser_phase_with_driver_success(monkeypatch):
    driver = FakeDriver(cdp_cookies=[{"name": "x5sec", "value": "token-1"}])
    session = SimpleNamespace(
        cookies=[SimpleNamespace(name="token", value="v", domain="chat.qwen.ai", path="/")]
    )
    dragged = {}
    monkeypatch.setattr(
        captcha_solver,
        "_drag_slider_cdp",
        lambda drv, elem, distance: dragged.update(driver=drv, elem=elem, distance=distance),
    )
    monkeypatch.setattr(hybrid, "_wait_for_x5sec", lambda drv, timeout=25: "x5sec-token")
    monkeypatch.setattr(hybrid.time, "sleep", lambda seconds: None)

    result = hybrid._browser_phase_with_driver(
        session,
        {"referer": "https://chat.qwen.ai/punish", "nc_token": "t", "nc_appkey": "a", "sec_data": "s"},
        driver,
        lambda msg: None,
    )

    assert result == "x5sec-token"
    assert dragged["driver"] is driver
    assert dragged["distance"] == 300 - 40 + 5
    assert driver.get_calls == ["https://chat.qwen.ai/punish"]
    assert driver.quit_called is True
    assert any(command == "Network.setCookie" for command, _ in driver.cdp_calls)
    assert any(command == "Network.setBlockedURLs" for command, _ in driver.cdp_calls)


def test_browser_phase_with_driver_missing_slider(monkeypatch):
    driver = FakeDriver(slider=False)
    ticks = iter([0.0, 0.0, 13.0])
    monkeypatch.setattr(hybrid.time, "time", lambda: next(ticks))
    monkeypatch.setattr(hybrid.time, "sleep", lambda seconds: None)

    result = hybrid._browser_phase_with_driver(
        SimpleNamespace(cookies=[]),
        {"referer": "https://chat.qwen.ai/punish"},
        driver,
        lambda msg: None,
    )

    assert result is None
    assert driver.quit_called is True


def test_browser_phase_with_driver_error_quits(monkeypatch):
    class BrokenDriver(FakeDriver):
        def get(self, url):
            raise RuntimeError("navigation failed")

    driver = BrokenDriver()
    monkeypatch.setattr(hybrid.time, "sleep", lambda seconds: None)

    result = hybrid._browser_phase_with_driver(
        SimpleNamespace(cookies=[]),
        {"referer": "https://chat.qwen.ai/punish"},
        driver,
        lambda msg: None,
    )

    assert result is None
    assert driver.quit_called is True


def test_browser_phase_success_via_cdp(monkeypatch):
    driver = FakeDriver(cdp_cookies=[{"name": "x5sec", "value": "cdp-token"}])
    monkeypatch.setattr(captcha_solver, "_create_driver", lambda: driver)
    monkeypatch.setattr(hybrid, "_drag_slider_fast", lambda drv, elem, distance: None)
    monkeypatch.setattr(hybrid.time, "sleep", lambda seconds: None)

    result = hybrid._browser_phase(
        SimpleNamespace(cookies=[]),
        {"referer": "https://chat.qwen.ai/punish", "nc_token": "t", "nc_appkey": "a", "sec_data": "s"},
        lambda msg: None,
    )

    assert result == "cdp-token"
    assert driver.quit_called is True


def test_browser_phase_missing_slider(monkeypatch):
    driver = FakeDriver(slider=False)
    ticks = iter([0.0, 0.0, 13.0])
    monkeypatch.setattr(hybrid.time, "time", lambda: next(ticks))
    monkeypatch.setattr(hybrid.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(captcha_solver, "_create_driver", lambda: driver)

    result = hybrid._browser_phase(
        SimpleNamespace(cookies=[]),
        {"referer": "https://chat.qwen.ai/punish", "nc_token": "t", "nc_appkey": "a", "sec_data": "s"},
        lambda msg: None,
    )

    assert result is None
    assert driver.quit_called is True


def test_solve_captcha_hybrid_returns_none_when_http_phase_fails(monkeypatch):
    progress = []
    monkeypatch.setattr(hybrid, "_http_phase", lambda session, url, report: None)
    monkeypatch.setattr(
        captcha_solver, "_create_driver", lambda: (_ for _ in ()).throw(RuntimeError("no chrome"))
    )

    assert hybrid.solve_captcha_hybrid(object(), "https://x", progress.append) is None
    assert "HTTP phase failed." in progress


def test_solve_captcha_hybrid_returns_x5sec(monkeypatch):
    progress = []
    driver = FakeDriver()
    phase_data = {"referer": "https://x", "nc_token": "t", "nc_appkey": "a", "sec_data": "s"}
    monkeypatch.setattr(hybrid, "_http_phase", lambda session, url, report: phase_data)
    monkeypatch.setattr(captcha_solver, "_create_driver", lambda: driver)
    monkeypatch.setattr(
        hybrid, "_browser_phase_with_driver", lambda session, data, drv, report: "x5sec-token"
    )

    result = hybrid.solve_captcha_hybrid(object(), "https://x", progress.append)

    assert result == "x5sec-token"
    assert "Browser ready. Proceeding with captcha solve..." in progress


def test_solve_captcha_hybrid_browser_startup_error(monkeypatch):
    phase_data = {"referer": "https://x", "nc_token": "t", "nc_appkey": "a", "sec_data": "s"}
    monkeypatch.setattr(hybrid, "_http_phase", lambda session, url, report: phase_data)
    monkeypatch.setattr(
        captcha_solver, "_create_driver", lambda: (_ for _ in ()).throw(RuntimeError("no chrome"))
    )

    assert hybrid.solve_captcha_hybrid(object(), "https://x") is None


def test_solve_captcha_hybrid_handles_progress_errors(monkeypatch):
    phase_data = {"referer": "https://x", "nc_token": "t", "nc_appkey": "a", "sec_data": "s"}
    monkeypatch.setattr(hybrid, "_http_phase", lambda session, url, report: phase_data)
    monkeypatch.setattr(captcha_solver, "_create_driver", lambda: FakeDriver())
    monkeypatch.setattr(
        hybrid, "_browser_phase_with_driver", lambda session, data, drv, report: "token"
    )

    def broken_progress(message):
        raise RuntimeError("ui gone")

    assert hybrid.solve_captcha_hybrid(object(), "https://x", broken_progress) == "token"


def test_solve_captcha_hybrid_swallows_unexpected_errors(monkeypatch):
    def boom(session, url, report):
        raise RuntimeError("unexpected")

    monkeypatch.setattr(hybrid, "_http_phase", boom)
    monkeypatch.setattr(
        captcha_solver, "_create_driver", lambda: (_ for _ in ()).throw(RuntimeError("no chrome"))
    )

    assert hybrid.solve_captcha_hybrid(object(), "https://x") is None
