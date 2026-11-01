"""Tests for the transient tool-activity indicator (option A)."""

from __future__ import annotations

import pytest

from app.agent.parser import parse_answer
from app.agent_wrapper import WRAPPER_INTERCEPTED_TOOLS


class ChunkedEvents:
    """Feed a response body in small chunks, like a real SSE stream."""

    def __init__(self, text, chunk=5):
        self.text = text
        self.chunk = chunk

    def __iter__(self):
        for i in range(0, len(self.text), self.chunk):
            yield {"type": "answer_chunk", "value": self.text[i:i + self.chunk]}


def events_for(body):
    return list(parse_answer(ChunkedEvents(body)))


# ---------------------------------------------------------------------------
# Parser: tool_intent
# ---------------------------------------------------------------------------

def test_tool_intent_fires_before_action_completes():
    body = (
        '{"status": "running", "actions": ['
        '{"id": "1", "tool": "read_file", "arguments": {"path": "a.py"}}]}'
    )
    kinds = [e["type"] for e in events_for(body)]
    assert "tool_intent" in kinds
    assert kinds.index("tool_intent") < kinds.index("action")


def test_tool_intent_carries_tool_name():
    body = (
        '{"status": "running", "actions": ['
        '{"id": "1", "tool": "grep_search", "arguments": {"pattern": "x"}}]}'
    )
    intents = [e["value"] for e in events_for(body) if e["type"] == "tool_intent"]
    assert intents == ["grep_search"]


def test_nested_tool_key_does_not_fire_spurious_intent():
    """An argument literally named 'tool' must not emit a second intent."""
    body = (
        '{"status": "running", "actions": ['
        '{"id": "1", "tool": "write_file", "arguments": {"path": "a.json", '
        '"content": "{\\"tool\\": \\"evil\\"}"}}]}'
    )
    intents = [e["value"] for e in events_for(body) if e["type"] == "tool_intent"]
    assert intents == ["write_file"]


def test_multiple_actions_yield_one_intent_each_in_order():
    body = (
        '{"status": "running", "actions": ['
        '{"id": "1", "tool": "read_file", "arguments": {"path": "a"}},'
        '{"id": "2", "tool": "list_directory", "arguments": {"path": "."}}]}'
    )
    intents = [e["value"] for e in events_for(body) if e["type"] == "tool_intent"]
    assert intents == ["read_file", "list_directory"]


def test_tool_intent_fires_for_mcp_tools():
    body = (
        '{"status": "running", "actions": ['
        '{"id": "1", "tool": "mcp__stitch__list_projects", "arguments": {}}]}'
    )
    intents = [e["value"] for e in events_for(body) if e["type"] == "tool_intent"]
    assert intents == ["mcp__stitch__list_projects"]


def test_no_intent_for_status_only_response():
    body = '{"status": "finished", "actions": [{"id": "1", "tool": "user_response", "arguments": {"description": "hi"}}]}'
    intents = [e["value"] for e in events_for(body) if e["type"] == "tool_intent"]
    # user_response still produces an intent; the wrapper suppresses its card.
    assert intents == ["user_response"]


# ---------------------------------------------------------------------------
# Wrapper interception list
# ---------------------------------------------------------------------------

def test_intercepted_tools_are_the_non_executing_ones():
    """Only tools that never reach on_tool_start belong in this list."""
    assert "user_response" in WRAPPER_INTERCEPTED_TOOLS
    assert "ask_questions" in WRAPPER_INTERCEPTED_TOOLS
    # todos DOES emit on_tool_start, so it must not be treated as intercepted.
    assert "todos" not in WRAPPER_INTERCEPTED_TOOLS


# ---------------------------------------------------------------------------
# App: verb map
# ---------------------------------------------------------------------------

@pytest.fixture
def app_stub():
    from app.app import MainApp

    class Stub:
        TOOL_ACTIVITY_VERBS = MainApp.TOOL_ACTIVITY_VERBS
        _tool_activity_text = MainApp._tool_activity_text

    return Stub()


@pytest.mark.parametrize(
    "tool,expected",
    [
        ("read_file", "Reading file"),
        ("write_file", "Writing file"),
        ("replace", "Editing file"),
        ("run_shell_command", "Running command"),
        ("code_interpreter", "Running code"),
        ("grep_search", "Searching file contents"),
        ("glob", "Searching files"),
        ("list_directory", "Listing directory"),
        ("web_fetch", "Fetching URL"),
        ("google_web_search", "Searching the web"),
    ],
)
def test_activity_text_for_builtin_tools(app_stub, tool, expected):
    assert app_stub._tool_activity_text(tool) == expected


def test_activity_text_for_mcp_shows_server(app_stub):
    assert app_stub._tool_activity_text("mcp__stitch__create_project") == "Calling stitch"


def test_activity_text_falls_back_for_unknown_tool(app_stub):
    assert app_stub._tool_activity_text("some_future_tool") == "Running some_future_tool"


def test_activity_text_handles_empty(app_stub):
    assert app_stub._tool_activity_text("") == "Working"


def test_every_expected_tool_has_a_verb(app_stub):
    """Every built-in tool the model can call should read nicely."""
    from app.agent.module import EXPECTED_TOOLS

    missing = [
        t["tool"]
        for t in EXPECTED_TOOLS
        if t["tool"] not in app_stub.TOOL_ACTIVITY_VERBS
    ]
    assert missing == [], f"tools without an activity verb: {missing}"


# ---------------------------------------------------------------------------
# Result card composition
# ---------------------------------------------------------------------------

def test_detail_sections_not_duplicated_on_the_card():
    """Regression: write_tool_running(detail=...) + finalize_tool(detail=...)
    rendered every section twice."""
    import asyncio

    from textual.widgets import Collapsible

    from app.app import MainApp

    async def scenario():
        app = MainApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            app._on_agent_tool({
                "tool": "mcp__stitch__list_projects",
                "arguments": {"filter": ""},
                "status": "success",
                "result": {"structured": {"projects": []}},
            })
            await pilot.pause()
            convo = app.query_one("#conversation")
            cards = [
                w for w in convo.children
                if "tool-message" in getattr(w, "classes", set())
            ]
            assert len(cards) == 1, f"expected one card, got {len(cards)}"
            return [c.title for c in cards[0].query(Collapsible)]

    titles = asyncio.run(scenario())
    assert titles == ["arguments", "response"], f"duplicated sections: {titles}"
