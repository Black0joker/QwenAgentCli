import os
import asyncio
import time
from pathlib import Path
from textual.app import App, ComposeResult
from textual.containers import Container, VerticalScroll
from textual.binding import Binding
from .widgets.header import CustomHeader
from .widgets.conversation import ConversationView, FINISH_BODY_STYLE, FINISH_MARKER_STYLE
from .widgets.input_box import InputBox
from .widgets.footer import CustomFooter
from .widgets.status import StatusBar
from .widgets.suggestions import SuggestionsList
from .widgets.tool_permission import ToolPermissionWidget
from .widgets.questions import QuestionsWidget
from .screens.chats import ChatsScreen
from .widgets import Logo
from .state import AppState
from app.command_defs import COMMANDS, AVAILABLE_MODELS
from .agent_wrapper import AgentWrapper
from app.agent.configData import get_token_count, add_token
from app.agent.qwen_account_creator import QwenAccountCreator
from app.agent.module import create_client, _BASE, kill_all_background_processes, kill_active_foreground_process, SYSTEM_PROMPT_FILES as _MODULE_PROMPT_FILES, get_system_prompt_path, set_plan_mode, is_plan_mode, compose_system_prompt, mcp_prompt_signature
import json
import traceback
from app.agent.logger import Logger
from app.agent.parser import parse_answer
from app.utils.markup import safe_escape as escape, render_model_markup
from app.utils.mentions import build_augmented_prompt
from rich.text import Text


def _extract_ordered_chat_messages(payload) -> list:
    """Return the ordered message list from a get_chat_messages payload.

    get_chat_messages wraps the chat dict as ``{"data": [<chat_dict>]}`` and
    the chronological list lives at ``data[0].chat.messages``. Falls back to
    the ``chat.history.messages`` dict (insertion order) when the list is
    missing so older/damaged payloads still replay.
    """
    try:
        if not isinstance(payload, dict):
            return []
        data = payload.get("data")
        chat_dict = data[0] if isinstance(data, list) and data else None
        if not isinstance(chat_dict, dict):
            return []
        chat = chat_dict.get("chat")
        if not isinstance(chat, dict):
            return []
        messages = chat.get("messages")
        if isinstance(messages, list):
            return messages
        history = chat.get("history")
        if isinstance(history, dict):
            hist_messages = history.get("messages")
            if isinstance(hist_messages, dict):
                return list(hist_messages.values())
        return []
    except Exception:
        return []


def _parse_stored_assistant_actions(answer_content: str) -> list:
    """Parse one stored assistant ``answer`` content string into actions.

    Reuses the live incremental parser so stored turns get the same
    missing/duplicate-id handling and malformed-JSON repair as live turns.
    """
    try:
        if not isinstance(answer_content, str) or not answer_content.strip():
            return []
        actions = []
        for evt in parse_answer(iter([{"type": "answer_chunk", "value": answer_content}])):
            if isinstance(evt, dict) and evt.get("type") == "action":
                value = evt.get("value")
                if isinstance(value, dict):
                    actions.append(value)
        return actions
    except Exception as e:
        Logger.warn(f"Failed to parse stored assistant answer: {e}")
        return []


# Suffix appended to the answers resubmit prompt (terminal Q&A pattern).
ANSWERS_CONTINUE_SUFFIX = "Continue the previous task using these answers."


def _strip_plan_artifacts(content) -> tuple:
    """Remove plan-mode send-time artifacts from a stored user message.

    Returns (clean_text, was_plan). The wrapper prepends ``PLAN_MODE_MARKER``
    + instructions to the sent prompt and the server stores the full string,
    so replay must cut through the first newline. Detection uses the marker
    (imported from module.py) rather than the full wording.
    """
    try:
        from app.agent.module import PLAN_MODE_MARKER as _MARKER
    except Exception:
        _MARKER = "[PLAN MODE ACTIVE]"
    if not isinstance(content, str):
        return "", False
    text = content
    was_plan = False
    if text.startswith(_MARKER):
        was_plan = True
        nl = text.find("\n")
        text = text[nl + 1:] if nl != -1 else ""
        text = text.lstrip()
    if "User answers:" in text and ANSWERS_CONTINUE_SUFFIX in text:
        text = text.replace(ANSWERS_CONTINUE_SUFFIX, "").strip()
    return text, was_plan


def _summarize_tool_results(text: str):
    """Return a one-line summary for a stored tool-result feedback turn.

    Live these turns are fed back silently and never displayed; replay shows
    ``Tool results: a, b, c`` instead of the raw JSON array. Returns None
    when the text is not a tool-results array.
    """
    try:
        if not isinstance(text, str):
            return None
        stripped = text.strip()
        if not stripped.startswith("["):
            return None
        data = json.loads(stripped)
        if not isinstance(data, list) or not data:
            return None
        if not any(isinstance(i, dict) and "tool" in i for i in data):
            return None
        names = [str(i.get("tool", "unknown")) for i in data if isinstance(i, dict)]
        if not names:
            return None
        return "Tool results: " + ", ".join(names)
    except Exception:
        return None


# Markers of the @-mention envelope built by mentions.build_augmented_prompt
# ("Read files :\n\n<json>\n\nthe user prompt :\n\n<prompt>"). Kept as
# literals here so replay keeps working even if the builder is refactored;
# update both sides together if the format ever changes.
_MENTION_FILES_HEADER = "Read files :"
_MENTION_PROMPT_MARKER = "the user prompt :"


def _parse_mention_envelope(text: str):
    """Split a stored @-mention prompt into (files_array, user_prompt).

    Returns None when the text is not such an envelope or the embedded
    JSON is unusable (caller falls back to the one-line tool summary).
    """
    try:
        if not isinstance(text, str):
            return None
        stripped = text.strip()
        if not stripped.startswith(_MENTION_FILES_HEADER):
            return None
        marker = "\n\n" + _MENTION_PROMPT_MARKER + "\n\n"
        idx = stripped.find(marker)
        if idx == -1:
            return None
        raw_json = stripped[len(_MENTION_FILES_HEADER):idx].strip()
        user_prompt = stripped[idx + len(marker):].strip()
        data = json.loads(raw_json)
        if not isinstance(data, list) or not data:
            return None
        if not any(isinstance(i, dict) and "tool" in i for i in data):
            return None
        return data, user_prompt
    except Exception:
        return None


def _format_static_questions(questions: list) -> list:
    """Format stored ask_questions args as read-only history lines.

    History replay never reopens the interactive widget and never starts a
    new run; this renders the questions + options as plain numbered lines.
    """
    lines = []
    try:
        for i, q in enumerate(questions or [], 1):
            if not isinstance(q, dict):
                continue
            lines.append(f"{i}. {str(q.get('question', '')).strip()}")
            opts = q.get("options", [])
            if isinstance(opts, list):
                for j, o in enumerate(opts):
                    letter = chr(ord("a") + j) if j < 26 else str(j + 1)
                    lines.append(f"   {letter}) {o}")
    except Exception as e:
        Logger.warn(f"Failed to format stored questions: {e}")
    return lines
def _mcp_tool_names() -> list:
    """Names of the currently exposed MCP tools (empty when none are running)."""
    try:
        from app.agent.mcp_client import get_mcp_manager
        manager = get_mcp_manager()
        return sorted(manager.list_tools()) if manager.started else []
    except Exception:  # noqa: BLE001
        return []


class MainApp(App):
    BINDINGS = [
        Binding("ctrl+q", "toggle_permission", "Toggle Permission", show=True),
        Binding("ctrl+t", "toggle_mode", "Toggle Mode", show=True),
        Binding("ctrl+e", "quit", "Exit App", show=False),
        Binding("escape", "cancel_agent", "Cancel", show=False),
    ]

    # Commands that call the Qwen API through the agent client and therefore
    # require a loaded token (client._cookies must not be empty).
    TOKEN_REQUIRED_COMMANDS = {
        "new", "chats", "change_chat", "me", "update_system_prompt",
        "remove_chat", "remove_chats", "current_chat", "download_history",
        "download_all_chats", "upload_chat", "attach", "init",
    }
    
    CSS = """
    App {
        background: #0d1117;
    }
    #main_container {
        layout: grid;
        grid-size: 1;
        grid-rows: 1fr auto auto auto;
        height: 100%;
        background: #0d1117;
    }
    #scrollable_area {
        height: 1fr;
        border: solid #30363d;
        background: #0d1117;
        overflow-y: auto;
    }
    #status {
        height: 1;
        background: #0d1117;
        color: #8b949e;
    }
    #input_area {
        layout: vertical;
        height: auto;
        max-height: 22;
        border: solid #30363d;
        padding: 0;
        background: #0d1117;
    }
    #suggestions {
        height: auto;
        max-height: 8;
        background: #161b22;
        border: solid #30363d;
        overflow: auto;
        display: none;
    }
    #suggestions.visible {
        display: block;
    }
    #input_box {
    height: 6;
    padding: 0 1;
    color: #c9d1d9;
    background: #161b22;
    border: solid #30363d;
    }
    #tool_permission {
        height: auto;
        max-height: 6;
        background: #161b22;
        border: solid #30363d;
        padding: 0;
        margin: 0;
        display: none;
    }
    #tool_permission.visible {
        display: block;
    }
    #questions {
        height: auto;
        max-height: 14;
        background: #161b22;
        border: solid #30363d;
        padding: 0;
        margin: 0;
        display: none;
    }
    #questions.visible {
        display: block;
    }
    .questions-option {
        height: 1;
        padding: 0 1;
    }
    .permission-option {
        height: 1;
        padding: 0 1;
    }
    #logo { align-horizontal: center; margin-bottom: 1; }
    #conversation {
        height: auto;
        overflow-y: hidden;
    }
    #footer {
        height: 1;
        background: #0d1117;
        color: #8b949e;
    }
    """

    def __init__(self):
        super().__init__()
        self.state = AppState()
        self.suggestions = SuggestionsList(id="suggestions")
        self.suggestions.hide()
        self.agent = None
        self.waiting_for_agent_response = False
        self.timer_active = False
        self.thinking_title = ""
        self.last_chats = []  # Store the last fetched chat list for number-based selection
        self.waiting_for_tool_permission = False  # Track when waiting for tool permission
        self.waiting_for_questions = False  # Track when the questions widget is open
        self.waiting_for_chats = False  # Track when the chats selector window is open
        self.answering_question = None  # Question index awaiting free-text answer, or None
        self.is_canceling = False  # Track when ESC cancellation is in progress
        self._active_tool_widget = None  # Running tool card, finalized when the tool completes
        self._tool_activity_widget = None  # Transient "Reading file..." line
        self._streaming_widget = None  # Widget used for streaming user_response text
        self._stream_buffer = ""  # Accumulated streamed text

    def compose(self) -> ComposeResult:
        with Container(id="main_container"):
            with VerticalScroll(id="scrollable_area"):
                yield Logo(id="logo")
                yield CustomHeader(id="header")
                yield ConversationView(id="conversation")
            yield StatusBar(id="status")
            with Container(id="input_area"):
                yield self.suggestions
                yield ToolPermissionWidget(id="tool_permission")
                yield QuestionsWidget(id="questions")
                yield InputBox(id="input_box")
            yield CustomFooter(id="footer")

    def on_mount(self) -> None:
        self._update_window_title("QwenAgent")
        self.state.set_workspace(os.getcwd())
        self.state.model="qwen3.8-max"
        conversation = self.query_one("#conversation")
        conversation.write("Welcome to the terminal UI!")
        conversation.write("Type a message or use /commands (e.g., /clear)")
        conversation.write(f"Available commands: {', '.join([cmd.name for cmd in COMMANDS])}")
        self.suggestions.hide()
        
        # Initialize the agent
        self.agent = AgentWrapper(self)
        callbacks = {
            'on_message': self._on_agent_message,
            'on_tool': self._on_agent_tool,
            'on_tool_start': self._on_agent_tool_start,
            'on_tool_intent': self._on_tool_intent,
            'on_tool_intent_end': self._on_tool_intent_end,
            'on_status': self._on_agent_status,
            # 'on_question': self._on_agent_question,
            'on_finish': self._on_agent_finish,
            'on_error': self._on_agent_error,
            'on_error_display': self._on_agent_error_display,
            'on_error_warnning': self._on_agent_warnning_display,
            'on_stream_text': self._on_agent_stream_text,
            'on_thinking_title': self._on_thinking_title,
            'on_tool_permission': self._on_tool_permission,
            'on_questions': self._on_questions,
            'on_captcha_progress': self._on_captcha_progress,
        }
        self.agent.register_callbacks(callbacks)
        
        # Set status to Loading while initializing
        status_bar = self.query_one("#status")
        status_bar.start_elapsed_timer("Initializing...")
        self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True
        
        # Initialize agent using asyncio task to avoid blocking the UI
        asyncio.create_task(self._initialize_agent_async(conversation))

    def on_unmount(self) -> None:
        """Release MCP servers when the app exits."""
        try:
            from app.agent.mcp_client import stop_mcp
            stop_mcp()
        except Exception as exc:  # noqa: BLE001 - shutdown must not raise
            self.log(f"MCP shutdown error: {exc}")

    async def _initialize_mcp_async(self, conversation) -> None:
        """Connect configured MCP servers without blocking the UI loop."""
        try:
            from app.agent.mcp_client import start_mcp
            manager = await asyncio.to_thread(start_mcp)
        except Exception as exc:  # noqa: BLE001 - MCP must never break startup
            conversation.write(f"[yellow]MCP disabled: {exc}[/yellow]")
            return

        if manager is None or not manager.started:
            return
        status = manager.status()
        tool_count = status.get("tools", 0)
        if tool_count:
            conversation.write(
                f"[dim]MCP: {len(status.get('connected', []))} server(s), "
                f"{tool_count} tool(s) available. Manage with /mcp[/dim]"
            )
        for name, error in status.get("errors", {}).items():
            conversation.write(f"[yellow]MCP server '{name}' failed: {error}[/yellow]")


    async def _initialize_agent_async(self, conversation) -> None:
        """Async worker function to initialize agent."""
        # MCP servers must be connected BEFORE the agent applies its system
        # prompt, otherwise the prompt is uploaded without the tool catalog
        # and would stay stale until a manual /mcp reload.
        try:
            await self._initialize_mcp_async(conversation)
        except Exception as exc:  # noqa: BLE001 - MCP must never block startup
            conversation.write(f"[yellow]MCP init skipped: {exc}[/yellow]")
        try:
            success = await asyncio.to_thread(self.agent.initialize)
            if success:
                self._display_init_success(conversation, self.agent.session_id)
            else:
                self._display_init_failure(conversation)
        except Exception as e:
            self._display_init_error(conversation, str(e))

    def _display_init_success(self, conversation, session_id) -> None:
        """Display successful initialization in UI thread."""
        # conversation.write("Agent initialized successfully. Chat will be created on first prompt.")
        self._reset_loading_status()
        # Refresh the footer so it picks up the initialized agent's mode/permission;
        # its first render happened before the agent was fully initialized.
        footer = self.query_one("#footer")
        footer.update(footer.render())
        self.query_one("#input_box").focus()

    def _display_init_failure(self, conversation) -> None:
        """Display initialization failure in UI thread."""
        conversation.write("Agent initialization failed. Check logs.")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_init_error(self, conversation, error_msg) -> None:
        """Display initialization error in UI thread."""
        conversation.write(f"Agent initialization error: {error_msg}")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def on_input_box_text_changed(self, event: InputBox.TextChanged) -> None:
        text = event.text
        if self.answering_question is not None:
            # Free-text question answer: never show command/file suggestions,
            # so Enter always submits the answer (even with "@" or "/" in it).
            self.suggestions.hide()
            self.suggestions.refresh()
            return
        if text.startswith("/"):
            # Don't show suggestions if command is fully typed (exact match) or has args being typed
            parts = text.split()
            if len(parts) > 1:
                # User is typing args after the command, hide suggestions
                self.suggestions.hide()
                self.suggestions.refresh()
            elif any(cmd.name == text for cmd in COMMANDS):
                # Exact command match (e.g., user selected from list or fully typed) - hide
                self.suggestions.hide()
                self.suggestions.refresh()
            else:
                matches = [cmd for cmd in COMMANDS if cmd.name.startswith(text)]
                if matches:
                    self.suggestions.update_items(matches)
                else:
                    self.suggestions.hide()
                    self.suggestions.refresh()
        elif "@" in text:
            # Handle @ mention for file/folder suggestions
            input_box = self.query_one("#input_box")
            input_box._check_at_mention(text)
        else:
            self.suggestions.hide()
            self.suggestions.refresh()

    def on_input_box_message_sent(self, event: InputBox.MessageSent) -> None:
        text = event.text
        if not text.strip():
            # Empty text during free-text question answering returns to options.
            if self.answering_question is not None:
                self._cancel_custom_answer_entry()
            return
        conversation = self.query_one("#conversation")
        status = self.query_one("#status")

        # If the user is typing a free-text answer to a widget question,
        # record it and return focus to the questions widget.
        if self.answering_question is not None:
            try:
                questions_widget = self.query_one("#questions")
            except Exception:
                self.answering_question = None
                return
            # Collect silently: no per-answer echo. All answers are shown once
            # in the final answers block when the last question is answered.
            self.answering_question = None
            input_box = self.query_one("#input_box")
            input_box.disabled = True
            try:
                questions_widget.submit_custom(text)
            except Exception:
                pass
            # submit_custom posts Answered when the last question is done;
            # otherwise keep the widget focused for the next question.
            if self.waiting_for_questions:
                try:
                    questions_widget.focus()
                except Exception:
                    pass
            self.call_after_refresh(self._scroll_to_bottom)
            return

        # If we are waiting for a response to an agent question, handle it specially
        if self.waiting_for_agent_response and self.agent and self.agent.running:
            # Display the user's response in the conversation
            conversation.write(f"> (response) {text}")
            # Set status to Thinking and disable input while agent processes
            self.set_status_with_input("Thinking...")
            # Provide the response to the agent
            self.waiting_for_agent_response = False
            self.agent.provide_response(text)
            # Do not process as a new prompt
            return
        elif self.waiting_for_agent_response:
            # Agent is not running but waiting flag is set - reset it
            self.waiting_for_agent_response = False
            self.set_status_with_input("Ready")
            # Fall through to treat as normal prompt

        # Normal prompt handling
        conversation.write(f"> {text}")
        self.suggestions.hide()
        self.suggestions.refresh()

        if text.startswith("/"):
            self.handle_command(text, conversation, status)
        else:
            # Expand `@file` mentions: read referenced workspace files and
            # prepend their contents so the model sees them with the prompt.
            prompt_to_send = text
            try:
                workspace = getattr(self.state, 'workspace', os.getcwd())
                expanded = build_augmented_prompt(text, workspace)
                if expanded["attached"]:
                    prompt_to_send = expanded["prompt"]
                    names = ", ".join(expanded["attached"])
                    conversation.write(f"[dim]Attached {len(expanded['attached'])} file(s): {escape(names)}[/dim]")
                for warning in expanded["warnings"]:
                    conversation.write(f"[yellow]Warning: {escape(warning)}[/yellow]")
            except Exception:
                prompt_to_send = text
            # Start the agent with the user's prompt
            self.start_agent(prompt_to_send)

    def on_input_box_suggestion_selected(self, event: InputBox.SuggestionSelected) -> None:
        input_box = self.query_one("#input_box")
        input_box.apply_suggestion(event.text)
        self.suggestions.hide()
        self.suggestions.refresh()
        input_box.focus()

    def on_input_box_attach_requested(self, event: InputBox.AttachRequested) -> None:
        """Handle a dropped/pasted image path: reuse the /attach upload flow."""
        conversation = self.query_one("#conversation")
        self.handle_attach_command(conversation, event.path)

    def on_suggestions_list_selected(self, event: SuggestionsList.Selected) -> None:
        value = event.value
        input_box = self.query_one("#input_box")
        input_box.apply_suggestion(value)
        self.suggestions.hide()
        self.suggestions.refresh()
        input_box.focus()

    def command_requires_arguments(self, cmd_name: str) -> bool:
        for cmd in COMMANDS:
            if cmd.name == cmd_name:
                return cmd.requires_arguments
        return False

    @staticmethod
    def _set_terminal_title(title: str) -> None:
        """Set the terminal window/tab title using Windows API and ANSI escape."""
        try:
            import ctypes
            from ctypes import wintypes
            # Method 1: SetConsoleTitleW (works on legacy console)
            ctypes.windll.kernel32.SetConsoleTitleW(title)
            # Method 2: Write ANSI OSC sequence directly to console output handle
            # This bypasses Textual's stdout and works on Windows Terminal tabs
            STD_OUTPUT_HANDLE = -11
            handle = ctypes.windll.kernel32.GetStdHandle(STD_OUTPUT_HANDLE)
            if handle and handle != -1:
                sequence = f"\x1b]0;{title}\x07".encode('utf-8')
                written = wintypes.DWORD()
                ctypes.windll.kernel32.WriteConsoleA(
                    handle, sequence, len(sequence), ctypes.byref(written), None
                )
        except Exception:
            pass

    def _update_window_title(self, status_text: str) -> None:
        """Update the Windows terminal tab/window title with current status."""
        base_title = "QwenAgent"
        if status_text == "Ready":
            title = base_title
        else:
            title = f"{base_title} - {status_text}"
        self._set_terminal_title(title)

    def set_status_with_input(self, status_text: str) -> None:
        """Set status bar text and enable/disable input box accordingly."""
        status = self.query_one("#status")
        input_box = self.query_one("#input_box")
        
        status.set_status(status_text)
        self._update_window_title(status_text)
        # Disable input when not Ready, enable when Ready
        input_box.disabled = (status_text != "Ready")
        # Refresh header to reflect new status
        try:
            header = self.query_one("#header")
            header.refresh()
        except Exception:
            pass

    def start_agent(self, prompt: str) -> None:
        """Start the agent with the given prompt."""
        if self.agent is None:
            conversation = self.query_one("#conversation")
            conversation.write("Agent not initialized.")
            return
        if self.agent.running:
            conversation = self.query_one("#conversation")
            conversation.write("Agent is already running.")
            return
        # Clear previous tokens and disable input
        status_bar = self.query_one("#status")
        status_bar.clear_tokens()
        self.set_status_with_input("Thinking...")
        # Run agent in background thread
        self.agent.run(prompt)

    def handle_command(self, command: str, conversation, status) -> None:
        parts = command[1:].strip().split()
        if not parts:
            return
        cmd = parts[0].lower()

        # Commands that call the Qwen API need a token loaded in the client.
        if cmd in self.TOKEN_REQUIRED_COMMANDS:
            if self.agent is None or self.agent.client is None:
                conversation.write("Agent not initialized.")
                self.set_status_with_input("Ready")
                return
            if self.agent.client._cookies == {}:
                conversation.write(
                    "[yellow]Warning: There is no token. Register a new account using "
                    "`/register_account` or add a token with `/add_token <token>`.[/yellow]"
                )
                self.set_status_with_input("Ready")
                return

        if cmd == "clear":
            conversation.clear()
            self.set_status_with_input("Ready")
        elif cmd == "help":
            conversation.write(f"Available commands: {', '.join([c.name for c in COMMANDS])}")
            self.set_status_with_input("Ready")
        elif cmd == "new":
            self.handle_new_command(conversation)
        elif cmd == "settings":
            settings_str = ", ".join(f"{k}={v}" for k, v in self.state.settings.items()) if self.state.settings else "No settings configured."
            conversation.write(f"Settings: {settings_str}")
            self.set_status_with_input("Ready")
        elif cmd == "model":
            available_models = AVAILABLE_MODELS
            if len(parts) == 1:
                # Cycle through available models
                current = self.state.model
                try:
                    current_index = available_models.index(current)
                except ValueError:
                    current_index = 0
                new_model = available_models[(current_index + 1) % len(available_models)]
            else:
                # Explicit model name provided
                requested = parts[1]
                if requested not in available_models:
                    conversation.write(
                        f"[yellow]Unknown model '{requested}'. Available: {', '.join(available_models)}[/yellow]"
                    )
                    self.set_status_with_input("Ready")
                    return
                new_model = requested

            self.state.set_model(new_model)
            if self.agent and self.agent.client:
                self.agent.update_model(new_model)
            conversation.write(f"Model changed to: {new_model}")
            footer = self.query_one("#footer")
            footer.update(footer.render())
            self.set_status_with_input("Ready")
        elif cmd == "quit":
            self.exit()
        elif cmd == "chats":
            self.handle_chats_command(conversation)
        elif cmd == "change_chat":
            if len(parts) < 2:
                conversation.write("Usage: /change_chat <chat_id>")
                self.set_status_with_input("Ready")
            else:
                chat_id = parts[1]
                self.handle_change_chat_command(conversation, chat_id)
        elif cmd == "permission":
            self.handle_permission_command(conversation)
            self.set_status_with_input("Ready")
        elif cmd == "change_token":
            if len(parts) < 2:
                conversation.write("Usage: /change_token <access_token> [refresh_token]")
                self.set_status_with_input("Ready")
            else:
                token = parts[1]
                refresh = parts[2] if len(parts) > 2 else None
                self.handle_change_token_command(conversation, token, refresh)
        elif cmd == "me":
            self.handle_me_command(conversation)
        elif cmd == "update_system_prompt":
            if len(parts) < 2:
                conversation.write("Usage: /update_system_prompt <1=software_engineer | 2=cyber_security>")
                self.set_status_with_input("Ready")
            else:
                prompt_choice = parts[1]
                self.handle_update_system_prompt_command(conversation, prompt_choice)
        elif cmd == "remove_chat":
            if len(parts) < 2:
                conversation.write("Usage: /remove_chat <chat_id or index>")
                self.set_status_with_input("Ready")
            else:
                chat_identifier = parts[1]
                self.handle_remove_chat_command(conversation, chat_identifier)
        elif cmd == "remove_chats":
            self.handle_remove_chats_command(conversation)
        elif cmd == "mode":
            self.handle_mode_command(conversation)
        elif cmd == "plan":
            self.handle_plan_command(conversation)
        elif cmd == "download_history":
            self.handle_download_history_command(conversation)
        elif cmd == "download_all_chats":
            self.handle_download_all_chats_command(conversation)
        elif cmd == "current_chat":
            self.handle_current_chat_command(conversation)
        elif cmd == "upload_chat":
            if len(parts) < 2:
                conversation.write("Usage: /upload_chat <chat_file_path>")
                self.set_status_with_input("Ready")
            else:
                chat_path = parts[1]
                self.handle_upload_chat_command(conversation, chat_path)
        elif cmd == "attach":
            if len(parts) < 2:
                conversation.write("Usage: /attach <image_path>")
                self.set_status_with_input("Ready")
            else:
                image_path = " ".join(parts[1:])
                self.handle_attach_command(conversation, image_path)
                # handle_attach_command manages its own status lifecycle
        elif cmd == "attachments":
            self.handle_attachments_command(conversation)
            self.set_status_with_input("Ready")
        elif cmd == "clear_attachments":
            self.handle_clear_attachments_command(conversation)
            self.set_status_with_input("Ready")
        elif cmd == "tokens":
            self.handle_tokens_command(conversation)
        elif cmd == "add_token":
            if len(parts) < 2:
                conversation.write("Usage: /add_token <access_token> [refresh_token]")
            else:
                token = parts[1]
                refresh = parts[2] if len(parts) > 2 else None
                if add_token(token, refresh):
                    count = get_token_count()
                    conversation.write(f"Token added successfully. Total tokens: {count}")
                    if not refresh:
                        conversation.write(
                            "[yellow]No refresh token given — this token cannot be "
                            "renewed once it expires.[/yellow]"
                        )
                else:
                    conversation.write("[red]Failed to save token.[/red]")
            self.set_status_with_input("Ready")
        elif cmd == "refresh_token":
            self.handle_refresh_token_command(conversation)
        elif cmd == "register_account":
            self.handle_register_account_command(conversation)
        elif cmd == "init":
            self.handle_init_command(conversation)
        elif cmd == "mcp":
            self.handle_mcp_command(conversation, parts[1:])
        else:
            conversation.write(f"Unknown command: {command}")
            self.set_status_with_input("Ready")

        self.query_one("#input_box").focus()

    # Callback methods for agent
    def _on_agent_message(self, message: str) -> None:
        """Called when agent sends a message."""
        conversation = self.query_one("#conversation")
        conversation.write(f"\u2726 {message}")
        self.call_after_refresh(self._scroll_to_bottom)

    def _on_agent_stream_text(self, char: str) -> None:
        """Called incrementally as user_response text streams in."""
        if self.is_canceling:
            return
        conversation = self.query_one("#conversation")
        if self._streaming_widget is None:
            # Start a new streaming widget
            self._stream_buffer = ""
            self._streaming_widget = conversation.write_stream_start()
        self._stream_buffer += char
        conversation.write_stream_update(self._streaming_widget, self._stream_buffer)
        self.call_after_refresh(self._scroll_to_bottom)

    # Friendly display names for tools in the conversation view.
    _TOOL_DISPLAY_NAMES = {
        "read_file": "ReadFile",
        "list_directory": "ListDir",
        "replace": "EditFile",
        "write_file": "WriteFile",
        "run_shell_command": "RunCommand",
        "current_path": "CurrentPath",
        "glob": "Glob",
        "grep_search": "GrepSearch",
        "google_web_search": "WebSearch",
        "web_fetch": "WebFetch",
        "list_background_processes": "ListBgProcs",
        "read_background_output": "ReadBgOutput",
        "kill_process": "KillProcess",
        "code_interpreter": "CodeInterpreter",
        "ask_questions": "AskQuestions",
        "todos": "Todos",
        "user_response": "UserResponse",
    }

    def _tool_display(self, tool: str) -> str:
        return self._TOOL_DISPLAY_NAMES.get(tool, tool)

    # Tool categories that render a click-to-expand payload block under the
    # tool card. MCP tools carry structured arguments worth inspecting; the
    # built-in tools already have purpose-built summaries.
    TOOLS_WITH_DETAIL = ("mcp__",)

    # Verb shown in the transient activity line the moment the parser learns
    # the tool name, i.e. before the arguments finish streaming. MCP tools are
    # handled separately (they show the server name).
    TOOL_ACTIVITY_VERBS = {
        "read_file": "Reading file",
        "write_file": "Writing file",
        "replace": "Editing file",
        "run_shell_command": "Running command",
        "code_interpreter": "Running code",
        "glob": "Searching files",
        "search_file": "Searching files",
        "grep_search": "Searching file contents",
        "list_directory": "Listing directory",
        "current_path": "Checking workspace",
        "web_fetch": "Fetching URL",
        "google_web_search": "Searching the web",
        "list_background_processes": "Listing processes",
        "read_background_output": "Reading process output",
        "kill_process": "Stopping process",
        "todos": "Updating task list",
        "ask_questions": "Preparing questions",
        "user_response": "Preparing answer",
    }

    def _tool_activity_text(self, tool: str) -> str:
        """Human-readable activity phrase for a tool name."""
        if not tool:
            return "Working"
        if tool.startswith("mcp__"):
            parts = tool.split("__")
            server = parts[1] if len(parts) > 1 else "server"
            return f"Calling {server}"
        return self.TOOL_ACTIVITY_VERBS.get(tool, f"Running {tool}")

    def _show_tool_activity(self, tool: str) -> None:
        """Show (or replace) the transient activity line for a tool."""
        conversation = self.query_one("#conversation")
        # A turn can carry several actions; the newest intent supersedes the
        # previous line so the conversation never stacks stale spinners.
        text = f"[#d29922]\u25cf[/] [dim]{escape(self._tool_activity_text(tool))}...[/]"
        try:
            self._tool_activity_widget = conversation.set_tool_activity(
                text, self._tool_activity_widget
            )
        except Exception:
            self._tool_activity_widget = None

    def _clear_tool_activity(self) -> None:
        """Remove the transient activity line, if one is showing."""
        widget = getattr(self, "_tool_activity_widget", None)
        if widget is None:
            return
        self._tool_activity_widget = None
        try:
            conversation = self.query_one("#conversation")
            conversation.remove_tool_activity(widget)
        except Exception:
            pass

    def _on_tool_intent(self, data: dict) -> None:
        """Called as soon as the parser sees a tool name (before execution)."""
        if self.is_canceling:
            return
        tool = data.get("tool", "") if isinstance(data, dict) else str(data)
        self._show_tool_activity(tool)
        self.call_after_refresh(self._scroll_to_bottom)

    def _on_tool_intent_end(self, data: dict) -> None:
        """Called for tools that never reach on_tool_start (wrapper-intercepted)."""
        self._clear_tool_activity()

    def _wants_detail(self, tool: str) -> bool:
        """True when this tool's card should offer the expandable payload."""
        return any(tool.startswith(prefix) for prefix in self.TOOLS_WITH_DETAIL)

    def _tool_detail_sections(self, tool: str, args: dict, result=None):
        """Build the (title, text) sections shown under an MCP tool card.

        Arguments are always included; the response is added once the call has
        finished. Both are display-capped by ``format_detail`` — the values the
        model received are untouched.
        """
        from app.widgets.conversation import format_detail

        if not self._wants_detail(tool):
            return None

        sections = []
        args_text = format_detail(args if args else {}, "arguments")
        if args_text:
            sections.append(("arguments", args_text))
        if result is not None:
            result_text = format_detail(result, "response")
            if result_text:
                sections.append(("response", result_text))
        return sections or None

    def _tool_arg_summary(self, tool: str, args: dict) -> str:
        """Return a short human-readable summary of a tool's arguments."""
        if tool.startswith("mcp__"):
            # Show the identifying arguments inline; the full object is in the
            # expandable block below the card.
            if not isinstance(args, dict) or not args:
                return ""
            parts = []
            for key in ("projectId", "name", "title", "prompt", "filter"):
                if key in args and args[key] not in (None, ""):
                    value = str(args[key])
                    if len(value) > 48:
                        value = value[:45] + "..."
                    parts.append(f"{key}={value}")
            if not parts:
                return ", ".join(list(args)[:3])
            return "  ".join(parts)
        if tool == "code_interpreter":
            code = args.get('code', '')
            code_lines = code.split('\n')
            if len(code_lines) > 8:
                return '\n'.join(code_lines[:8]) + '\n...'
            return code
        if tool == "run_shell_command":
            return args.get('command', '')
        if tool == "grep_search":
            pattern = args.get('pattern', '')
            include = args.get('include', '')
            return f"pattern='{pattern}'" + (f" include={include}" if include else "")
        if tool == "glob":
            pattern = args.get('pattern', '')
            search_path = args.get('path', '.')
            return f"pattern='{pattern}' in {search_path}"
        if tool == "google_web_search":
            return args.get('query', '')
        if tool == "web_fetch":
            return args.get('url', '')
        if tool in ("read_background_output", "kill_process"):
            return f"id={args.get('id', '')}"
        if tool == "ask_questions":
            questions = args.get('questions', [])
            if isinstance(questions, list) and questions:
                return f"{len(questions)} question(s)"
            return "questions"
        if tool == "todos":
            items = args.get('todos', [])
            if isinstance(items, list) and items:
                done = sum(1 for t in items if isinstance(t, dict) and t.get('status') == 'completed')
                return f"{done}/{len(items)} done"
            return "todos"
        if tool == "read_file":
            path = args.get('path', '')
            start_line = args.get('start_line')
            end_line = args.get('end_line')
            if start_line is not None and end_line is not None:
                return f"{path} [lines {start_line}-{end_line}]"
            if start_line is not None:
                return f"{path} [line {start_line}+]"
            if end_line is not None:
                return f"{path} [lines 1-{end_line}]"
            return path
        return args.get('path', '')

    def _on_agent_tool_start(self, tool_data: dict) -> None:
        """Called when the agent is about to execute a tool.

        Under option A the transient activity line is the only in-progress
        indicator: it is cleared here, the tool runs, and the result card is
        written by _on_agent_tool. No separate running card is mounted.
        """
        if self.is_canceling:
            return
        tool = tool_data.get('tool', 'unknown')
        args = tool_data.get('arguments', {})

        # Keep the activity line visible while the tool executes, but refresh
        # it with the resolved target so it reads "Reading file app/x.py".
        self._show_tool_activity_with_target(tool, args)
        self.call_after_refresh(self._scroll_to_bottom)

    def _show_tool_activity_with_target(self, tool: str, args: dict) -> None:
        """Refresh the transient line with the tool's resolved target."""
        conversation = self.query_one("#conversation")
        base = self._tool_activity_text(tool)
        try:
            target = self._tool_arg_summary(tool, args)
        except Exception:
            target = ""
        label = f"{base} {target}".strip() if target else base
        text = f"[#d29922]\u25cf[/] [dim]{escape(label)}...[/]"
        try:
            self._tool_activity_widget = conversation.set_tool_activity(
                text, self._tool_activity_widget
            )
        except Exception:
            self._tool_activity_widget = None

    def _on_agent_tool(self, tool_data: dict) -> None:
        """Called when a tool finishes executing; finalizes the running card in place."""
        if self.is_canceling:
            return
        tool = tool_data.get('tool', 'unknown')
        args = tool_data.get('arguments', {})
        denied = tool_data.get('denied', False)
        status = tool_data.get('status', 'success')
        display = self._tool_display(tool)
        path = self._tool_arg_summary(tool, args)

        # Show different indicator based on execution status
        if denied:
            check = "[red]\u2717[/red]"
            state = "denied"
        elif status == 'success':
            check = "[green]\u2713[/green]"
            state = "success"
        else:
            check = "[red]\u2717[/red]"
            state = "error"
        
        # Build the header line for the tool card
        if path:
            header = f"{check} [bold #58a6ff]{escape(display)}[/] [dim]{escape(str(path))}[/]"
        else:
            header = f"{check} [bold #58a6ff]{escape(display)}[/]"
        if denied:
            header += " [red](denied)[/red]"
        lines = [header]

        # Display result details for read_file and edit operations
        result_data = tool_data.get('result', {})
        if status == 'success' and result_data:
            if tool == 'todos':
                items = result_data.get('todos', [])
                if isinstance(items, list):
                    glyphs = {'completed': '[green]\u2713[/green]', 'in_progress': '[yellow]\u25d0[/yellow]', 'pending': '[dim]\u25cb[/dim]'}
                    for i, item in enumerate(items, 1):
                        if not isinstance(item, dict):
                            continue
                        glyph = glyphs.get(item.get('status'), '[dim]?[/dim]')
                        lines.append(f"  {glyph} [dim]{i}.[/dim] {escape(str(item.get('content', '')))}")
            elif tool == 'read_file':
                start_line = result_data.get('start_line', 1)
                end_line = result_data.get('end_line', 0)
                total_lines = result_data.get('total_lines', 0)
                truncated = result_data.get('truncated', False)
                lines_read = end_line - start_line + 1 if end_line >= start_line else 0
                trunc_note = " [yellow](truncated)[/]" if truncated else ""
                lines.append(f"  [dim cyan]Lines {start_line}-{end_line} of {total_lines} ({lines_read} lines read){trunc_note}[/]")
            elif tool == 'replace':
                diff_preview = result_data.get('diff_preview', '')
                lines_added = result_data.get('lines_added', 0)
                lines_removed = result_data.get('lines_removed', 0)
                match_type = result_data.get('match_type', '')
                start_line = result_data.get('start_line')
                end_line = result_data.get('end_line')
                if diff_preview:
                    if start_line is not None and end_line is not None:
                        lines.append(f"  [dim cyan]Edit at lines {start_line}-{end_line} ({match_type})[/]")
                    else:
                        lines.append(f"  [dim cyan]Edit applied ({match_type})[/]")
                    diff_lines = diff_preview.split('\n')
                    max_diff_lines = 15
                    for dl in diff_lines[:max_diff_lines]:
                        if dl.startswith('+'):
                            lines.append(f"  [green]{escape(dl)}[/]")
                        elif dl.startswith('-'):
                            lines.append(f"  [red]{escape(dl)}[/]")
                        else:
                            lines.append(f"  [dim]{escape(dl)}[/]")
                    if len(diff_lines) > max_diff_lines:
                        lines.append(f"  [dim]... ({len(diff_lines) - max_diff_lines} more diff lines)[/]")
                else:
                    summary = "  [dim cyan]Replaced"
                    if lines_added:
                        summary += f" +{lines_added}"
                    if lines_removed:
                        summary += f" -{lines_removed}"
                    if start_line is not None:
                        el = end_line if end_line is not None else start_line
                        summary += f" (lines {start_line}-{el})"
                    summary += f" ({match_type})"
                    lines.append(summary + "[/]")

        conversation = self.query_one("#conversation")
        # The tool has returned: drop the transient activity line, then write
        # the result card in its place.
        self._clear_tool_activity()
        detail = self._tool_detail_sections(tool, args, result_data if status == 'success' else None)
        if detail:
            label = Text(display, style="bold #58a6ff")
            if path:
                label.append("  ")
                label.append(str(path), style="dim #8b949e")
            # Create the card without a detail block: finalize_tool builds it
            # once, so passing it here would duplicate every section.
            card = conversation.write_tool_running(label)
            conversation.finalize_tool(card, lines, state, detail=detail)
        else:
            for ln in lines:
                conversation.write(ln)

        self.call_after_refresh(self._scroll_to_bottom)

    def _on_agent_status(self, data) -> None:
        """Called when agent status changes.
        
        Args:
            data: Either a string (legacy) or dict with 'status' and optional 'tokens' keys.
        """
        # Support both legacy string format and new dict format
        if isinstance(data, dict):
            status = data.get('status', '')
            tokens = data.get('tokens')
        else:
            status = data
            tokens = None
        
        status_bar = self.query_one("#status")
        
        # Update tokens if provided (without triggering status changes)
        if tokens is not None:
            status_bar.set_tokens(tokens)
        
        # Only process status transitions if a status value was explicitly provided
        if not status:
            return
        
        # If we're in the middle of cancellation, ignore status updates until we're done
        if self.is_canceling:
            return
        
        # If the agent is not running, ignore status updates (agent has finished or been cancelled).
        # This prevents stale callbacks queued before cancellation from overriding the UI state.
        # The action_cancel_agent() or _on_agent_finish() methods handle resetting to Ready.
        if self.agent is not None and not self.agent.running:
            return
        
        if status == 'running':
            if not self.timer_active:
                status_bar.start_elapsed_timer("Thinking...")
                self.timer_active = True
        elif status == 'waiting':
            self.timer_active = False
            self.set_status_with_input("Ready")
            input_box = self.query_one("#input_box")
            input_box.focus()
        elif status == 'finished':
            self.timer_active = False
            self.set_status_with_input("Ready")
        elif status:
            status_bar.set_status(status)

    def _on_questions(self, tool_data: dict) -> None:
        """Called when the agent asks questions via the ask_questions tool."""
        if self.is_canceling:
            return
        args = tool_data.get('arguments', {}) if isinstance(tool_data, dict) else {}
        questions = QuestionsWidget.validate_questions(args)
        conversation = self.query_one("#conversation")
        if not questions:
            conversation.write("[red]Error: agent sent invalid questions payload.[/red]")
            self.call_after_refresh(self._scroll_to_bottom)
            return

        # Show the questions widget (no conversation writes for the questions themselves)
        questions_widget = self.query_one("#questions")
        questions_widget.set_questions(questions)
        questions_widget.add_class("visible")

        # Disable input box so it doesn't capture keyboard events
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        # Focus the questions widget
        questions_widget.focus()

        self.waiting_for_questions = True
        self.answering_question = None

    def on_questions_widget_answered(self, message: QuestionsWidget.Answered) -> None:
        """Handle completed question answering: submit answers as a new run."""
        questions_widget = self.query_one("#questions")
        # Guard: ignore partial submissions (widget must send the full set).
        expected = len(getattr(questions_widget, 'questions', []) or [])
        received = len(message.answers or [])
        if expected and received != expected:
            Logger.warn(
                f"Ignoring partial answers submission ({received}/{expected}); "
                f"keeping questions widget open."
            )
            return
        questions_widget.remove_class("visible")
        questions_widget.reset()
        self.waiting_for_questions = False
        self.answering_question = None

        conversation = self.query_one("#conversation")
        lines = ["User answers:"]
        for i, item in enumerate(message.answers, 1):
            lines.append(f"{i}. {item.get('question', '')}")
            lines.append(f"   Answer: {item.get('answer', '')}")
        conversation.write(f"> (answers) {lines[0]}")
        for ln in lines[1:]:
            conversation.write(f"> {ln}")

        # Continue with a fresh run carrying the answers (terminal tool pattern).
        prompt = "\n".join(lines) + "\n" + ANSWERS_CONTINUE_SUFFIX
        self.start_agent(prompt)
        self.call_after_refresh(self._scroll_to_bottom)

    def on_questions_widget_custom_requested(self, message: QuestionsWidget.CustomRequested) -> None:
        """Handle custom-answer row: hand text input to the input box."""
        conversation = self.query_one("#conversation")
        conversation.write("[dim]Type your answer and press Enter (empty text returns to the options).[/dim]")
        self.answering_question = message.question_index
        input_box = self.query_one("#input_box")
        input_box.disabled = False
        input_box.focus()
        self.call_after_refresh(self._scroll_to_bottom)

    def on_questions_widget_cancelled(self, message: QuestionsWidget.Cancelled) -> None:
        """Handle escape in the questions widget: dismiss without a new run."""
        questions_widget = self.query_one("#questions")
        questions_widget.remove_class("visible")
        questions_widget.reset()
        self.waiting_for_questions = False
        self.answering_question = None
        conversation = self.query_one("#conversation")
        conversation.write("[bold #ff9966]\u2718 Question answering canceled by user[/bold #ff9966]")
        self.set_status_with_input("Ready")
        input_box = self.query_one("#input_box")
        input_box.focus()
        self.call_after_refresh(self._scroll_to_bottom)

    def _cancel_custom_answer_entry(self) -> None:
        """Return from free-text entry to the questions widget options."""
        self.answering_question = None
        input_box = self.query_one("#input_box")
        input_box.disabled = True
        try:
            questions_widget = self.query_one("#questions")
            questions_widget.focus()
        except Exception:
            pass

    def _on_agent_finish(self, message: str) -> None:
        """Called when agent finishes."""
        conversation = self.query_one("#conversation")
        if self._streaming_widget is not None:
            # Finalize the streaming widget with the shared finish style
            conversation.write_stream_end(self._streaming_widget, self._stream_buffer)
            self._streaming_widget = None
            self._stream_buffer = ""
        elif message:
            conversation.write(f"[{FINISH_MARKER_STYLE}]✦[/{FINISH_MARKER_STYLE}] [{FINISH_BODY_STYLE}]{render_model_markup(message)}[/{FINISH_BODY_STYLE}]")
        # Reset states
        self.waiting_for_agent_response = False
        self.timer_active = False
        self.thinking_title = ""
        self.set_status_with_input("Ready")
        self.call_after_refresh(self._scroll_to_bottom)
        # Ensure input is focused
        input_box = self.query_one("#input_box")
        input_box.focus()

    def _on_agent_error(self, error: str) -> None:
        """Called when agent encounters an error."""
        conversation = self.query_one("#conversation")
        if self._streaming_widget is not None:
            conversation.write_stream_end(self._streaming_widget, self._stream_buffer)
            self._streaming_widget = None
            self._stream_buffer = ""
        conversation.write(f"[red]Error: {escape(error)}[/red]")
        if error=='The chat is in progress!':
            return
        # Reset states
        self.waiting_for_agent_response = False
        self.timer_active = False
        self.thinking_title = ""
        self.set_status_with_input("Ready")
        self.call_after_refresh(self._scroll_to_bottom)
        input_box = self.query_one("#input_box")
        input_box.focus()

    def _on_agent_error_display(self, error: str) -> None:
        """Called when agent needs to display an error without resetting state or enabling input.
        
        Used for transient errors like stream timeouts (where the agent will retry)
        and quota_limit errors (where the agent has stopped but input should remain disabled).
        """
        conversation = self.query_one("#conversation")
        conversation.write(f"[red]Error: {escape(error)}[/red]")
        self.call_after_refresh(self._scroll_to_bottom)
    def _on_captcha_progress(self, message: str) -> None:
        """Called while the captcha solver is working; shows friendly progress lines."""
        if self.is_canceling:
            return
        conversation = self.query_one("#conversation")
        conversation.write(f"[bold #d29922]\u25B8[/bold #d29922] [italic]{escape(message)}[/italic]")
        self.call_after_refresh(self._scroll_to_bottom)

    def _on_agent_warnning_display(self, error: str) -> None:
        """Called when agent needs to display a warning in the conversation.

        Used for transient warnings like stream timeouts (where the agent will retry)
        and other non-fatal notices. The warning is written to the conversation
        without resetting the status bar, so the spinner and elapsed timer keep
        running while the agent retries.
        """
        if self.is_canceling:
            return
        conversation = self.query_one("#conversation")
        conversation.write(f"[yellow]Warning: {escape(error)}[/yellow]")
        self.call_after_refresh(self._scroll_to_bottom)
        # If the agent already stopped (e.g. missing token), reset the UI so the
        # input box becomes usable again.
        if self.agent is None or not self.agent.running:
            self.waiting_for_agent_response = False
            self.timer_active = False
            self.thinking_title = ""
            self.set_status_with_input("Ready")
            input_box = self.query_one("#input_box")
            input_box.focus()

    def _on_thinking_title(self, title: str) -> None:
        """Called when thinking title is updated in thinking mode."""
        # Ignore thinking title updates if we are currently canceling
        if self.is_canceling:
            return
        self.thinking_title = title
        # Update the status bar to show the thinking title without resetting the timer
        if self.timer_active:
            status_bar = self.query_one("#status")
            status_text = f"Thinking: {title}"
            # Update just the text, preserving the elapsed seconds
            status_bar.update_status_text(status_text)
            self._update_window_title(status_text)

    def _on_tool_permission(self, tool_data: dict) -> None:
        """Called when agent needs permission to execute a tool."""
        tool = tool_data.get('tool', 'unknown')
        args = tool_data.get('arguments', {})

        display = self._tool_display(tool)
        arg_summary = self._tool_arg_summary(tool, args)

        # Show the permission widget with tool info (no conversation writes)
        permission_widget = self.query_one("#tool_permission")
        permission_widget.set_tool_info(display, arg_summary)
        permission_widget.add_class("visible")
        permission_widget.reset()

        # Disable input box so it doesn't capture keyboard events
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        # Focus the permission widget
        permission_widget.focus()

        self.waiting_for_tool_permission = True

    def on_tool_permission_widget_selected(self, message: ToolPermissionWidget.Selected) -> None:
        """Handle permission option selection."""
        # Hide the permission widget immediately (no conversation writes)
        permission_widget = self.query_one("#tool_permission")
        permission_widget.remove_class("visible")

        # Provide the permission decision to the agent.
        # Status is already "Thinking..." and input is already disabled from
        # when the agent started, so skip set_status_with_input to avoid
        # redundant UI updates (window title, header refresh) that cause jank.
        self.waiting_for_tool_permission = False
        self.agent.provide_tool_permission(message.value)

    def handle_chats_command(self, conversation) -> None:
        """Handle the /chats command to list all chats."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            return
        
        # Set status to Loading with timer while fetching (like Thinking)
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Loading...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True
        
        # Run fetch_chats using asyncio task to avoid blocking the UI
        asyncio.create_task(self._fetch_and_display_chats_async(conversation))

    async def _fetch_and_display_chats_async(self, conversation) -> None:
        """Async worker function to fetch chats."""
        try:
            result = await asyncio.to_thread(self.agent.client.fetch_chats)
            chats = result
            self._display_chats_result(conversation, chats)
        except Exception as e:
            self._display_chats_error(conversation, str(e))

    def _display_chats_result(self, conversation, chats) -> None:
        """Open the chats selector window (Ctrl+P-style modal) in the UI thread."""
        if not chats:
            conversation.write("No chats found.")
            self.last_chats = []
            self._reset_loading_status()
            self.query_one("#input_box").focus()
            return
        # Store the chat list for number-based selection
        self.last_chats = chats
        self._reset_loading_status()
        active_id = self.agent.session_id if self.agent is not None else None
        self.waiting_for_chats = True
        # The modal takes focus; no input-disable juggling needed.
        self.push_screen(ChatsScreen(chats, active_id), self._on_chats_screen_dismissed)

    def _on_chats_screen_dismissed(self, chat_id) -> None:
        """Handle the selector window closing: switch chat or do nothing."""
        self.waiting_for_chats = False
        if not chat_id:
            self.set_status_with_input("Ready")
            self.query_one("#input_box").focus()
            return
        conversation = self.query_one("#conversation")
        self.handle_change_chat_command(conversation, chat_id)

    def on_chats_screen_delete_requested(self, message: ChatsScreen.DeleteRequested) -> None:
        """Handle ctrl+d in the selector window: delete in background, keep it open."""
        asyncio.create_task(self._delete_chat_from_selector_async(message.chat_id))

    async def _delete_chat_from_selector_async(self, chat_id: str) -> None:
        """Delete one chat and refresh the selector rows."""
        conversation = self.query_one("#conversation")
        try:
            await asyncio.to_thread(self.agent.client.delete_chat, chat_id)
        except Exception as e:
            conversation.write(f"[red]Error removing chat: {e}[/red]")
            return
        # If the deleted chat was active, reset the local session so the
        # next prompt starts a fresh chat (same as /remove_chats).
        if self.agent is not None and chat_id == self.agent.session_id:
            self.agent.session_id = None
            self.agent.parent_message_id = None
            self.agent.previous_message_id = None
            try:
                self.agent.total_tokens = 0
            except Exception:
                pass
            conversation.write("[yellow]Active chat deleted — next message starts a fresh chat.[/yellow]")
        else:
            conversation.write(f"[green]Chat removed: {chat_id}[/green]")
        try:
            self.last_chats = [c for c in self.last_chats if c.get('id') != chat_id]
            screen = self.screen
            if isinstance(screen, ChatsScreen):
                remaining = await screen.remove_chat_row(chat_id)
            else:
                remaining = bool(self.last_chats)
        except Exception:
            remaining = bool(self.last_chats)
        if not remaining:
            try:
                self.pop_screen()
            except Exception:
                pass
            self.waiting_for_chats = False
            self.set_status_with_input("Ready")
            self.query_one("#input_box").focus()
        self.call_after_refresh(self._scroll_to_bottom)

    def _display_chats_error(self, conversation, error_msg) -> None:
        """Display error in the UI thread."""
        conversation.write(f"Error fetching chats: {error_msg}")
        self._reset_loading_status()
        # Focus the input box after completion
        self.query_one("#input_box").focus()

    def handle_change_chat_command(self, conversation, chat_id: str) -> None:
        """Handle the /change_chat command to switch to a different chat."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            return
        
        # Check if chat_id is a number (for selection by index)
        if chat_id.isdigit():
            index = int(chat_id)
            if not self.last_chats:
                conversation.write("No chats loaded. Please run /chats first.")
                self.set_status_with_input("Ready")
                return
            if index < 1 or index > len(self.last_chats):
                conversation.write(f"Invalid number. Please enter a number between 1 and {len(self.last_chats)}.")
                self.set_status_with_input("Ready")
                return
            # Get the actual chat ID from the stored list
            chat_id = self.last_chats[index - 1].get('id')
            if not chat_id:
                conversation.write("Invalid chat data.")
                self.set_status_with_input("Ready")
                return

        # No-op when the requested chat is already the current one: avoids a
        # redundant get_chat_parent_Id call and the "Changed to chat" block.
        if self.agent is not None and chat_id == self.agent.session_id:
            conversation.write("Already on this chat.")
            self.set_status_with_input("Ready")
            self.query_one("#input_box").focus()
            return

        if self.agent.running:
            conversation.write("Agent is currently running. Please wait.")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading with timer while changing chat (like Thinking)
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Loading...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True
        
        # Run change_chat using asyncio task to avoid blocking the UI
        asyncio.create_task(self._change_chat_async(conversation, chat_id))

    async def _change_chat_async(self, conversation, chat_id: str) -> None:
        """Async worker function to change chat."""
        try:
            # Single fetch: get_chat_messages hits the same endpoint as
            # get_chat_parent_Id and also carries currentId + full history.
            payload = await asyncio.to_thread(self.agent.client.get_chat_messages, chat_id)
            messages = _extract_ordered_chat_messages(payload)
            parent_message_id = None
            try:
                data = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(data, list) and data and isinstance(data[0], dict):
                    parent_message_id = data[0].get("currentId")
            except Exception:
                parent_message_id = None
            if parent_message_id is None:
                parent_message_id = await asyncio.to_thread(self.agent.client.get_chat_parent_Id, chat_id)
            self.agent.session_id = chat_id
            self.agent.parent_message_id = parent_message_id
            self.agent.previous_message_id = parent_message_id

            self._display_change_chat_result(conversation, chat_id, parent_message_id, messages)
        except Exception as e:
            try:
                from pathlib import Path as _Path
                _log_dir = _Path(__file__).parent.parent / "logs"
                _log_dir.mkdir(parents=True, exist_ok=True)
                with open(_log_dir / "error.log", 'w', encoding='utf-8') as file:
                    file.write(traceback.format_exc())
            except Exception as log_error:
                import sys
                print(f"Failed to write error log: {log_error}", file=sys.stderr)
            self._display_change_chat_error(conversation, str(e))

    def _replay_mention_envelope(self, conversation, envelope, plan_tag: str) -> None:
        """Replay a stored @-mention turn: prompt + Attached line + tool cards.

        Mirrors the live submit (original prompt line, ``Attached N file(s)``
        line) and renders each embedded tool result through the normal tool
        card path with its real result data (so e.g. read_file shows its
        line-count detail). Envelopes carry no ``arguments`` — derive the
        header path from ``result.path`` when present.
        """
        files_array, user_prompt = envelope
        if isinstance(user_prompt, str) and user_prompt.strip():
            parts = user_prompt.split("\n")
            conversation.write(f"> {plan_tag}{parts[0]}".rstrip())
            for ln in parts[1:]:
                conversation.write(f"> {ln}")
        names = []
        for item in files_array:
            try:
                path = item.get("result", {}).get("path") if isinstance(item, dict) else None
            except Exception:
                path = None
            if path:
                names.append(str(path))
        if names:
            conversation.write(f"[dim]Attached {len(names)} file(s): {escape(', '.join(names))}[/dim]")
        for item in files_array:
            try:
                if not isinstance(item, dict):
                    continue
                tool = item.get("tool", "unknown")
                result = item.get("result", {})
                if not isinstance(result, dict):
                    result = {}
                status = item.get("status", "success")
                args = {"path": result["path"]} if result.get("path") else {}
                self._on_agent_tool_start({"tool": tool, "arguments": args})
                self._on_agent_tool({
                    "tool": tool,
                    "arguments": args,
                    "status": status,
                    "result": result,
                })
            except Exception as item_err:
                Logger.warn(f"Skipping embedded mention result on chat switch: {item_err}")

    def _display_change_chat_result(self, conversation, chat_id: str, parent_message_id: str, messages=None) -> None:
        """Display change chat result in the UI thread, replaying history.

        User messages are written as-is; each assistant ``answer`` entry in
        ``content_list`` is parsed with the live parser and replayed through
        the same display path as live turns (tool cards + finished answer).
        """
        # Drop any transient live-turn state so replay starts clean.
        self._streaming_widget = None
        self._stream_buffer = ""
        self._active_tool_widget = None
        self.thinking_title = ""
        conversation.clear()
        conversation.write(f"Changed to chat: {chat_id}")
        if parent_message_id is not None:
            conversation.write(f"Parent message ID: {parent_message_id}")
        for msg in (messages or []):
            try:
                if not isinstance(msg, dict):
                    continue
                role = msg.get("role")
                if role == "user":
                    content = msg.get("content", "")
                    clean, was_plan = _strip_plan_artifacts(content)
                    plan_tag = "[Plan] " if was_plan else ""
                    if clean and "User answers:" in clean:
                        # Mirror the live answers echo, minus send-time artifacts.
                        ans_lines = clean.split("\n")
                        conversation.write(f"> (answers) {plan_tag}{ans_lines[0]}".rstrip())
                        for ln in ans_lines[1:]:
                            if ln.strip():
                                conversation.write(f"> {ln}")
                    elif clean:
                        envelope = _parse_mention_envelope(clean)
                        if envelope is not None:
                            self._replay_mention_envelope(conversation, envelope, plan_tag)
                        else:
                            summary = _summarize_tool_results(clean)
                            if summary is not None:
                                conversation.write(f"[dim]{escape(summary)}[/dim]")
                            else:
                                parts = clean.split("\n")
                                conversation.write(f"> {plan_tag}{parts[0]}".rstrip())
                                for ln in parts[1:]:
                                    conversation.write(f"> {ln}")
                    elif msg.get("files"):
                        try:
                            count = len(msg.get("files") or [])
                        except Exception:
                            count = 0
                        conversation.write(f"[dim]Attached {count} file(s)[/dim]")
                elif role == "assistant":
                    content_list = msg.get("content_list")
                    entries = content_list if isinstance(content_list, list) else []
                    # Legacy fallback: assistant text stored directly.
                    if not entries and isinstance(msg.get("content"), str) and msg.get("content").strip():
                        conversation.write(
                            f"[{FINISH_MARKER_STYLE}]\u2726[/{FINISH_MARKER_STYLE}] "
                            f"[{FINISH_BODY_STYLE}]{render_model_markup(msg.get('content'))}[/{FINISH_BODY_STYLE}]"
                        )
                        continue
                    for entry in entries:
                        try:
                            if not isinstance(entry, dict) or entry.get("phase") != "answer":
                                continue
                            raw = entry.get("content", "")
                            if not isinstance(raw, str) or not raw.strip():
                                continue
                            for action in _parse_stored_assistant_actions(raw):
                                tool = action.get("tool", "unknown")
                                args = action.get("arguments", {})
                                if not isinstance(args, dict):
                                    args = {}
                                if tool == "user_response":
                                    desc = args.get("description", "")
                                    if isinstance(desc, str) and desc:
                                        conversation.write(
                                            f"[{FINISH_MARKER_STYLE}]\u2726[/{FINISH_MARKER_STYLE}] "
                                            f"[{FINISH_BODY_STYLE}]{render_model_markup(desc)}[/{FINISH_BODY_STYLE}]"
                                        )
                                elif tool == "ask_questions":
                                    # History is read-only: render the questions as
                                    # static lines (never reopen the widget).
                                    qs = args.get("questions")
                                    q_lines = _format_static_questions(qs if isinstance(qs, list) else [])
                                    if q_lines:
                                        conversation.write("[bold #bc8cff]Questions[/]")
                                        for ln in q_lines:
                                            conversation.write(ln)
                                    else:
                                        self._on_agent_tool_start({"tool": tool, "arguments": args})
                                        self._on_agent_tool({
                                            "tool": tool,
                                            "arguments": args,
                                            "status": "success",
                                            "result": {},
                                        })
                                else:
                                    self._on_agent_tool_start({"tool": tool, "arguments": args})
                                    result_data = {}
                                    if tool == "todos" and isinstance(args.get("todos"), list):
                                        result_data = {"todos": args.get("todos")}
                                    self._on_agent_tool({
                                        "tool": tool,
                                        "arguments": args,
                                        "status": "success",
                                        "result": result_data,
                                    })
                        except Exception as entry_err:
                            Logger.warn(f"Skipping stored assistant entry on chat switch: {entry_err}")
            except Exception as msg_err:
                Logger.warn(f"Skipping stored message on chat switch: {msg_err}")
                continue
        self._reset_loading_status()
        # Focus the input box after completion
        self.query_one("#input_box").focus()
        self.call_after_refresh(self._scroll_to_bottom)

    def _display_change_chat_error(self, conversation, error_msg: str) -> None:
        """Display change chat error in the UI thread."""
        conversation.write(f"Error changing chat: {error_msg}")
        self._reset_loading_status()
        # Focus the input box after completion
        self.query_one("#input_box").focus()

    def _reset_loading_status(self) -> None:
        """Reset the loading status back to Ready."""
        self.timer_active = False
        self.set_status_with_input("Ready")

    

    def action_toggle_mode(self) -> None:
        """Toggle mode via Ctrl+T shortcut."""
        if self.agent is None:
            return
        new_mode = self.agent.toggle_mode()
        conversation = self.query_one("#conversation")
        conversation.write(f"[dim]Mode toggled to: '{new_mode}'[/dim]")
        # Force footer to update with new mode
        footer = self.query_one("#footer")
        footer.update(footer.render())
        self.call_after_refresh(self._scroll_to_bottom)

    def action_toggle_permission(self) -> None:
        """Toggle permission mode via Ctrl+Q shortcut."""
        if self.agent is None:
            return
        
        # Toggle the permission mode
        current_mode = self.agent.permission_mode
        new_mode = "auto" if current_mode == "read-only" else "read-only"
        self.agent.permission_mode = new_mode
        
        # conversation = self.query_one("#conversation")
        # conversation.write(f"[dim]Permission mode toggled: '{current_mode}' \u2192 '{new_mode}'[/dim]")
        
        # Refresh the footer to show the new permission mode
        footer = self.query_one("#footer")
        footer.update(footer.render())
        self.call_after_refresh(self._scroll_to_bottom)

    def action_cancel_agent(self) -> None:
        """Cancel the running agent via ESC key.
        
        - If agent is running: stop the current API completion on the server,
          cancel the asyncio task, write a cancellation notice to the conversation,
          reset status to Ready, and enable the input box.
        - If agent is not running: no-op.
        - If suggestions are visible, do nothing (let InputBox handle ESC for those).
        - If free-text question answering is active, ESC returns to the options.
        - If the questions widget is open, ESC dismisses it without a new run.
        """
        # If entering a free-text answer, ESC returns to the question options.
        if self.answering_question is not None:
            self._cancel_custom_answer_entry()
            return

        # If suggestions are visible, don't cancel agent - let InputBox handle ESC
        if self.suggestions.is_visible:
            return

        # If the questions widget somehow still has app-level ESC reach it,
        # dismiss it the same way as its own cancel path.
        if self.waiting_for_questions:
            try:
                questions_widget = self.query_one("#questions")
                self.on_questions_widget_cancelled(QuestionsWidget.Cancelled())
            except Exception:
                self.waiting_for_questions = False
                self.set_status_with_input("Ready")
            return

        # Same dismissal for the chats selector window if app-level ESC reaches it.
        if self.waiting_for_chats:
            try:
                if isinstance(self.screen, ChatsScreen):
                    self.pop_screen()
            except Exception:
                pass
            self.waiting_for_chats = False
            self.set_status_with_input("Ready")
            return

        if self.agent is None or not self.agent.running:
            return

        # Stop the elapsed timer so the status bar doesn't show "(Xs)" during cancellation
        status_bar = self.query_one("#status")
        status_bar.stop_elapsed_timer()
        self.timer_active = False

        # Directly set the status bar text and force a refresh
        # This bypasses set_status() to avoid any guard logic issues
        status_bar.status_text = "Canceling....."
        status_bar.elapsed_active = False
        if not status_bar.spinner_active:
            status_bar.spinner_active = True
            status_bar.timer = status_bar.set_interval(0.1, status_bar.advance_spinner)
        status_bar.refresh(repaint=True)
        
        # Update window title
        self._update_window_title("Canceling.....")

        # Set canceling flag to block any subsequent agent callbacks
        self.is_canceling = True

        conversation = self.query_one("#conversation")

        # 1. Stop the current API completion on the server (run in background thread to avoid UI freeze)
        if self.agent.client and self.agent.session_id and self.agent.parent_message_id:
            session_id = self.agent.session_id
            prev_msg_id = self.agent.previous_message_id
            parent_msg_id = self.agent.parent_message_id
            client = self.agent.client
            asyncio.create_task(self._stop_completion_and_reset_canceling(client, session_id, prev_msg_id, parent_msg_id))

        # 2. Kill any active foreground shell process and all background processes
        kill_active_foreground_process()
        kill_all_background_processes()

        # 3. Cancel the asyncio task (triggers finally block which sets running=False)
        self.agent.cancel()

        # 3. Hide the tool permission widget if visible
        try:
            permission_widget = self.query_one("#tool_permission")
            permission_widget.remove_class("visible")
        except Exception:
            pass

        # 4. Finalize the active tool card so its spinner stops pulsing
        if self._active_tool_widget is not None:
            conversation.finalize_tool(
                self._active_tool_widget,
                ["[red]\u2717[/red] [dim]Canceled by user[/dim]"],
                "error",
            )
            self._active_tool_widget = None
        # Drop any transient activity line left by an in-flight tool.
        self._clear_tool_activity()

        # 5. Write cancellation notice to the conversation
        conversation.write("[bold #ff9966]\u2718 Request canceled by user[/bold #ff9966]")

        # 6. Reset all agent-related state
        self.waiting_for_agent_response = False
        self.waiting_for_tool_permission = False
        self.waiting_for_questions = False
        self.waiting_for_chats = False
        self.answering_question = None
        self.timer_active = False
        self.thinking_title = ""
        # Clean up any in-progress streaming widget
        if self._streaming_widget is not None:
            conversation.write_stream_end(self._streaming_widget, self._stream_buffer)
            self._streaming_widget = None
            self._stream_buffer = ""

        # 6. Reset status to Ready (is_canceling is cleared by _stop_completion_and_reset_canceling)
        self.set_status_with_input("Ready")

        # 7. Focus input box
        input_box = self.query_one("#input_box")
        input_box.focus()

        self.call_after_refresh(self._scroll_to_bottom)

    def handle_permission_command(self, conversation) -> None:
        """Handle the /permission command to toggle between auto and read-only permission modes."""
        if self.agent is None:
            conversation.write("Agent not initialized.")
            return
        
        # Toggle the permission mode
        current_mode = self.agent.permission_mode
        new_mode = "auto" if current_mode == "read-only" else "read-only"
        self.agent.permission_mode = new_mode
        
        conversation.write(f"Permission mode changed from '{current_mode}' to '{new_mode}'")
        
        # Refresh the footer to show the new permission mode
        footer = self.query_one("#footer")
        footer.update(footer.render())

    def handle_me_command(self, conversation) -> None:
        """Handle the /Me command to display current user info."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading while fetching
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Loading...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._fetch_and_display_me_async(conversation))

    async def _fetch_and_display_me_async(self, conversation) -> None:
        """Async worker to fetch user info via Me()."""
        try:
            result = await asyncio.to_thread(self.agent.client.Me)
            self._display_me_result(conversation, result)
        except Exception as e:
            self._display_me_error(conversation, str(e))

    def _display_me_result(self, conversation, data) -> None:
        """Display user info extracted from Me() response."""
        if not isinstance(data, dict):
            conversation.write("Unexpected response format from Me().")
            self._reset_loading_status()
            self.query_one("#input_box").focus()
            return

        user_id = data.get('id', 'N/A')
        name = data.get('name', 'N/A')
        email = data.get('email', 'N/A')

        conversation.write("[bold cyan]User Info:[/bold cyan]")
        conversation.write(f"  [dim]ID:[/dim]    {user_id}")
        conversation.write(f"  [dim]Name:[/dim]  {name}")
        conversation.write(f"  [dim]Email:[/dim] {email}")

        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_me_error(self, conversation, error_msg: str) -> None:
        """Display error for /Me command."""
        conversation.write(f"Error fetching user info: {error_msg}")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_change_token_command(self, conversation, token: str, refresh_token: str = None) -> None:
        """Handle the /change_token command: replace the active account and recreate the client.

        ``cookies.json`` is an array of account objects; this replaces the
        first (active) entry with the supplied access/refresh pair and keeps
        the remaining accounts intact.
        """
        try:
            from app.agent.configData import load_accounts, save_accounts, _clean_account

            accounts = load_accounts()
            replacement = _clean_account(
                {
                    'access_token': token,
                    'refresh_token': refresh_token or '',
                    # A new account has not solved a captcha yet.
                    'x5sec': '',
                }
            )
            if accounts:
                accounts[0] = replacement
            else:
                accounts = [replacement]

            if save_accounts(accounts):
                conversation.write("Token saved to cookies.json (active account replaced)")
            else:
                conversation.write("Failed to save cookies to file.")
                self.set_status_with_input("Ready")
                return

            # Recreate client with new cookies
            if self.agent:
                self.agent.client = create_client()
                self.agent.session_id = None
                self.agent.parent_message_id = None
                conversation.write("Client recreated with new token. New chat session will be created on next message.")
            else:
                conversation.write("Agent not initialized. Token saved but client not recreated.")

            self.set_status_with_input("Ready")
        except Exception as e:
            conversation.write(f"Error changing token: {e}")
            self.set_status_with_input("Ready")

    def handle_tokens_command(self, conversation) -> None:
        """Handle /tokens: show each account's expiry and whether it can be renewed."""
        from app.agent.configData import load_accounts, get_token_expiry

        accounts = load_accounts()
        count = len(accounts)
        conversation.write(f"Available tokens: {count}")
        if not count:
            self.set_status_with_input("Ready")
            return

        now = int(time.time())
        for i, account in enumerate(accounts, 1):
            tok = account.get('access_token') or ''
            exp = get_token_expiry(tok)
            if exp is None:
                state = "unknown expiry"
            elif exp <= now:
                state = f"[red]expired[/red]"
            else:
                state = f"expires in {(exp - now) // 3600}h"
            has_refresh = bool(account.get('refresh_token'))
            renewable = "[green]renewable[/green]" if has_refresh else "[yellow]no refresh token[/yellow]"
            has_captcha = " [dim]+x5sec[/dim]" if account.get('x5sec') else ""
            marker = " [dim](active)[/dim]" if i == 1 else ""
            conversation.write(f"  {i}. {state}, {renewable}{has_captcha}{marker}")
        self.set_status_with_input("Ready")

    def handle_refresh_token_command(self, conversation) -> None:
        """Handle /refresh_token: renew the access token from the stored refresh token."""
        from app.agent.configData import get_active_refresh_token

        if not get_active_refresh_token():
            conversation.write(
                "[yellow]No refresh token stored. Add one with "
                "`/add_token <access_token> <refresh_token>`.[/yellow]"
            )
            self.set_status_with_input("Ready")
            return

        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Refreshing token...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._refresh_token_async(conversation))

    async def _refresh_token_async(self, conversation) -> None:
        """Async worker: call the auth refresh endpoint off the UI thread."""
        from app.agent.configData import refresh_access_token

        try:
            result = await asyncio.to_thread(refresh_access_token)
        except Exception as e:
            result = None
            conversation.write(f"[red]Token refresh failed: {e}[/red]")
        else:
            if result:
                conversation.write("[green]Access token refreshed.[/green]")
                if result.get('email'):
                    conversation.write(f"  [dim]Account:[/dim] {result['email']}")
                if result.get('name'):
                    conversation.write(f"  [dim]Name:[/dim]    {result['name']}")
                if self.agent and self.agent.client:
                    self.agent.client._apply_token(result['access_token'])
                    conversation.write("  [dim]Client updated in place.[/dim]")
            else:
                conversation.write(
                    "[red]Refresh failed.[/red] The stored refresh token was rejected "
                    "or the network call failed — add a fresh pair with "
                    "`/add_token <access_token> <refresh_token>`."
                )

        self._reset_loading_status()
        self.query_one("#input_box").focus()

    # Mapping of prompt choice numbers/names to their markdown file names.
    # Single source of truth lives in app.agent.module; kept here as an alias
    # for backward compatibility with existing callers/tests.
    SYSTEM_PROMPT_FILES = _MODULE_PROMPT_FILES

    def handle_update_system_prompt_command(self, conversation, prompt_choice: str) -> None:
        """Handle the /update_system_prompt command to update system prompt from a selected file."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        prompt_choice = prompt_choice.lower().strip()
        if prompt_choice not in self.SYSTEM_PROMPT_FILES:
            conversation.write("[yellow]Unknown choice. Use: 1=software_engineer, 2=cyber_security[/yellow]")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading while updating
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Updating...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._update_system_prompt_async(conversation, prompt_choice))

    async def _update_system_prompt_async(self, conversation, prompt_choice: str) -> None:
        """Async worker to read the selected system prompt file and update the system prompt."""
        try:
            # Resolve through the shared helper so manual + auto paths agree.
            system_prompt_path = get_system_prompt_path(prompt_choice)
            prompt_filename = system_prompt_path.name
            # Compose rather than read the file raw, otherwise this would wipe
            # the MCP section from the account's system prompt.
            instruction = compose_system_prompt(prompt_choice)

            # Call the API to update system prompt
            result = await asyncio.to_thread(
                self.agent.client.update_system_prompt,
                instruction
            )
            await asyncio.to_thread(
                self.agent.client.update_settings
            )
            # Remember the choice so token rotation reuses the same persona.
            try:
                if self.agent is not None:
                    if hasattr(self.agent, "set_system_prompt_choice"):
                        self.agent.set_system_prompt_choice(prompt_choice)
                    else:
                        self.agent.system_prompt_choice = prompt_choice
                    self.agent.system_prompt = instruction
                    # Record the signature so the next /mcp does not re-upload.
                    self.agent.system_prompt_mcp_signature = mcp_prompt_signature()
            except Exception:
                pass
            self._display_update_system_prompt_result(conversation, result, prompt_filename)
        except FileNotFoundError:
            self._display_update_system_prompt_error(conversation, f"{system_prompt_path} not found")
        except Exception as e:
            self._display_update_system_prompt_error(conversation, str(e))

    def _display_update_system_prompt_result(self, conversation, data, prompt_filename: str) -> None:
        """Display update system prompt result in the UI thread."""
        if isinstance(data, dict) and data.get('success', False):
            conversation.write(f"[green]System prompt updated successfully ({prompt_filename}).[/green]")
        else:
            conversation.write(f"[yellow]System prompt update response: {data}[/yellow]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_update_system_prompt_error(self, conversation, error_msg: str) -> None:
        """Display error for /update_system_prompt command."""
        conversation.write(f"[red]Error updating system prompt: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_remove_chat_command(self, conversation, chat_identifier: str) -> None:
        """Handle the /remove_chat command to delete a specific chat by ID or index."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        # Resolve identifier to actual chat_id
        target_chat_id = chat_identifier
        if chat_identifier.isdigit():
            index = int(chat_identifier)
            if not self.last_chats:
                conversation.write("No chats loaded. Please run /chats first.")
                self.set_status_with_input("Ready")
                return
            if index < 1 or index > len(self.last_chats):
                conversation.write(f"Invalid number. Please enter a number between 1 and {len(self.last_chats)}.")
                self.set_status_with_input("Ready")
                return
            target_chat_id = self.last_chats[index - 1].get('id')
            if not target_chat_id:
                conversation.write("Invalid chat data.")
                self.set_status_with_input("Ready")
                return

        # Prevent removing the currently active chat
        if self.agent.session_id and target_chat_id == self.agent.session_id:
            conversation.write("Cannot remove the current active chat.")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Removing...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._remove_chat_async(conversation, target_chat_id))

    async def _remove_chat_async(self, conversation, chat_id: str) -> None:
        """Async worker to delete a single chat."""
        try:
            await asyncio.to_thread(self.agent.client.delete_chat, chat_id)
            self._display_remove_chat_result(conversation, chat_id)
        except Exception as e:
            self._display_remove_chat_error(conversation, str(e))

    def _display_remove_chat_result(self, conversation, chat_id: str) -> None:
        """Display successful chat removal."""
        conversation.write(f"[green]Chat removed: {chat_id}[/green]")
        # Invalidate cached list so indices stay accurate
        self.last_chats = []
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_remove_chat_error(self, conversation, error_msg: str) -> None:
        """Display chat removal error."""
        conversation.write(f"[red]Error removing chat: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_remove_chats_command(self, conversation) -> None:
        """Handle the /remove_chats command to delete all chats."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Removing all chats...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._remove_all_chats_async(conversation))

    async def _remove_all_chats_async(self, conversation) -> None:
        """Async worker to delete all chats via DELETE /api/v2/chats/."""
        try:
            data = await asyncio.to_thread(self.agent.client.delete_all_chats)
            self._display_remove_chats_result(conversation, data)
        except Exception as e:
            self._display_remove_chats_error(conversation, str(e))

    def _display_remove_chats_result(self, conversation, data) -> None:
        """Display bulk chat removal result and reset local session state."""
        success = False
        if isinstance(data, dict):
            success = bool(data.get('success', False) or data.get('data', {}).get('status', False))
        if success:
            conversation.write("[green]All chats removed successfully.[/green]")
        else:
            conversation.write(f"[yellow]Delete-all response: {data}[/yellow]")
        # All server-side chats are gone, including the active one, so reset
        # the local session. A fresh chat will be created on the next message.
        if self.agent is not None:
            self.agent.session_id = None
            self.agent.parent_message_id = None
            self.agent.previous_message_id = None
            try:
                self.agent.total_tokens = 0
            except Exception:
                pass
        # Invalidate cached list
        self.last_chats = []
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_remove_chats_error(self, conversation, error_msg: str) -> None:
        """Display bulk chat removal error."""
        conversation.write(f"[red]Error removing chats: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_mode_command(self, conversation) -> None:
        """Handle the /mode command to toggle between normal and thinking modes."""
        if self.agent is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        new_mode = self.agent.toggle_mode()
        conversation.write(f"Mode changed to: '{new_mode}'. New client created with updated mode.")
        footer = self.query_one("#footer")
        footer.update(footer.render())
        self.set_status_with_input("Ready")

    def toggle_plan_mode(self) -> None:
        """Toggle user-owned plan mode (shared by /plan and the TAB key).

        Plan mode is toggled ONLY here (and only while the agent is idle).
        The model has no tool for it and must never change it by itself.
        """
        conversation = self.query_one("#conversation")
        if self.agent is not None and self.agent.running:
            conversation.write("Agent is currently running. Please wait.")
            self.set_status_with_input("Ready")
            return

        new_state = set_plan_mode(not is_plan_mode())
        conversation.write(
            f"Plan mode: {'ON' if new_state else 'OFF'}."
            + (" Read-only planning: the agent researches and plans without writing, asking only if a real blocker appears." if new_state else "")
        )
        footer = self.query_one("#footer")
        footer.update(footer.render())
        self.set_status_with_input("Ready")

    def on_input_box_toggle_plan_requested(self, event: InputBox.TogglePlanRequested) -> None:
        """Handle the TAB key in the input box: toggle plan mode."""
        self.toggle_plan_mode()
        try:
            self.query_one("#input_box").focus()
        except Exception:
            pass

    def handle_plan_command(self, conversation) -> None:
        """Handle the /plan command to toggle user-owned plan mode."""
        self.toggle_plan_mode()

    def handle_current_chat_command(self, conversation) -> None:
        """Handle the /current_chat command to display current chat ID, parent message ID, and title."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        if not self.agent.session_id:
            conversation.write("No active chat session. Start a conversation first.")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading while fetching
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Loading...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._fetch_and_display_current_chat_async(conversation))

    async def _fetch_and_display_current_chat_async(self, conversation) -> None:
        """Async worker to fetch current chat info."""
        try:
            chat_id = self.agent.session_id
            parent_message_id = self.agent.parent_message_id
            history = await asyncio.to_thread(self.agent.client.get_chat_history, chat_id)
            title = history.get("data", {}).get("title", "N/A")
            self._display_current_chat_result(conversation, chat_id, parent_message_id, title)
        except Exception as e:
            self._display_current_chat_error(conversation, str(e))

    def _display_current_chat_result(self, conversation, chat_id: str, parent_message_id, title: str) -> None:
        """Display current chat info in the UI thread."""
        conversation.write("[bold cyan]Current Chat:[/bold cyan]")
        conversation.write(f"  [dim]Chat ID:[/dim]           {chat_id}")
        conversation.write(f"  [dim]Parent Message ID:[/dim] {parent_message_id if parent_message_id else 'N/A'}")
        conversation.write(f"  [dim]Title:[/dim]             {title}")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_current_chat_error(self, conversation, error_msg: str) -> None:
        """Display error for /current_chat command."""
        conversation.write(f"[red]Error fetching current chat info: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_new_command(self, conversation) -> None:
        """Handle the /new command to create a new chat session on the server."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        if self.agent.running:
            conversation.write("Agent is currently running. Please wait.")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading while creating new chat
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Creating new chat...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._create_new_chat_async(conversation))

    async def _create_new_chat_async(self, conversation) -> None:
        """Async worker to create a new chat session on the server."""
        try:
            new_chat_id = await asyncio.to_thread(self.agent.client.create_chat)
            self.agent.session_id = new_chat_id
            self.agent.parent_message_id = None
            self.agent.total_tokens = 0
            self._display_new_chat_result(conversation, new_chat_id)
        except Exception as e:
            self._display_new_chat_error(conversation, str(e))

    def _display_new_chat_result(self, conversation, chat_id: str) -> None:
        """Display new chat result in the UI thread."""
        conversation.clear()
        conversation.write(f"[green]New chat created: {chat_id}[/green]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_new_chat_error(self, conversation, error_msg: str) -> None:
        """Display new chat error."""
        conversation.write(f"[red]Error creating new chat: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_download_history_command(self, conversation) -> None:
        """Handle the /download_history command to download current chat messages to a JSON file."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        if not self.agent.session_id:
            conversation.write("No active chat session. Start a conversation first.")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading while downloading
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Downloading...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._download_history_async(conversation))

    async def _download_history_async(self, conversation) -> None:
        """Async worker to fetch and save chat messages."""
        try:
            chat_id = self.agent.session_id
            messages = await asyncio.to_thread(self.agent.client.get_chat_messages, chat_id)
            file_path = f"{chat_id}_messages.json"
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(messages, f, indent=2, ensure_ascii=False)
            messages=messages.get("data")[0].get('chat')['messages']
            self._display_download_history_result(conversation, chat_id, file_path, len(messages))
        except Exception as e:
            self._display_download_history_error(conversation, str(e))

    def _display_download_history_result(self, conversation, chat_id: str, file_path: str, count: int) -> None:
        """Display download history result in the UI thread."""
        conversation.write(f"[green]Downloaded {count} message(s) to {file_path}[/green]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_download_history_error(self, conversation, error_msg: str) -> None:
        """Display download history error."""
        conversation.write(f"[red]Error downloading history: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_download_all_chats_command(self, conversation) -> None:
        """Handle the /download_all_chats command to download all chats with full history."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading while downloading
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Downloading all chats...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._download_all_chats_async(conversation))

    async def _download_all_chats_async(self, conversation) -> None:
        """Async worker to fetch and save all chats with full history."""
        try:
            all_chats_data = await asyncio.to_thread(self.agent.client.fetch_all_chats)
            file_path = "all_chats.json"
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(all_chats_data, f, indent=2, ensure_ascii=False)
            chats = all_chats_data.get("data", [])
            self._display_download_all_chats_result(conversation, file_path, len(chats))
        except Exception as e:
            self._display_download_all_chats_error(conversation, str(e))

    def _display_download_all_chats_result(self, conversation, file_path: str, count: int) -> None:
        """Display download all chats result in the UI thread."""
        conversation.write(f"[green]Downloaded {count} chat(s) with full history to {file_path}[/green]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_download_all_chats_error(self, conversation, error_msg: str) -> None:
        """Display download all chats error."""
        conversation.write(f"[red]Error downloading all chats: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_upload_chat_command(self, conversation, chat_path: str) -> None:
        """Handle the /upload_chat command to upload a chat JSON file to the server."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return

        # Validate file exists
        resolved_path = os.path.abspath(os.path.join(os.getcwd(), chat_path))
        if not os.path.isfile(resolved_path):
            conversation.write(f"[red]File not found: {chat_path}[/red]")
            self.set_status_with_input("Ready")
            return

        # Set status to Loading while uploading
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Uploading...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._upload_chat_async(conversation, resolved_path))

    async def _upload_chat_async(self, conversation, file_path: str) -> None:
        """Async worker to upload a chat file."""
        try:
            result = await asyncio.to_thread(self.agent.client.upload_chat, file_path)
            self._display_upload_chat_result(conversation, file_path, result)
        except Exception as e:
            self._display_upload_chat_error(conversation, str(e))

    def _display_upload_chat_result(self, conversation, file_path: str, data) -> None:
        """Display upload chat result in the UI thread."""
        if isinstance(data, dict) and data.get('success', False):
            upload_data = data.get('data', {})
            succeeded = upload_data.get('success', [])
            failed = upload_data.get('failed', [])
            conversation.write(f"[green]Chat uploaded successfully from: {os.path.basename(file_path)}[/green]")
            if succeeded:
                conversation.write(f"  [dim]Imported chat IDs:[/dim] {', '.join(succeeded)}")
            if failed:
                conversation.write(f"  [yellow]Failed IDs:[/yellow] {', '.join(failed)}")
        else:
            conversation.write(f"[yellow]Upload response: {data}[/yellow]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_upload_chat_error(self, conversation, error_msg: str) -> None:
        """Display upload chat error."""
        conversation.write(f"[red]Error uploading chat: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_attach_command(self, conversation, image_path: str) -> None:
        """Handle the /attach command to upload an image and queue it for the next prompt."""
        if self.agent is None or self.agent.client is None:
            conversation.write("Agent not initialized.")
            return

        # Resolve path relative to workspace or CWD
        if not os.path.isabs(image_path):
            workspace = getattr(self.state, 'workspace', '.') if hasattr(self, 'state') else '.'
            image_path = os.path.join(workspace, image_path)
        resolved_path = os.path.abspath(image_path)

        if not os.path.isfile(resolved_path):
            conversation.write(f"[red]File not found: {image_path}[/red]")
            return

        # Set status to Uploading
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Uploading image...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True

        asyncio.create_task(self._attach_image_async(conversation, resolved_path))

    async def _attach_image_async(self, conversation, file_path: str) -> None:
        """Async worker to upload an image and attach it."""
        try:
            file_obj = await asyncio.to_thread(self.agent.attach_file, file_path)
            self._display_attach_result(conversation, file_obj)
        except Exception as e:
            Logger.error(f"Attach failed: {e}")
            Logger.error(traceback.format_exc())
            self._display_attach_error(conversation, str(e))
        finally:
            # Ensure input is re-focused after upload completes
            self.query_one("#input_box").focus()

    def _display_attach_result(self, conversation, file_obj: dict) -> None:
        """Display attach success."""
        name = file_obj.get('name', 'unknown')
        size = file_obj.get('size', 0)
        url = file_obj.get('url', '')
        count = len(self.agent.pending_files) if self.agent else 0
        conversation.write(f"[green]✓ Image attached: {name}[/green]")
        conversation.write(f"  [dim]Size: {size} bytes[/dim]")
        if url:
            conversation.write(f"  [dim]URL: {url}[/dim]")
        conversation.write(f"  [dim]Pending attachments: {count}[/dim]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def _display_attach_error(self, conversation, error_msg: str) -> None:
        """Display attach error."""
        conversation.write(f"[red]Error attaching image: {error_msg}[/red]")
        self._reset_loading_status()
        self.query_one("#input_box").focus()

    def handle_attachments_command(self, conversation) -> None:
        """Handle the /attachments command to list pending attachments."""
        if self.agent is None:
            conversation.write("Agent not initialized.")
            return
        pending = self.agent.pending_files
        if not pending:
            conversation.write("[dim]No pending attachments. Use /attach <path> to add one.[/dim]")
            return
        conversation.write(f"[bold cyan]{len(pending)} pending attachment(s):[/bold cyan]")
        for i, f in enumerate(pending, 1):
            name = f.get('name', 'unknown')
            size = f.get('size', 0)
            conversation.write(f"  [yellow]{i}.[/yellow] {name} [dim]({size} bytes)[/dim]")

    def handle_clear_attachments_command(self, conversation) -> None:
        """Handle the /clear_attachments command to remove all pending attachments."""
        if self.agent is None:
            conversation.write("Agent not initialized.")
            return
        count = len(self.agent.pending_files)
        self.agent.clear_pending_files()
        conversation.write(f"[green]Cleared {count} pending attachment(s).[/green]")

    INIT_BOOTSTRAP_PROMPT = (
        "Analyze this workspace and create or refresh the QWEN.md project reference file "
        "at the workspace root. Steps: (1) discover the project — current_path, list_directory "
        "the root, glob/grep_search for entry points, configs, and build/test files, and read the "
        "key ones; (2) check whether QWEN.md already exists at the workspace root — if it does, "
        "read it and update/refresh its sections, preserving anything still accurate; if not, "
        "create it with write_file; (3) write it with these sections: project overview, "
        "stack + build/run/verify commands, architecture map (entry points, major directories), "
        "conventions, and gotchas an agent would otherwise miss. Keep it compact — every line "
        "must earn its place. When done, verify the file reads back correctly and finish with "
        "a short summary of what was written."
    )

    def handle_init_command(self, conversation) -> None:
        """Handle the /init command to analyze the workspace and (re)build QWEN.md."""
        if self.agent is None:
            conversation.write("Agent not initialized.")
            self.set_status_with_input("Ready")
            return
        if self.agent.running:
            conversation.write("Agent is currently running. Please wait.")
            self.set_status_with_input("Ready")
            return
        conversation.write("[bold cyan]Analyzing workspace to build QWEN.md...[/bold cyan]")
        self.start_agent(self.INIT_BOOTSTRAP_PROMPT)

    def _report_mcp_prompt_sync(self, conversation) -> None:
        """Push the composed system prompt after an MCP change and report it.

        Runs the upload off the UI loop. When a run is in flight the wrapper
        defers it, so the message tells the user it will apply afterwards.
        """
        agent = self.agent
        if agent is None or agent.client is None:
            return
        try:
            outcome = agent.refresh_system_prompt()
        except Exception as exc:  # noqa: BLE001
            conversation.write(f"[yellow]Could not update the system prompt: {escape(str(exc))}[/]")
            return

        reason = outcome.get("reason")
        if reason == "updated":
            tools = len(_mcp_tool_names())
            conversation.write(
                f"[green]System prompt updated[/] [dim]({tools} MCP tool(s) baked in)[/]"
            )
        elif reason == "deferred":
            conversation.write(
                "[yellow]System prompt update queued[/] [dim](applies when the current run finishes)[/]"
            )
        elif reason == "unchanged":
            conversation.write("[dim]System prompt already up to date.[/dim]")
        elif reason == "error":
            conversation.write(
                f"[yellow]System prompt update failed: {escape(str(outcome.get('error')))}[/]"
            )

    def handle_mcp_command(self, conversation, args=None) -> None:
        """Handle /mcp: show status, or reload/start/stop the servers.

        Local-only command: it never calls the Qwen API, so it is not in
        TOKEN_REQUIRED_COMMANDS.
        """
        from app.agent.mcp_client import get_mcp_manager, start_mcp, stop_mcp, MCP_CONFIG_PATH

        args = args or []
        action = args[0].lower() if args else ""

        def _render(manager) -> None:
            status = manager.status()
            conversation.write("[bold #bc8cff]MCP servers[/]")
            conversation.write(f"[dim]Config: {status['config_path']}[/]")
            if not status["servers"]:
                conversation.write(
                    "[yellow]No servers configured.[/] Copy "
                    "[#6a9955]config/mcp.example.json[/] to "
                    "[#6a9955]config/mcp.json[/] and edit it."
                )
                return
            connected = set(status["connected"])
            for name in status["servers"]:
                if name in connected:
                    conversation.write(f"  [green]\u2713[/] {name} [dim](connected)[/]")
                elif name in status["errors"]:
                    conversation.write(
                        f"  [red]\u2717[/] {name} [dim]{escape(status['errors'][name])}[/]"
                    )
                else:
                    conversation.write(f"  [dim]\u25cb[/] {name} [dim](not connected)[/]")

            tools = manager.list_tools()
            if tools:
                conversation.write(f"[bold #bc8cff]Tools ({len(tools)})[/]")
                for info in sorted(tools.values(), key=lambda t: t.qualified_name):
                    tag = " [green](read-only)[/]" if info.read_only else ""
                    summary = " ".join((info.description or "").split())[:70]
                    conversation.write(
                        f"  [#6a9955]{escape(info.qualified_name)}[/]{tag}"
                        + (f" [dim]{escape(summary)}[/]" if summary else "")
                    )

        if action in ("reload", "restart", "start"):
            conversation.write("[bold cyan]Connecting MCP servers...[/bold cyan]")
            self.set_status_with_input("Loading...")
            try:
                stop_mcp()
                manager = start_mcp()
                _render(manager)
                self._report_mcp_prompt_sync(conversation)
            except Exception as exc:  # noqa: BLE001
                conversation.write(f"[red]MCP start failed: {escape(str(exc))}[/]")
            finally:
                self._reset_loading_status()
                self.query_one("#input_box").focus()
            return

        if action == "stop":
            stop_mcp()
            conversation.write("[yellow]MCP servers stopped.[/yellow]")
            self._report_mcp_prompt_sync(conversation)
            self.set_status_with_input("Ready")
            return

        if action:
            conversation.write(
                "Usage: [bold]/mcp[/] (status) or [bold]/mcp reload|start|stop[/]"
            )
            self.set_status_with_input("Ready")
            return

        _render(get_mcp_manager())
        self.set_status_with_input("Ready")

    def handle_register_account_command(self, conversation) -> None:
        """Handle the /register_account command to create a new Qwen account."""
        conversation.write("[bold cyan]Starting account registration...[/bold cyan]")
        conversation.write("[dim]This may take a few minutes (email creation, signup, activation).[/dim]")
        status_bar = self.query_one("#status")
        status_bar.start_elapsed_timer("Registering account...")
        self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True
        asyncio.create_task(self._register_account_async(conversation))

    async def _register_account_async(self, conversation) -> None:
        """Async worker to run QwenAccountCreator in a background thread."""
        try:
            # Reuse the remembered persona so new accounts match manual choice.
            try:
                remembered_choice = getattr(self.agent, "system_prompt_choice", "1") or "1"
            except Exception:
                remembered_choice = "1"

            def _run_creation(choice=remembered_choice):
                creator = QwenAccountCreator()
                return creator.create_full_account(
                    email_activation_wait=240,
                    email_poll_interval=10,
                    captcha_port=8765,
                    interactive_captcha=True,
                    system_prompt_choice=choice,
                )

            result = await asyncio.to_thread(_run_creation)
            self._display_register_account_result(conversation, result)
        except Exception as e:
            conversation.write(f"[red]Account registration failed: {e}[/red]")
            self._reset_loading_status()
            self.query_one("#input_box").focus()

    def _display_register_account_result(self, conversation, result: dict) -> None:
        """Display the registration result in the conversation."""
        if result.get("success"):
            conversation.write("[bold green]Account created and activated successfully![/bold green]")
            conversation.write(f"  Email:    [yellow]{result.get('email', 'N/A')}[/yellow]")
            conversation.write(f"  Username: [yellow]{result.get('qwen_username', 'N/A')}[/yellow]")
            conversation.write(f"  Password: [yellow]{result.get('qwen_password', 'N/A')}[/yellow]")
            if result.get("cookies"):
                conversation.write(f"  Cookies:  [dim]{len(result['cookies'])} entries captured[/dim]")
                # Append the token (and its refresh token) to cookies.json
                token = result["cookies"].get("token")
                refresh = result["cookies"].get("refresh_token")
                if token:
                    if add_token(token, refresh):
                        count = get_token_count()
                        conversation.write(f"  [green]Token appended to cookies.json. Total tokens: {count}[/green]")
                        if refresh:
                            conversation.write("  [green]Refresh token stored — access token can be renewed.[/green]")
                        else:
                            conversation.write(
                                "  [yellow]No refresh token captured; this token cannot be renewed.[/yellow]"
                            )
                        if count == 1 and self.agent is not None:
                            # First token ever: the current client was created without
                            # cookies, so recreate it to load the new token.
                            try:
                                self.agent.client = create_client(mode=self.agent.mode, model=self.agent.model)
                                conversation.write("  [green]Client recreated to use the new token.[/green]")
                            except Exception as e:
                                conversation.write(f"  [red]Failed to recreate client: {e}[/red]")
                    else:
                        conversation.write("  [red]Failed to save token to cookies.json.[/red]")
                else:
                    conversation.write("  [yellow]No token found in session cookies.[/yellow]")
        else:
            conversation.write("[bold red]Account registration failed.[/bold red]")
            errors = result.get("errors", [])
            for err in errors:
                conversation.write(f"  [red]\u2022 {err}[/red]")
            stages = result.get("stages", {})
            conversation.write(f"  [dim]Stages completed: {stages}[/dim]")

        self._reset_loading_status()
        self.query_one("#input_box").focus()

    async def _stop_completion_and_reset_canceling(self, client, session_id, prev_msg_id, parent_msg_id) -> None:
        """Run StopSendingPrompt in a background thread, then clear the canceling flag."""
        try:
            await asyncio.to_thread(client.StopSendingPrompt, session_id, prev_msg_id)
            await asyncio.to_thread(client.StopSendingPrompt, session_id, parent_msg_id)
        except Exception as e:
            Logger.error(f"Failed to stop completion on server: {e}")
        finally:
            self.is_canceling = False

    def _apply_canceling_status(self) -> None:
        """Apply the canceling status after any pending callbacks have been processed."""
        self.set_status_with_input("Canceling.....")

    def _scroll_to_bottom(self) -> None:
        """Scroll the scrollable area to the bottom."""
        scrollable = self.query_one("#scrollable_area")
        scrollable.scroll_end(animate=False)
