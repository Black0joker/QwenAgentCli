"""Integration tests for the Textual ``MainApp`` UI flows.

Every test runs the real ``MainApp`` in a headless Textual pilot. The
``AgentWrapper`` is replaced with an in-memory fake so no client is created,
no cookies are read, and no network/browser code runs.
"""

from __future__ import annotations

import json
import time
from types import SimpleNamespace

import pytest

from app import app as app_module
from app.agent import module
from app.command_defs import AVAILABLE_MODELS


class FakeAgentWrapper:
    """In-memory stand-in for ``AgentWrapper`` used by ``MainApp``."""

    default_cookies = {"token": "fake"}
    instances: list["FakeAgentWrapper"] = []

    def __init__(self, app, response_timeout=300):
        self.app = app
        self.client = SimpleNamespace(
            _cookies=dict(self.default_cookies),
            create_chat=lambda: "chat-new",
        )
        self.session_id = None
        self.parent_message_id = None
        self.previous_message_id = None
        self.total_tokens = 0
        self.system_prompt = None
        self.system_prompt_choice = "1"
        self.pending_files = []
        self.allowed_tools_session = {"read_file", "list_directory", "todos"}
        self.mode = "thinking"
        self.permission_mode = "auto"
        self.model = "qwen4-max"
        self.running = False
        self.auto_finish = True
        self.callbacks = {}
        self.initialize_calls = 0
        self.run_calls = []
        self.permissions = []
        self.responses = []
        self.attached = []
        self.cancelled = 0
        FakeAgentWrapper.instances.append(self)

    def register_callbacks(self, callbacks):
        self.callbacks = dict(callbacks)

    def initialize(self):
        self.initialize_calls += 1
        return True

    def run(self, prompt):
        if self.running:
            return
        self.run_calls.append(prompt)
        self.running = True
        if self.auto_finish:
            self.finish()

    def finish(self, message=""):
        self.running = False
        callback = self.callbacks.get("on_finish")
        if callback is not None:
            callback(message)

    def toggle_mode(self):
        self.mode = "normal" if self.mode == "thinking" else "thinking"
        return self.mode

    def update_model(self, model):
        self.model = model

    def provide_tool_permission(self, value):
        self.permissions.append(value)

    def provide_response(self, text):
        self.responses.append(text)

    def attach_file(self, file_path):
        file_obj = {
            "name": file_path.replace("\\", "/").rsplit("/", 1)[-1],
            "size": 3,
            "url": "https://example.invalid/file",
        }
        self.attached.append(file_path)
        self.pending_files.append(file_obj)
        return file_obj

    def clear_pending_files(self):
        self.pending_files.clear()

    def cancel(self):
        self.cancelled += 1
        self.running = False


@pytest.fixture
def fake_agent(monkeypatch, workspace):
    """Patch MainApp's AgentWrapper and keep the app hermetic."""
    FakeAgentWrapper.default_cookies = {"token": "fake"}
    FakeAgentWrapper.instances.clear()

    # Avoid spawning git from AppState.set_workspace.
    monkeypatch.setattr("app.state.app_state.detect_git_branch", lambda path: None)
    # Match the UI workspace to the tool jail root so @-mentions resolve.
    monkeypatch.setattr(app_module.os, "getcwd", lambda: str(workspace))
    # Writing the terminal title pokes the Windows console API.
    monkeypatch.setattr(
        app_module.MainApp, "_set_terminal_title", staticmethod(lambda title: None)
    )
    monkeypatch.setattr(app_module, "AgentWrapper", FakeAgentWrapper)
    return FakeAgentWrapper


def make_app():
    return app_module.MainApp()


async def wait_ready(pilot, timeout=5.0):
    """Wait until startup finished and the input box is enabled."""
    app = pilot.app
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        input_box = app.query_one("#input_box")
        if app.agent is not None and not input_box.disabled:
            return
        await pilot.pause(0.01)
    raise AssertionError("MainApp did not become ready")


async def wait_until(pilot, predicate, timeout=5.0):
    """Wait for an asynchronous UI worker to satisfy ``predicate``."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await pilot.pause(0.01)
    raise AssertionError("condition was not met before timeout")


async def send_text(pilot, text):
    """Type ``text`` into the input box and press Enter."""
    input_box = pilot.app.query_one("#input_box")
    input_box.focus()
    input_box.text = text
    await pilot.pause()
    await pilot.press("enter")
    await pilot.pause()


def conversation_text(app):
    conversation = app.query_one("#conversation")
    return "\n".join(str(static.render()) for static in conversation.query("Static"))


async def test_startup_reports_ready_and_welcome(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        assert isinstance(app.agent, FakeAgentWrapper)
        assert app.agent.initialize_calls == 1
        assert not app.query_one("#input_box").disabled
        assert str(app.query_one("#status").render()) == "Ready"
        text = conversation_text(app)
        assert "Welcome to the terminal UI!" in text
        assert "Available commands:" in text
        assert "/clear" in text


async def test_help_command_lists_commands(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "/help")

        text = conversation_text(app)
        assert "Available commands:" in text
        assert "/model" in text
        assert "/plan" in text
        assert not app.query_one("#input_box").disabled


async def test_clear_command_removes_conversation(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        conversation = app.query_one("#conversation")
        assert list(conversation.children)

        await send_text(pilot, "/clear")
        await wait_until(pilot, lambda: not list(conversation.children))

        assert list(conversation.children) == []
        assert str(app.query_one("#status").render()) == "Ready"


async def test_unknown_command_reports_error(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "/does_not_exist")

        assert "Unknown command: /does_not_exist" in conversation_text(app)
        assert str(app.query_one("#status").render()) == "Ready"


async def test_model_command_cycles_and_sets_explicit_model(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        start = app.state.model
        expected = AVAILABLE_MODELS[(AVAILABLE_MODELS.index(start) + 1) % len(AVAILABLE_MODELS)]

        await send_text(pilot, "/model")

        assert app.state.model == expected
        assert app.agent.model == expected
        assert f"Model changed to: {expected}" in conversation_text(app)

        explicit = AVAILABLE_MODELS[-1]
        await send_text(pilot, f"/model {explicit}")

        assert app.state.model == explicit
        assert app.agent.model == explicit


async def test_model_command_rejects_unknown_model(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        before = app.state.model

        await send_text(pilot, "/model not-a-real-model")

        assert app.state.model == before
        assert app.agent.model == before
        assert "Unknown model 'not-a-real-model'" in conversation_text(app)


async def test_model_fallback_callback_updates_notice_state_and_footer(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        app._on_model_fallback(
            {
                "from": "qwen4-max",
                "to": "qwen3.8-max",
                "reset_at": "2026-12-13 07:05",
            }
        )
        await pilot.pause()

        assert app.state.model == "qwen3.8-max"
        footer_text = str(app.query_one("#footer").render())
        assert "Model:[/dim] qwen3.8-max" in footer_text
        text = conversation_text(app)
        assert "Daily limit reached for qwen4-max" in text
        assert "Automatically switching to qwen3.8-max" in text
        assert "resets around 2026-12-13 07:05" in text


async def test_reasoning_stream_renders_a_block(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        app._on_reasoning_start(None)
        for char in "Planning the search.":
            app._on_reasoning_chunk(char)
        app._on_reasoning_end(None)
        await pilot.pause()

        text = conversation_text(app)
        assert "Reasoning" in text
        assert "Planning the search." in text
        assert app._reasoning_widget is None

        # Complete-value fallback renders the same way.
        app._on_reasoning_full("Recovered reasoning")
        await pilot.pause()
        assert "Recovered reasoning" in conversation_text(app)


async def test_reasoning_toggle_hides_and_shows_blocks(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "/reasoning off")
        assert app.state.show_reasoning is False

        app._on_reasoning_start(None)
        app._on_reasoning_chunk("hidden reasoning")
        app._on_reasoning_end(None)
        await pilot.pause()
        assert "hidden reasoning" not in conversation_text(app)

        await send_text(pilot, "/reasoning on")
        assert app.state.show_reasoning is True

        app._on_reasoning_start(None)
        app._on_reasoning_chunk("visible reasoning")
        app._on_reasoning_end(None)
        await pilot.pause()
        assert "visible reasoning" in conversation_text(app)


async def test_reasoning_toggle_rejects_unknown_value(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        assert app.state.show_reasoning is True

        await send_text(pilot, "/reasoning maybe")

        assert app.state.show_reasoning is True
        assert "Usage: /reasoning" in conversation_text(app)


def _stored_chat_messages(reasoning, description="Workspace listed."):
    reply = json.dumps(
        {
            "status": "running",
            "reasoning": reasoning,
            "actions": [
                {"id": "a1", "tool": "list_directory", "arguments": {"path": "."}},
                {
                    "id": "a2",
                    "tool": "user_response",
                    "arguments": {"description": description},
                },
            ],
        }
    )
    return [
        {"role": "user", "content": "inspect the repo"},
        {
            "role": "assistant",
            "content_list": [{"phase": "answer", "content": reply}],
        },
    ]


async def test_chat_replay_renders_stored_reasoning_before_actions(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        app._display_change_chat_result(
            app.query_one("#conversation"),
            "chat-1",
            "parent-1",
            _stored_chat_messages("I should list the workspace first."),
        )
        await pilot.pause()

        text = conversation_text(app)
        assert "Reasoning" in text
        assert "I should list the workspace first." in text
        assert "Workspace listed." in text
        assert text.index("I should list the workspace first.") < text.index(
            "Workspace listed."
        )


async def test_chat_replay_respects_reasoning_toggle(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        app.state.set_show_reasoning(False)

        app._display_change_chat_result(
            app.query_one("#conversation"),
            "chat-1",
            "parent-1",
            _stored_chat_messages("This must not be replayed."),
        )
        await pilot.pause()

        text = conversation_text(app)
        assert "This must not be replayed." not in text
        assert "Workspace listed." in text


async def test_plan_command_and_tab_toggle(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        assert module.is_plan_mode() is False

        await send_text(pilot, "/plan")

        assert module.is_plan_mode() is True
        assert "Plan mode: ON." in conversation_text(app)

        await pilot.press("tab")
        await pilot.pause()

        assert module.is_plan_mode() is False
        assert "Plan mode: OFF." in conversation_text(app)


async def test_ctrl_t_toggles_agent_mode(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await pilot.press("ctrl+t")
        await pilot.pause()

        assert app.agent.mode == "normal"
        assert "Mode toggled to: 'normal'" in conversation_text(app)


async def test_ctrl_q_toggles_permission_mode(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        assert app.agent.permission_mode == "auto"

        await pilot.press("ctrl+q")
        await pilot.pause()

        assert app.agent.permission_mode == "read-only"

        await pilot.press("ctrl+q")
        await pilot.pause()

        assert app.agent.permission_mode == "auto"


async def test_token_required_command_warns_without_token(fake_agent):
    fake_agent.default_cookies = {}
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        assert app.agent.client._cookies == {}

        await send_text(pilot, "/chats")

        assert "Warning: There is no token." in conversation_text(app)
        assert str(app.query_one("#status").render()) == "Ready"


async def test_normal_prompt_starts_agent(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "hello world")

        assert app.agent.run_calls == ["hello world"]
        assert "> hello world" in conversation_text(app)
        assert str(app.query_one("#status").render()) == "Ready"
        assert not app.query_one("#input_box").disabled


async def test_start_agent_refuses_while_running(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        app.agent.auto_finish = False
        app.agent.running = True

        await send_text(pilot, "second prompt")

        assert app.agent.run_calls == []
        assert "Agent is already running." in conversation_text(app)
        app.agent.running = False


async def test_init_command_starts_bootstrap_run(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "/init")

        assert app.agent.run_calls == [app.INIT_BOOTSTRAP_PROMPT]
        assert "Analyzing workspace to build QWEN.md..." in conversation_text(app)


async def test_questions_widget_answers_start_new_run(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        payload = {
            "tool": "ask_questions",
            "arguments": {
                "questions": [
                    {"question": "First question?", "options": ["alpha", "beta"]},
                    {"question": "Second question?", "options": ["gamma", "delta"]},
                ]
            },
        }

        app._on_questions(payload)
        await pilot.pause()

        widget = app.query_one("#questions")
        assert widget.has_class("visible")
        assert app.waiting_for_questions is True
        assert app.query_one("#input_box").disabled is True

        await pilot.press("1")
        await pilot.pause()
        await pilot.press("2")
        await pilot.pause()

        assert not widget.has_class("visible")
        assert app.waiting_for_questions is False
        assert len(app.agent.run_calls) == 1
        prompt = app.agent.run_calls[0]
        assert prompt.startswith("User answers:")
        assert "First question?" in prompt
        assert "Answer: alpha" in prompt
        assert "Second question?" in prompt
        assert "Answer: delta" in prompt
        assert "Continue the previous task using these answers." in prompt
        assert app.query_one("#input_box").disabled is False


async def test_questions_widget_escape_cancels(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        app._on_questions(
            {
                "tool": "ask_questions",
                "arguments": {
                    "questions": [{"question": "Proceed?", "options": ["yes", "no"]}]
                },
            }
        )
        await pilot.pause()
        widget = app.query_one("#questions")
        assert widget.has_class("visible")

        await pilot.press("escape")
        await pilot.pause()

        assert not widget.has_class("visible")
        assert app.waiting_for_questions is False
        assert app.agent.run_calls == []
        assert "Question answering canceled by user" in conversation_text(app)
        assert str(app.query_one("#status").render()) == "Ready"


async def test_tool_permission_selection_is_forwarded(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        app._on_tool_permission(
            {"tool": "write_file", "arguments": {"path": "a.txt", "content": "x"}}
        )
        await pilot.pause()

        widget = app.query_one("#tool_permission")
        assert widget.has_class("visible")
        assert app.waiting_for_tool_permission is True
        assert app.query_one("#input_box").disabled is True

        await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause()

        assert app.agent.permissions == ["allow_session"]
        assert not widget.has_class("visible")
        assert app.waiting_for_tool_permission is False


async def test_tab_plan_refused_while_running(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        app.agent.auto_finish = False
        app.agent.running = True
        assert module.is_plan_mode() is False

        await pilot.press("tab")
        await pilot.pause()

        assert module.is_plan_mode() is False
        assert "Agent is currently running. Please wait." in conversation_text(app)
        app.agent.running = False


async def test_at_mention_suggestion_and_expansion(fake_agent, workspace):
    (workspace / "note.txt").write_text("remember the milk", encoding="utf-8")
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        input_box = app.query_one("#input_box")
        input_box.focus()
        input_box.text = "@note"
        await pilot.pause()

        suggestions = app.query_one("#suggestions")
        await wait_until(pilot, lambda: suggestions.is_visible)
        assert suggestions.get_selected_value() == "note.txt"

        await pilot.press("enter")
        await pilot.pause()

        assert input_box.text == "@note.txt "
        assert app.agent.run_calls == []

        input_box.text = "@note.txt what is in this file?"
        await pilot.pause()
        await pilot.press("enter")
        await pilot.pause()

        assert len(app.agent.run_calls) == 1
        prompt = app.agent.run_calls[0]
        assert "Read files :" in prompt
        assert "remember the milk" in prompt
        assert "the user prompt :" in prompt
        assert "what is in this file?" in prompt
        assert "Attached 1 file(s): note.txt" in conversation_text(app)


async def test_quoted_image_drop_attaches_file(fake_agent, workspace):
    (workspace / "pic.png").write_bytes(b"png")
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        input_box = app.query_one("#input_box")
        input_box.focus()

        input_box.text = '"pic.png"'
        await wait_until(
            pilot, lambda: "Image attached: pic.png" in conversation_text(app)
        )

        assert input_box.text == ""
        assert app.agent.attached == [str(workspace / "pic.png")]
        assert str(app.query_one("#status").render()) == "Ready"


async def test_attach_command_uploads_workspace_image(fake_agent, workspace):
    (workspace / "photo.jpg").write_bytes(b"jpg")
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "/attach photo.jpg")
        await wait_until(
            pilot, lambda: "Image attached: photo.jpg" in conversation_text(app)
        )

        assert app.agent.attached == [str(workspace / "photo.jpg")]
        assert str(app.query_one("#status").render()) == "Ready"


async def test_mode_command_toggles_agent_mode(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "/mode")

        assert app.agent.mode == "normal"
        assert "Mode changed to: 'normal'." in conversation_text(app)


async def test_permission_command_toggles_permission_mode(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "/permission")

        assert app.agent.permission_mode == "read-only"
        assert (
            "Permission mode changed from 'auto' to 'read-only'"
            in conversation_text(app)
        )


async def test_settings_and_tokens_commands(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)

        await send_text(pilot, "/settings")
        assert "No settings configured." in conversation_text(app)

        await send_text(pilot, "/tokens")
        assert "Available tokens: 1" in conversation_text(app)


async def test_attachments_and_clear_attachments_commands(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        app.agent.pending_files = [{"name": "a.png", "size": 10}]

        await send_text(pilot, "/attachments")
        text = conversation_text(app)
        assert "1 pending attachment(s):" in text
        assert "a.png" in text

        await send_text(pilot, "/clear_attachments")
        assert "Cleared 1 pending attachment(s)." in conversation_text(app)
        assert app.agent.pending_files == []


async def test_new_command_creates_chat_and_clears_conversation(fake_agent):
    app = make_app()
    async with app.run_test() as pilot:
        await wait_ready(pilot)
        conversation = app.query_one("#conversation")

        await send_text(pilot, "/new")
        await wait_until(
            pilot, lambda: "New chat created: chat-new" in conversation_text(app)
        )

        assert app.agent.session_id == "chat-new"
        assert app.agent.parent_message_id is None
        assert app.agent.total_tokens == 0
        assert str(app.query_one("#status").render()) == "Ready"
        # /new clears the transcript before writing the result line.
        await wait_until(
            pilot,
            lambda: [
                str(static.render()) for static in conversation.query("Static")
            ]
            == ["New chat created: chat-new"],
        )
