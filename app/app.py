"""MainApp: the Textual application shell (lifecycle, input, dispatch)."""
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
from app.agent_callbacks import AgentCallbacksMixin
from app.commands.chat import ChatCommandsMixin
from app.commands.misc import MiscCommandsMixin
from app.commands.tokens import TokenCommandsMixin


class MainApp(AgentCallbacksMixin, ChatCommandsMixin, TokenCommandsMixin, MiscCommandsMixin, App):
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
        self._reasoning_widget = None  # Body widget of the live reasoning block
        self._reasoning_buffer = ""  # Accumulated streamed reasoning text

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
        self.state.model="qwen4-max"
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
            'on_model_fallback': self._on_model_fallback,
            'on_stream_text': self._on_agent_stream_text,
            'on_reasoning_start': self._on_reasoning_start,
            'on_reasoning_chunk': self._on_reasoning_chunk,
            'on_reasoning_end': self._on_reasoning_end,
            'on_reasoning_full': self._on_reasoning_full,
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
        elif cmd == "reasoning":
            self.handle_reasoning_command(conversation, parts[1] if len(parts) > 1 else None)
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
        # Finalize a partially streamed reasoning block (keep the text).
        self._finalize_reasoning_block()

        # 6. Reset status to Ready (is_canceling is cleared by _stop_completion_and_reset_canceling)
        self.set_status_with_input("Ready")

        # 7. Focus input box
        input_box = self.query_one("#input_box")
        input_box.focus()

        self.call_after_refresh(self._scroll_to_bottom)


    # Mapping of prompt choice numbers/names to their markdown file names.
    # Single source of truth lives in app.agent.module; kept here as an alias
    # for backward compatibility with existing callers/tests.
    SYSTEM_PROMPT_FILES = _MODULE_PROMPT_FILES


    def on_input_box_toggle_plan_requested(self, event: InputBox.TogglePlanRequested) -> None:
        """Handle the TAB key in the input box: toggle plan mode."""
        self.toggle_plan_mode()
        try:
            self.query_one("#input_box").focus()
        except Exception:
            pass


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
