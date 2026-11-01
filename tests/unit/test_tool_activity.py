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
# Parser: unclosed action objects (model omits a closing brace)
# ---------------------------------------------------------------------------

def _actions_with_progress(body, chunk=8):
    """Return [(tool, percent_of_stream_consumed)] for each emitted action."""

    class Counting:
        def __init__(self, text):
            self.text = text
            self.consumed = 0

        def __iter__(self):
            for i in range(0, len(self.text), chunk):
                piece = self.text[i:i + chunk]
                self.consumed += len(piece)
                yield {"type": "answer_chunk", "value": piece}

    events = Counting(body)
    found = []
    for event in parse_answer(events):
        if event["type"] == "action":
            tool = event["value"].get("tool")
            found.append((tool, round(100 * events.consumed / len(body))))
    return found


def test_unclosed_action_is_emitted_before_next_actions_arguments_finish():
    """Regression: the model sometimes omits an action's closing brace.

    The action was then swallowed until the end-of-stream fallback, so its tool
    call (e.g. read_file) never ran until the *next* action's whole argument
    payload (e.g. a multi-KB code_interpreter script) had finished streaming.
    """
    big_code = "x = 1\\n" * 200
    body = (
        '{"status": "running", "actions": ['
        # NOTE: no closing "}" for this action, matching the production stream.
        '{"id": "1", "tool": "read_file", "arguments": {"path": "a.py"},'
        '{"id": "2", "tool": "code_interpreter", "arguments": {"code": "'
        + big_code + '"}}]}'
    )
    actions = _actions_with_progress(body)
    assert [t for t, _ in actions] == ["read_file", "code_interpreter"]
    progress = dict(actions)
    # read_file must be dispatched early, not at the very end of the stream.
    assert progress["read_file"] < 20, f"read_file emitted at {progress['read_file']}%"


def test_unclosed_action_still_emits_every_action():
    body = (
        '{"status": "running", "actions": ['
        '{"id": "1", "tool": "read_file", "arguments": {"path": "a"},'
        '{"id": "2", "tool": "list_directory", "arguments": {"path": "."},'
        '{"id": "3", "tool": "grep_search", "arguments": {"pattern": "z"}}]}'
    )
    actions = [t for t, _ in _actions_with_progress(body)]
    assert actions == ["read_file", "list_directory", "grep_search"]


def test_well_formed_actions_are_unaffected_by_salvage():
    body = (
        '{"status": "running", "actions": ['
        '{"id": "1", "tool": "read_file", "arguments": {"path": "a.py"}},'
        '{"id": "2", "tool": "list_directory", "arguments": {"path": "."}}]}'
    )
    actions = [t for t, _ in _actions_with_progress(body)]
    assert actions == ["read_file", "list_directory"]


def test_nested_objects_are_not_mistaken_for_a_new_action():
    """A nested object after a comma must not trigger salvage."""
    body = (
        '{"status": "running", "actions": ['
        '{"id": "1", "tool": "write_file", "arguments": '
        '{"path": "a.json", "content": "{\\"a\\": 1}", "opts": {"x": [{"y": 2}]}}},'
        '{"id": "2", "tool": "read_file", "arguments": {"path": "b.py"}}]}'
    )
    actions = [t for t, _ in _actions_with_progress(body)]
    assert actions == ["write_file", "read_file"]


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


# ---------------------------------------------------------------------------
# Transient activity line: single instance
# ---------------------------------------------------------------------------

def test_activity_line_is_reused_instead_of_duplicated():
    """Regression: remove() is deferred while mount() is immediate, so an
    intent->start transition briefly showed two activity lines."""
    import asyncio

    from app.app import MainApp

    async def scenario():
        app = MainApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            convo = app.query_one("#conversation")

            app._on_tool_intent({"tool": "read_file"})
            app._on_agent_tool_start(
                {"tool": "read_file", "arguments": {"path": "app/app.py"}}
            )
            # No pause between them: the transition must not stack two lines.
            activity = [
                w for w in convo.children
                if "tool-activity" in getattr(w, "classes", set())
            ]
            await pilot.pause()
            activity_after = [
                w for w in convo.children
                if "tool-activity" in getattr(w, "classes", set())
            ]
            return len(activity), len(activity_after), len(activity_after[0].render().plain) if activity_after else 0

    before, after, _ = asyncio.run(scenario())
    assert before <= 1, f"{before} activity lines mounted during the transition"
    assert after == 1, f"expected exactly one activity line, got {after}"
