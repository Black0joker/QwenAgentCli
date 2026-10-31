"""Unit test: MCP must connect before the system prompt is uploaded at startup."""

from __future__ import annotations

import asyncio

import pytest

from app.app import MainApp


class OrderRecorder:
    def __init__(self):
        self.events = []


def test_startup_connects_mcp_before_applying_prompt(monkeypatch):
    """The composed prompt must already contain the catalog at first upload."""
    from app.agent import mcp_client, module

    recorder = OrderRecorder()

    class FakeManager:
        started = True

        def status(self):
            return {"tools": 1, "connected": ["s"], "errors": {}}

        def catalog(self, budget=None):
            return "- mcp__s__t {a: string} - a tool"

        def list_tools(self):
            return {"mcp__s__t": object()}

    async def fake_mcp_init(conversation):
        recorder.events.append("mcp")
        monkeypatch.setattr(mcp_client, "get_mcp_manager", lambda: FakeManager())
        monkeypatch.setattr(module, "get_mcp_manager", lambda: FakeManager(), raising=False)

    class FakeAgent:
        client = object()

        def initialize(self):
            recorder.events.append("prompt")
            # Whatever the composer sees at this instant is what gets uploaded.
            prompt = module.compose_system_prompt("1")
            recorder.prompt = prompt
            return True

    app = MainApp.__new__(MainApp)
    app.agent = FakeAgent()
    app._initialize_mcp_async = fake_mcp_init
    app._display_init_success = lambda *a, **k: None
    app._display_init_failure = lambda *a, **k: None
    app._display_init_error = lambda *a, **k: None

    asyncio.run(app._initialize_agent_async(conversation=None))

    assert recorder.events == ["mcp", "prompt"], recorder.events
    assert "mcp__s__t" in recorder.prompt
    assert module.MCP_SYSTEM_PROMPT_HEADER in recorder.prompt


def test_startup_survives_mcp_failure(monkeypatch):
    """A broken MCP config must not prevent agent initialization."""
    recorder = OrderRecorder()

    async def failing_mcp_init(conversation):
        recorder.events.append("mcp-failed")
        raise RuntimeError("boom")

    class FakeAgent:
        client = object()

        def initialize(self):
            recorder.events.append("prompt")
            return True

    class Convo:
        def __init__(self):
            self.lines = []

        def write(self, text, *a, **k):
            self.lines.append(str(text))

    convo = Convo()
    app = MainApp.__new__(MainApp)
    app.agent = FakeAgent()
    app._initialize_mcp_async = failing_mcp_init
    app._display_init_success = lambda *a, **k: None
    app._display_init_failure = lambda *a, **k: None
    app._display_init_error = lambda *a, **k: None

    asyncio.run(app._initialize_agent_async(conversation=convo))

    assert recorder.events == ["mcp-failed", "prompt"]
    assert any("MCP init skipped" in line for line in convo.lines)
