"""Integration tests for the reusable Textual widgets and the chats screen."""

from __future__ import annotations

import os
from types import SimpleNamespace

from textual.app import App, ComposeResult
from textual.widgets import ListItem

from app.command_defs import Command
from app.agent import module
from app.screens.chats import ChatsScreen
from app.widgets.conversation import ConversationView
from app.widgets.footer import CustomFooter
from app.widgets.header import CustomHeader
from app.widgets.input_box import InputBox
from app.widgets.logo import Logo
from app.widgets.status import StatusBar
from app.widgets.suggestions import FileListItem, SuggestionsList


class InputHost(App):
    """Host with an input box and suggestion list (the MainApp essentials)."""

    def __init__(self, workspace):
        super().__init__()
        self.state = SimpleNamespace(workspace=str(workspace))
        self.sent = []
        self.events = []

    def compose(self) -> ComposeResult:
        yield SuggestionsList(id="suggestions")
        yield InputBox(id="input_box")

    def command_requires_arguments(self, cmd_name: str) -> bool:
        return False

    def on_input_box_message_sent(self, message: InputBox.MessageSent) -> None:
        self.sent.append(message.text)

    def on_input_box_toggle_plan_requested(self, message) -> None:
        self.events.append("toggle_plan")

    def on_input_box_attach_requested(self, message) -> None:
        self.events.append(("attach", message.path))

    def on_suggestions_list_selected(self, message) -> None:
        self.events.append(("selected", message.value))


class ChromeHost(App):
    """Host for the status/header/logo/conversation chrome."""

    def __init__(self):
        super().__init__()
        self.is_canceling = False

    def compose(self) -> ComposeResult:
        yield StatusBar(id="status")
        yield CustomHeader(id="header")
        yield Logo(id="logo")
        yield ConversationView(id="conversation")


class FooterHost(App):
    """Host exposing optional ``state``/``agent`` for footer rendering."""

    def __init__(self, state=None, agent=None):
        super().__init__()
        if state is not None:
            self.state = state
        if agent is not None:
            self.agent = agent

    def compose(self) -> ComposeResult:
        yield CustomFooter(id="footer")


class ChatsHost(App):
    """Host that opens ChatsScreen and records its dismiss result."""

    def __init__(self, chats, active_id=None):
        super().__init__()
        self.chats = chats
        self.active_id = active_id
        self.result = "unset"
        self.deleted = []

    def on_mount(self) -> None:
        self.push_screen(ChatsScreen(self.chats, self.active_id), self._dismissed)

    def _dismissed(self, result):
        self.result = result

    def on_chats_screen_delete_requested(self, message) -> None:
        self.deleted.append(message.chat_id)


async def wait_until(pilot, predicate, timeout=3.0):
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        await pilot.pause(0.01)
    raise AssertionError("condition was not met before timeout")


async def test_suggestions_navigate_and_select_commands(tmp_path):
    app = InputHost(tmp_path)
    async with app.run_test() as pilot:
        suggestions = app.query_one("#suggestions", SuggestionsList)
        commands = [
            Command("/help", "Show help"),
            Command("/clear", "Clear conversation"),
        ]
        suggestions.update_items(commands)
        await wait_until(pilot, lambda: suggestions.is_visible)

        assert suggestions.get_selected_value() == "/help"
        suggestions.move_down()
        assert suggestions.get_selected_value() == "/clear"
        suggestions.move_down()  # wraps
        assert suggestions.get_selected_value() == "/help"
        suggestions.move_up()  # wraps backwards
        assert suggestions.get_selected_value() == "/clear"

        suggestions.select_current()
        await pilot.pause()
        assert ("selected", "/clear") in app.events

        suggestions.hide()
        assert not suggestions.is_visible


async def test_suggestions_render_files_and_handle_empty(tmp_path):
    app = InputHost(tmp_path)
    async with app.run_test() as pilot:
        suggestions = app.query_one("#suggestions", SuggestionsList)
        suggestions.update_items(
            [
                {"name": "a.py", "is_dir": False},
                {"name": "pkg", "is_dir": True},
            ]
        )
        await wait_until(pilot, lambda: suggestions.is_visible)

        assert isinstance(suggestions.children[0], FileListItem)
        assert "a.py" in str(suggestions.children[0].query_one("Static").render())
        assert suggestions.get_selected_value() == "a.py"
        suggestions.move_down()
        assert suggestions.get_selected_value() == "pkg"

        suggestions.update_items([])
        assert not suggestions.is_visible
        assert suggestions.get_selected_value() is None


async def test_input_box_sends_text_on_enter(tmp_path):
    app = InputHost(tmp_path)
    async with app.run_test() as pilot:
        input_box = app.query_one("#input_box", InputBox)
        input_box.focus()
        input_box.text = "hello"
        await pilot.pause()

        await pilot.press("enter")
        await pilot.pause()

        assert app.sent == ["hello"]
        assert input_box.text == ""


async def test_input_box_mention_suggestion_is_applied(tmp_path):
    (tmp_path / "note.txt").write_text("body", encoding="utf-8")
    app = InputHost(tmp_path)
    async with app.run_test() as pilot:
        input_box = app.query_one("#input_box", InputBox)
        suggestions = app.query_one("#suggestions", SuggestionsList)
        input_box.focus()
        input_box.text = "@note"
        await wait_until(pilot, lambda: suggestions.is_visible)

        assert suggestions.get_selected_value() == "note.txt"
        await pilot.press("enter")
        await pilot.pause()

        assert input_box.text == "@note.txt "
        assert app.sent == []


async def test_input_box_recursive_mention_finds_nested_file(tmp_path):
    nested = tmp_path / "pkg"
    nested.mkdir()
    (nested / "deep.py").write_text("x = 1", encoding="utf-8")
    app = InputHost(tmp_path)
    async with app.run_test() as pilot:
        input_box = app.query_one("#input_box", InputBox)
        suggestions = app.query_one("#suggestions", SuggestionsList)
        input_box.focus()
        input_box.text = "@deep"
        await wait_until(pilot, lambda: suggestions.is_visible)

        expected = os.path.join("pkg", "deep.py")
        assert suggestions.get_selected_value() == expected
        await pilot.press("enter")
        await pilot.pause()
        assert expected in input_box.text
        assert app.sent == []


async def test_input_box_escape_closes_suggestions(tmp_path):
    (tmp_path / "note.txt").write_text("body", encoding="utf-8")
    app = InputHost(tmp_path)
    async with app.run_test() as pilot:
        input_box = app.query_one("#input_box", InputBox)
        suggestions = app.query_one("#suggestions", SuggestionsList)
        input_box.focus()
        input_box.text = "@note"
        await wait_until(pilot, lambda: suggestions.is_visible)

        await pilot.press("escape")
        await pilot.pause()

        assert not suggestions.is_visible
        assert input_box.text == "@note"


async def test_input_box_tab_posts_plan_toggle(tmp_path):
    app = InputHost(tmp_path)
    async with app.run_test() as pilot:
        app.query_one("#input_box", InputBox).focus()

        await pilot.press("tab")
        await pilot.pause()

        assert "toggle_plan" in app.events


async def test_input_box_quoted_image_posts_attach(tmp_path):
    image = tmp_path / "pic.png"
    image.write_bytes(b"png")
    app = InputHost(tmp_path)
    async with app.run_test() as pilot:
        input_box = app.query_one("#input_box", InputBox)
        input_box.focus()

        input_box.text = '"pic.png"'
        await wait_until(pilot, lambda: bool(app.events))

        assert input_box.text == ""
        assert app.events == [("attach", str(image))]


async def test_status_bar_states_tokens_and_timers():
    app = ChromeHost()
    async with app.run_test() as pilot:
        status = app.query_one("#status", StatusBar)
        await pilot.pause()

        assert status.status_text == "Ready"
        assert str(status.render()) == "Ready"

        status.set_status("Thinking...")
        assert status.spinner_active is True
        assert status.timer is not None
        assert "Thinking..." in str(status.render())

        status.set_tokens(1234)
        assert "1,234 tokens" in str(status.render())
        status.clear_tokens()
        assert "tokens" not in str(status.render())

        status.start_elapsed_timer("Loading...")
        assert status.elapsed_active is True
        assert status.elapsed_seconds == 1
        status._update_elapsed()
        assert status.elapsed_seconds == 2
        assert "(2s)" in str(status.render())

        status.update_status_text("Loading files...")
        assert status.status_text == "Loading files..."

        status.set_status("Ready")
        assert status.elapsed_active is False
        assert status.elapsed_seconds == 0
        assert status.spinner_active is False
        assert str(status.render()) == "Ready"


async def test_status_bar_ignores_updates_while_canceling():
    app = ChromeHost()
    async with app.run_test() as pilot:
        status = app.query_one("#status", StatusBar)
        await pilot.pause()
        app.is_canceling = True

        status.set_status("Thinking...")
        assert status.status_text == "Ready"

        status.start_elapsed_timer("Loading...")
        assert status.elapsed_active is False

        status.update_status_text("Hidden update")
        assert status.status_text == "Ready"

        status.set_status("Ready")
        assert status.status_text == "Ready"


async def test_header_reads_status_and_logo_renders():
    app = ChromeHost()
    async with app.run_test() as pilot:
        status = app.query_one("#status", StatusBar)
        header = app.query_one("#header", CustomHeader)
        logo = app.query_one("#logo", Logo)
        await pilot.pause()

        assert str(header.render()) == "◆ Ready"
        status.set_status("Thinking...")
        assert str(header.render()) == "◆ Thinking..."

        rendered_logo = logo.render().plain
        assert rendered_logo.count("\n") == 6
        assert "████" in rendered_logo


async def test_conversation_write_and_clear():
    app = ChromeHost()
    async with app.run_test() as pilot:
        conversation = app.query_one("#conversation", ConversationView)
        await pilot.pause()

        conversation.write("plain [not markup]")
        conversation.write("> hello")
        conversation.write("[bold cyan]styled[/bold cyan]")
        await pilot.pause()

        rendered = [str(static.render()) for static in conversation.query("Static")]
        assert any("plain [not markup]" == item for item in rendered)
        assert any(item == "> hello" for item in rendered)
        assert any(item == "styled" for item in rendered)

        conversation.clear()
        await pilot.pause()
        assert list(conversation.children) == []


async def test_conversation_streaming_and_tool_card():
    app = ChromeHost()
    async with app.run_test() as pilot:
        conversation = app.query_one("#conversation", ConversationView)
        await pilot.pause()

        widget = conversation.write_stream_start()
        conversation.write_stream_update(widget, "streaming text")
        await pilot.pause()
        assert "streaming text" in str(widget.render())

        conversation.write_stream_end(widget, "final text")
        await pilot.pause()
        assert "final text" in str(widget.render())

        card = conversation.write_tool_running("ReadFile")
        assert "tool-running" in card.classes
        conversation.finalize_tool(card, ["ReadFile done"], "success")
        await pilot.pause()
        assert "tool-success" in card.classes
        assert any(
            "ReadFile done" in str(static.render())
            for static in card.query("Static")
        )

        # None is tolerated by both streaming and finalization helpers.
        conversation.write_stream_update(None, "ignored")
        conversation.write_stream_end(None, "ignored")
        conversation.finalize_tool(None, ["ignored"], "success")


async def test_chats_screen_lists_and_selects_chat():
    chats = [
        {"id": "a", "title": "Alpha"},
        {"id": "b", "title": "Beta"},
        {"id": "c", "title": "Gamma"},
    ]
    app = ChatsHost(chats, active_id="b")
    async with app.run_test() as pilot:
        await wait_until(pilot, lambda: isinstance(app.screen, ChatsScreen))
        screen = app.screen

        assert len(screen.query(ListItem)) == 3
        assert "3 chat(s)" in str(screen.query_one("#chats-title").render())
        assert "●" in screen._row_label(2, chats[1])
        assert "●" not in screen._row_label(1, chats[0])

        await pilot.press("down")
        await pilot.press("enter")
        await pilot.pause()

        assert app.result == "b"


async def test_chats_screen_escape_returns_none():
    app = ChatsHost([{"id": "a", "title": "Alpha"}])
    async with app.run_test() as pilot:
        await wait_until(pilot, lambda: isinstance(app.screen, ChatsScreen))

        await pilot.press("escape")
        await pilot.pause()

        assert app.result is None


async def test_chats_screen_delete_and_renumber_rows():
    chats = [
        {"id": "a", "title": "Alpha"},
        {"id": "b", "title": "Beta"},
        {"id": "c", "title": "Gamma"},
    ]
    app = ChatsHost(chats)
    async with app.run_test() as pilot:
        await wait_until(pilot, lambda: isinstance(app.screen, ChatsScreen))
        screen = app.screen
        list_view = screen.query_one("#chats-list")
        list_view.index = 0
        await pilot.pause()

        await pilot.press("ctrl+d")
        await pilot.pause()
        assert app.deleted == ["a"]

        remaining = await screen.remove_chat_row("a")
        assert remaining is True
        assert len(screen.query(ListItem)) == 2
        first_label = str(screen.query(ListItem).first().query_one("Label").render())
        assert first_label.startswith("1)")
        assert "Beta" in first_label
        assert "2 chat(s)" in str(screen.query_one("#chats-title").render())

        assert await screen.remove_chat_row("missing") is True
        assert await screen.remove_chat_row("b") is True
        assert await screen.remove_chat_row("c") is False
        assert len(screen.query(ListItem)) == 0
        assert "0 chat(s)" in str(screen.query_one("#chats-title").render())


async def test_footer_defaults_without_state_or_agent():
    app = FooterHost()
    async with app.run_test() as pilot:
        footer = app.query_one("#footer", CustomFooter)
        await pilot.pause()

        text = str(footer.render())
        assert "[dim]Workspace:[/dim] ." in text
        assert "[dim]Model:[/dim] Qwen3.8-Max" in text
        assert "[dim]Mode:[/dim] thinking" in text
        assert "[dim]Permission:[/dim] auto" in text
        assert "[dim]Plan:[/dim] off" in text


async def test_footer_reads_state_agent_branch_and_plan():
    state = SimpleNamespace(workspace="C:/work", branch="main", model="qwen3.7-plus")
    agent = SimpleNamespace(mode="normal", permission_mode="read-only")
    app = FooterHost(state=state, agent=agent)
    async with app.run_test() as pilot:
        footer = app.query_one("#footer", CustomFooter)
        await pilot.pause()

        text = str(footer.render())
        assert "[dim]Workspace:[/dim] C:/work" in text
        assert "[dim]Branch:[/dim] main" in text
        assert "[dim]Model:[/dim] qwen3.7-plus" in text
        assert "[dim]Mode:[/dim] normal" in text
        assert "[dim]Permission:[/dim] read-only" in text
        assert "[dim]Plan:[/dim] off" in text

        state.branch = None
        module.set_plan_mode(True)
        await pilot.pause()

        text = str(footer.render())
        assert "Branch:" not in text
        assert "[dim]Plan:[/dim] on" in text
        module.set_plan_mode(False)
