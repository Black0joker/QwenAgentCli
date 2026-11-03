"""Shared pytest fixtures for the QwenAgentCli test suite.

Every test runs isolated from the real runtime state:

* ``configData.COOKIE_FILE`` points at a temporary fake cookie file.
* ``Logger`` writes only inside the test's temporary directory.
* ``workspace.CURRENT_PATH`` is a temporary workspace, so the tool path jail
  can never touch the repository.
* Real HTTP calls are blocked unless a test explicitly replaces the call.

No test may hit chat.qwen.ai or start Chrome.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
import requests


REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


from app.agent import configData, module, parser  # noqa: E402
from app.agent import workspace as workspace_module  # noqa: E402
from app.agent.logger import Logger  # noqa: E402
from tests.helpers import BlockedSession, FakeResponse, make_jwt, write_cookies  # noqa: E402


@pytest.fixture(autouse=True)
def isolated_runtime(tmp_path, monkeypatch):
    """Point all mutable runtime state at the test's temporary directory."""
    config_dir = tmp_path / "config"
    cookie_file = config_dir / "cookies.json"
    write_cookies(
        cookie_file,
        {
            "tokens": [make_jwt()],
            "refresh_tokens": ["fake-refresh-token"],
        },
    )
    monkeypatch.setattr(configData, "COOKIE_FILE", cookie_file)

    logs_dir = tmp_path / "logs"
    monkeypatch.setattr(Logger, "LOG_FILE", logs_dir / "agent.log")
    monkeypatch.setattr(Logger, "TOOL_LOG_FILE", logs_dir / "tool_calls.log")

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    monkeypatch.setattr(workspace_module, "CURRENT_PATH", str(workspace))
    monkeypatch.setattr(workspace_module, "_CACHED_WORKSPACE_PATH", None)
    module.set_plan_mode(False)

    # Keep stream logs out of the repository if a parser test emits response.created.
    parser_base = tmp_path / "parserbase"
    parser_base.mkdir()
    monkeypatch.setattr(parser, "_BASE", parser_base)

    # MCP must never spawn real servers during tests, and must never read a
    # developer's real config/mcp.json.
    from app.agent import mcp_client

    monkeypatch.setattr(mcp_client, "MCP_CONFIG_PATH", tmp_path / "mcp.json")
    monkeypatch.setattr(mcp_client, "MCP_LOG_DIR", tmp_path / "mcp_logs")
    monkeypatch.setattr(mcp_client, "_manager", None)

    # Safety net: no accidental live HTTP through requests.Session.
    def _blocked_request(*args, **kwargs):
        raise AssertionError(f"Blocked live HTTP request: {args!r}")

    monkeypatch.setattr(requests.sessions.Session, "request", _blocked_request)

    yield {
        "tmp_path": tmp_path,
        "workspace": workspace,
        "cookie_file": cookie_file,
    }

    module.set_plan_mode(False)
    workspace_module._CACHED_WORKSPACE_PATH = None


@pytest.fixture
def workspace(isolated_runtime) -> Path:
    return isolated_runtime["workspace"]


@pytest.fixture
def cookie_file(isolated_runtime) -> Path:
    return isolated_runtime["cookie_file"]


@pytest.fixture
def fake_cookies():
    """Factory that installs a cookies dict into the fake on-disk store."""
    def _install(data: dict):
        write_cookies(configData.COOKIE_FILE, data)
        return data
    return _install


@pytest.fixture
def fake_response():
    return FakeResponse


@pytest.fixture
def sse_response():
    """Build a fake streaming response from a list of SSE payload strings."""
    def _build(payloads, status_code=200):
        lines = [f"data: {p}" if not str(p).startswith("data:") else str(p) for p in payloads]
        lines.append("data: [DONE]")
        return FakeResponse(
            status_code=status_code,
            headers={"Content-Type": "text/event-stream"},
            lines=lines,
        )
    return _build


@pytest.fixture
def block_session(monkeypatch):
    """Replace requests.Session with a network-refusing stub."""
    monkeypatch.setattr(requests, "Session", BlockedSession)
    return BlockedSession
