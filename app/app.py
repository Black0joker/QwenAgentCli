import asyncio,os
from rich.status import Status
from textual.app import App, ComposeResult
from textual.containers import Container, VerticalScroll
from .widgets.header import CustomHeader
from .widgets.conversation import ConversationView
from .widgets.input_box import InputBox
from .widgets.footer import CustomFooter
from .widgets.status import StatusBar
from .widgets.suggestions import SuggestionsList
from .widgets import Logo
from .state import AppState
from app.command_defs import COMMANDS
from .agent_wrapper import AgentWrapper

class MainApp(App):
    CSS = """
    App {
        background: black;
    }
    #main_container {
        layout: grid;
        grid-size: 1;
        grid-rows: 1fr 1 auto 1;
        height: 100%;
        background: black;
    }
    #scrollable_area {
        height: 1fr;
        border: solid rgba(255,255,255,0.08);
        background: black;
        overflow-y: auto;
    }
    #status {
        height: 1;
        background: black;
        color: #A0A0A0;
    }
    #input_area {
        layout: vertical;
        height: 12;
        border: solid rgba(255,255,255,0.08);
        padding: 0;
        background: black;
    }
    #suggestions {
        height: auto;
        max-height: 8;
        background: black;
        border: solid rgba(255,255,255,0.2);
        overflow: auto;
        display: none;
    }
    #suggestions.visible {
        display: block;
    }
    #input_box {
        height: 3;
        padding: 0 1;
        color: white;
        background: #292929;
    }
    #input_box .input {
        color: #FFFFFF;
        background: #292929;
    }
    #input_box .placeholder {
        color: #A0A0A0;
    }
    #logo { align-horizontal: center; margin-bottom: 1; }
    #conversation {
        height: auto;
        overflow-y: hidden;
    }
    #footer {
        height: 1;
        background: black;
        color: #A0A0A0;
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

    def compose(self) -> ComposeResult:
        with Container(id="main_container"):
            with VerticalScroll(id="scrollable_area"):
                yield Logo(id="logo")
                yield CustomHeader(id="header")
                yield ConversationView(id="conversation")
            yield StatusBar(id="status")
            with Container(id="input_area"):
                yield self.suggestions
                yield InputBox(id="input_box")
            yield CustomFooter(id="footer")

    def on_mount(self) -> None:
        self.state.set_workspace(os.getcwd())
        self.state.model='Qwen3.7-Plus'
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
            'on_status': self._on_agent_status,
            'on_question': self._on_agent_question,
            'on_finish': self._on_agent_finish,
            'on_error': self._on_agent_error,
        }
        self.agent.register_callbacks(callbacks)
        
        # Initialize agent (load config, create session)
        success = self.agent.initialize()
        if success:
            conversation.write(f"Agent initialized successfully. Session ID: {self.agent.session_id}")
        else:
            conversation.write("Agent initialization failed. Check logs.")
        
        self.query_one("#input_box").focus()

    def on_input_box_text_changed(self, event: InputBox.TextChanged) -> None:
        text = event.text
        if text.startswith("/"):
            matches = [cmd for cmd in COMMANDS if cmd.name.startswith(text)]
            if matches:
                self.suggestions.update_items(matches)
            else:
                self.suggestions.hide()
                self.suggestions.refresh()
        else:
            self.suggestions.hide()
            self.suggestions.refresh()

    def on_input_box_message_sent(self, event: InputBox.MessageSent) -> None:
        text = event.text
        if not text.strip():
            return
        conversation = self.query_one("#conversation")
        status = self.query_one("#status")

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
            # Start the agent with the user's prompt
            self.start_agent(text)

    def on_input_box_suggestion_selected(self, event: InputBox.SuggestionSelected) -> None:
        input_box = self.query_one("#input_box")
        input_box.apply_suggestion(event.text)
        self.suggestions.hide()
        self.suggestions.refresh()
        input_box.focus()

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

    def set_status_with_input(self, status_text: str) -> None:
        """Set status bar text and enable/disable input box accordingly."""
        status = self.query_one("#status")
        input_box = self.query_one("#input_box")
        
        status.set_status(status_text)
        # Disable input when not Ready, enable when Ready
        input_box.disabled = (status_text != "Ready")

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
        # Disable input and set status
        self.set_status_with_input("Thinking...")
        # Run agent in background thread
        self.agent.run(prompt)

    def handle_command(self, command: str, conversation, status) -> None:
        parts = command[1:].strip().lower().split()
        if not parts:
            return
        cmd = parts[0]

        if cmd == "clear":
            conversation.clear()
            self.set_status_with_input("Ready")
        elif cmd == "help":
            conversation.write(f"Available commands: {', '.join([c.name for c in COMMANDS])}")
            self.set_status_with_input("Ready")
        elif cmd == "new":
            conversation.clear()
            conversation.write("New conversation started.")
            self.set_status_with_input("Ready")
        elif cmd == "settings":
            settings_str = ", ".join(f"{k}={v}" for k, v in self.state.settings.items()) if self.state.settings else "No settings configured."
            conversation.write(f"Settings: {settings_str}")
            self.set_status_with_input("Ready")
        elif cmd == "model":
            if len(parts) == 1:
                conversation.write(f"You Should Set Model Using /model <model_name>. Current model: {self.state.model}")
            else:
                new_model = parts[1]
                self.state.set_model(new_model)
                conversation.write(f"Model changed to: {new_model}")
                self.query_one("#footer").refresh()
            self.set_status_with_input("Ready")
        elif cmd == "quit":
            self.exit()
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

    def _on_agent_tool(self, tool_data: dict) -> None:
        """Called when agent executes a tool."""
        tool = tool_data.get('tool', 'unknown')
        args = tool_data.get('arguments', {})
        conversation = self.query_one("#conversation")
        display_names = {
            "read_file": "ReadFile",
            "list_directory": "ListDir",
            "edit_file": "EditFile",
            "write_file": "WriteFile",
            "run_command": "RunCommand",
            "current_path":"Current Path"
        }
        display = display_names.get(tool, tool)
        if tool == "run_command":
            msg = args.get('command', '')
        elif tool in ["list_directory", "edit_file", "write_file", "read_file",'current_path']:
            msg = args.get('path', '')
        else:
            msg = ""
        check = "[green]✓[/green]"
        if msg:
            tool_msg = f"{check} [bold]{display}[/bold] {msg}"
        else:
            tool_msg = f"{check} [bold]{display}[/bold]"
        conversation.write(tool_msg)
        self.call_after_refresh(self._scroll_to_bottom)

    def _on_agent_status(self, status: str) -> None:
        """Called when agent status changes."""
        if status == 'running':
            if not self.timer_active:
                status_bar = self.query_one("#status")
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
        else:
            status_bar = self.query_one("#status")
            status_bar.set_status(status)

    def _on_agent_question(self, question: str) -> None:
        """Called when agent asks a question."""
        conversation = self.query_one("#conversation")
        conversation.write(f"[white]Agent asks: {question}[/white]")
        self.waiting_for_agent_response = True
        input_box = self.query_one("#input_box")
        input_box.disabled = False
        input_box.focus()
        self.call_after_refresh(self._scroll_to_bottom)

    def _on_agent_finish(self, message: str) -> None:
        """Called when agent finishes."""
        if message:
            conversation = self.query_one("#conversation")
            conversation.write(f"[green]Agent finished: {message}[/green]")
        # Reset states
        self.waiting_for_agent_response = False
        self.timer_active = False
        self.set_status_with_input("Ready")
        self.call_after_refresh(self._scroll_to_bottom)
        # Ensure input is focused
        input_box = self.query_one("#input_box")
        input_box.focus()

    def _on_agent_error(self, error: str) -> None:
        """Called when agent encounters an error."""
        conversation = self.query_one("#conversation")
        conversation.write(f"[red]Error: {error}[/red]")
        # Reset states
        self.waiting_for_agent_response = False
        self.timer_active = False
        self.set_status_with_input("Ready")
        self.call_after_refresh(self._scroll_to_bottom)
        input_box = self.query_one("#input_box")
        input_box.focus()

    def _scroll_to_bottom(self) -> None:
        """Scroll the scrollable area to the bottom."""
        scrollable = self.query_one("#scrollable_area")
        scrollable.scroll_end(animate=False)
