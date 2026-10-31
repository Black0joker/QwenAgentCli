"""Unit tests for the captcha solvers (no real browser, no network)."""

from __future__ import annotations

import sys

import pytest

from app.agent import captcha_solver, captcha_solver_hybrid as hybrid


def test_extract_config_parses_nested_json():
    html = 'x window._config_ = {"a": 1, "nested": {"b": "}"}}; y'
    assert hybrid._extract_config(html) == {"a": 1, "nested": {"b": "}"}}


def test_extract_config_handles_escaped_quotes_and_missing():
    html = 'window._config_ = {"a": "say \\"hi\\"", "b": 2}'
    assert hybrid._extract_config(html) == {"a": 'say "hi"', "b": 2}
    assert hybrid._extract_config("no config") is None
    assert hybrid._extract_config("window._config_ = no-brace") is None
    assert hybrid._extract_config('window._config_ = {"a": 1') is None


def test_find_bundled_chrome_windows_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(captcha_solver, "_base_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    chrome = tmp_path / "chrome" / "chrome-win64" / "chrome.exe"
    driver = tmp_path / "chrome" / "chromedriver.exe"
    chrome.parent.mkdir(parents=True)
    chrome.write_text("", encoding="utf-8")
    driver.write_text("", encoding="utf-8")
    assert captcha_solver._find_bundled_chrome() == (str(chrome), str(driver))


def test_find_bundled_chrome_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(captcha_solver, "_base_dir", lambda: tmp_path)
    assert captcha_solver._find_bundled_chrome() == (None, None)


def test_extract_x5sec_via_cdp(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)

    class Driver:
        current_url = "https://chat.qwen.ai/"

        def execute_cdp_cmd(self, cmd, params):
            assert cmd == "Network.getAllCookies"
            return {"cookies": [{"name": "x5sec", "value": "token", "domain": ".qwen.ai"}]}

        def get_cookies(self):
            return []

    assert captcha_solver._extract_x5sec(Driver()) == "token"


def test_extract_x5sec_via_page_cookie(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)

    class Driver:
        current_url = "https://chat.qwen.ai/"

        def execute_cdp_cmd(self, cmd, params):
            raise RuntimeError("cdp unavailable")

        def get_cookies(self):
            return [{"name": "x5sec", "value": "page-token"}]

    assert captcha_solver._extract_x5sec(Driver()) == "page-token"


def test_extract_x5sec_redirects_back(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)
    visited = []

    class Driver:
        current_url = "https://chat.qwen.ai/"

        def execute_cdp_cmd(self, cmd, params):
            return {"cookies": []}

        def get_cookies(self):
            return [{"name": "x5sec", "value": "after-redirect"}] if visited else []

        def get(self, url):
            visited.append(url)

    assert captcha_solver._extract_x5sec(Driver()) == "after-redirect"
    assert visited == ["https://chat.qwen.ai/"]


def test_extract_x5sec_returns_none(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)

    class Driver:
        current_url = "https://chat.qwen.ai/_____tmd_____/punish"

        def execute_cdp_cmd(self, cmd, params):
            return {"cookies": []}

        def get_cookies(self):
            return []

    assert captcha_solver._extract_x5sec(Driver()) is None


def test_drag_slider_cdp_dispatches_mouse_events(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)
    monkeypatch.setattr(captcha_solver.random, "uniform", lambda a, b: 0)
    events = []

    class Driver:
        def execute_cdp_cmd(self, cmd, params):
            events.append((cmd, params["type"]))

    class Slider:
        location = {"x": 10, "y": 20}
        size = {"width": 30, "height": 10}

    captcha_solver._drag_slider_cdp(Driver(), Slider(), 100)
    types = [event[1] for event in events]
    assert types[0] == "mousePressed"
    assert types[-1] == "mouseReleased"
    assert types.count("mouseMoved") >= 50


def test_solve_captcha_prefers_hybrid(monkeypatch):
    monkeypatch.setattr(hybrid, "solve_captcha_hybrid", lambda *a, **k: "hybrid-token")
    assert captcha_solver.solve_captcha(object(), "https://captcha") == "hybrid-token"


def test_solve_captcha_falls_back_to_browser(monkeypatch):
    monkeypatch.setattr(hybrid, "solve_captcha_hybrid", lambda *a, **k: None)
    monkeypatch.setattr(captcha_solver, "_solve_captcha_browser", lambda *a, **k: "browser-token")
    assert captcha_solver.solve_captcha(object(), "https://captcha") == "browser-token"


def test_solve_captcha_handles_hybrid_exception(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("hybrid broke")

    monkeypatch.setattr(hybrid, "solve_captcha_hybrid", boom)
    monkeypatch.setattr(captcha_solver, "_solve_captcha_browser", lambda *a, **k: "browser-token")
    assert captcha_solver.solve_captcha(object(), "https://captcha") == "browser-token"


def test_wait_for_x5sec_returns_cdp_cookie(monkeypatch):
    monkeypatch.setattr(hybrid.time, "sleep", lambda s: None)

    class Driver:
        current_url = "https://chat.qwen.ai/_____tmd_____/punish"

        def execute_cdp_cmd(self, cmd, params):
            return {"cookies": [{"name": "x5sec", "value": "tok", "domain": ".qwen.ai"}]}

        def get_cookies(self):
            return []

    assert hybrid._wait_for_x5sec(Driver(), timeout=1) == "tok"


def test_wait_for_x5sec_polls_until_available(monkeypatch):
    ticks = iter(range(0, 100))
    monkeypatch.setattr(hybrid.time, "time", lambda: next(ticks))
    monkeypatch.setattr(hybrid.time, "sleep", lambda s: None)
    calls = {"count": 0}

    class Driver:
        current_url = "https://chat.qwen.ai/_____tmd_____/punish"

        def execute_cdp_cmd(self, cmd, params):
            calls["count"] += 1
            if calls["count"] >= 3:
                return {"cookies": [{"name": "x5sec", "value": "late", "domain": ".qwen.ai"}]}
            return {"cookies": []}

        def get_cookies(self):
            return []

    assert hybrid._wait_for_x5sec(Driver(), timeout=10) == "late"


def test_wait_for_x5sec_timeout(monkeypatch):
    ticks = iter(range(0, 100))
    monkeypatch.setattr(hybrid.time, "time", lambda: next(ticks))
    monkeypatch.setattr(hybrid.time, "sleep", lambda s: None)

    class Driver:
        current_url = "https://chat.qwen.ai/_____tmd_____/punish"

        def execute_cdp_cmd(self, cmd, params):
            return {"cookies": []}

        def get_cookies(self):
            return []

    assert hybrid._wait_for_x5sec(Driver(), timeout=2) is None


def test_wait_for_x5sec_revisits_after_redirect(monkeypatch):
    monkeypatch.setattr(hybrid.time, "sleep", lambda s: None)
    visited = []
    calls = {"count": 0}

    class Driver:
        current_url = "https://chat.qwen.ai/"

        def execute_cdp_cmd(self, cmd, params):
            calls["count"] += 1
            if calls["count"] >= 2:
                return {"cookies": [{"name": "x5sec", "value": "tok", "domain": ".qwen.ai"}]}
            return {"cookies": []}

        def get_cookies(self):
            return []

        def get(self, url):
            visited.append(url)

    assert hybrid._wait_for_x5sec(Driver(), timeout=1) == "tok"
    assert visited == ["https://chat.qwen.ai/"]
