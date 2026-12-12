"""Unit tests for the manual captcha solver (no real browser, no network)."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest

from app.agent import captcha_solver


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


def test_find_bundled_edge_windows_layout(tmp_path, monkeypatch):
    monkeypatch.setattr(captcha_solver, "_base_dir", lambda: tmp_path)
    monkeypatch.setattr(sys, "platform", "win32")
    edge = tmp_path / "edge" / "edge-win64" / "msedge.exe"
    driver = tmp_path / "edge" / "msedgedriver.exe"
    edge.parent.mkdir(parents=True)
    edge.write_text("", encoding="utf-8")
    driver.write_text("", encoding="utf-8")
    assert captcha_solver._find_bundled_edge() == (str(edge), str(driver))


def test_find_bundled_edge_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(captcha_solver, "_base_dir", lambda: tmp_path)
    assert captcha_solver._find_bundled_edge() == (None, None)


def test_wait_for_x5sec_returns_cdp_cookie(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)

    class Driver:
        current_url = "https://chat.qwen.ai/_____tmd_____/punish"

        def execute_cdp_cmd(self, cmd, params):
            return {"cookies": [{"name": "x5sec", "value": "tok", "domain": ".qwen.ai"}]}

        def get_cookies(self):
            return []

    assert captcha_solver._wait_for_x5sec(Driver(), timeout=1) == "tok"


def test_wait_for_x5sec_polls_until_available(monkeypatch):
    ticks = iter(range(0, 100))
    monkeypatch.setattr(captcha_solver.time, "time", lambda: next(ticks))
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)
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

    assert captcha_solver._wait_for_x5sec(Driver(), timeout=10) == "late"


def test_wait_for_x5sec_timeout(monkeypatch):
    ticks = iter(range(0, 100))
    monkeypatch.setattr(captcha_solver.time, "time", lambda: next(ticks))
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)

    class Driver:
        current_url = "https://chat.qwen.ai/_____tmd_____/punish"

        def execute_cdp_cmd(self, cmd, params):
            return {"cookies": []}

        def get_cookies(self):
            return []

    assert captcha_solver._wait_for_x5sec(Driver(), timeout=2) is None


def test_wait_for_x5sec_revisits_after_redirect(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)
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

    assert captcha_solver._wait_for_x5sec(Driver(), timeout=1) == "tok"
    assert visited == ["https://chat.qwen.ai/"]


def test_solve_captcha_delegates_to_manual_browser(monkeypatch):
    calls = []
    monkeypatch.setattr(
        captcha_solver,
        "solve_captcha_manual",
        lambda session, on_progress=None, timeout=180.0: (
            calls.append((session, on_progress, timeout)) or "manual-token"
        ),
    )
    session = object()
    progress = lambda msg: None
    result = captcha_solver.solve_captcha(session, progress)
    assert result == "manual-token"
    assert calls == [(session, progress, 180.0)]


def test_solve_captcha_returns_none_when_manual_fails(monkeypatch):
    monkeypatch.setattr(captcha_solver, "solve_captcha_manual", lambda *a, **k: None)
    assert captcha_solver.solve_captcha(object()) is None


def test_solve_captcha_manual_returns_token(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)

    class Driver:
        def __init__(self):
            self.quit_called = False
            self.get_calls = []

        def get(self, url):
            self.get_calls.append(url)

        def add_cookie(self, **kwargs):
            pass

        def get_cookies(self):
            return []

        def quit(self):
            self.quit_called = True

    driver = Driver()
    monkeypatch.setattr(captcha_solver, "_create_driver", lambda headless=True: driver)
    monkeypatch.setattr(
        captcha_solver,
        "_wait_for_x5sec",
        lambda d, timeout=25.0, revisit=True, ignore_value=None: "manual-token",
    )
    progress = []

    result = captcha_solver.solve_captcha_manual(
        SimpleNamespace(cookies=[]), progress.append, timeout=5
    )

    assert result == "manual-token"
    assert driver.quit_called is True
    # Two loads: initial (to set cookies) + reload (to boot authenticated).
    assert driver.get_calls == ["https://chat.qwen.ai/", "https://chat.qwen.ai/"]
    assert any("browser" in m.lower() for m in progress)
    assert any("chat.qwen.ai is open" in m for m in progress)


def test_solve_captcha_manual_times_out(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)

    class Driver:
        def __init__(self):
            self.quit_called = False

        def get(self, url):
            pass

        def add_cookie(self, **kwargs):
            pass

        def get_cookies(self):
            return []

        def quit(self):
            self.quit_called = True

    driver = Driver()
    monkeypatch.setattr(captcha_solver, "_create_driver", lambda headless=True: driver)
    monkeypatch.setattr(
        captcha_solver,
        "_wait_for_x5sec",
        lambda d, timeout=25.0, revisit=True, ignore_value=None: None,
    )

    assert captcha_solver.solve_captcha_manual(SimpleNamespace(cookies=[]), timeout=5) is None
    assert driver.quit_called is True


class _Cookie:
    def __init__(self, name, value, domain="chat.qwen.ai", path="/"):
        self.name, self.value, self.domain, self.path = name, value, domain, path


def test_inject_session_cookies_skips_x5sec(monkeypatch):
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)
    added = []

    class Driver:
        def get(self, url):
            pass

        def add_cookie(self, cookie):
            added.append(cookie["name"])

    session = SimpleNamespace(
        cookies=[_Cookie("token", "jwt"), _Cookie("x5sec", "stale", domain=".qwen.ai")]
    )
    captcha_solver._inject_session_cookies(Driver(), session)
    assert "token" in added
    assert "x5sec" not in added


def test_wait_for_x5sec_ignores_baseline(monkeypatch):
    ticks = iter(range(0, 100))
    monkeypatch.setattr(captcha_solver.time, "time", lambda: next(ticks))
    monkeypatch.setattr(captcha_solver.time, "sleep", lambda s: None)
    calls = {"n": 0}

    class Driver:
        current_url = "https://chat.qwen.ai/"

        def execute_cdp_cmd(self, cmd, params):
            calls["n"] += 1
            if calls["n"] == 1:
                return {"cookies": [{"name": "x5sec", "value": "stale", "domain": ".qwen.ai"}]}
            return {"cookies": [{"name": "x5sec", "value": "fresh", "domain": ".qwen.ai"}]}

        def get_cookies(self):
            return []

    assert (
        captcha_solver._wait_for_x5sec(Driver(), timeout=10, ignore_value="stale")
        == "fresh"
    )
