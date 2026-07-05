import os
import threading
from textual.app import App, ComposeResult
from textual.containers import Container, VerticalScroll
from textual.binding import Binding
from .widgets.header import CustomHeader
from .widgets.conversation import ConversationView
from .widgets.input_box import InputBox
from .widgets.footer import CustomFooter
from .widgets.status import StatusBar
from .widgets.suggestions import SuggestionsList
from .widgets.tool_permission import ToolPermissionWidget
from .widgets import Logo
from .state import AppState
from app.command_defs import COMMANDS
from .agent_wrapper import AgentWrapper
import traceback
class MainApp(App):
    BINDINGS = [
        Binding("ctrl+q", "toggle_permission", "Toggle Permission", show=True),
    ]
    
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
    #tool_permission {
        height: auto;
        max-height: 8;
        background: #1a1a1a;
        border: solid #C792EA;
        padding: 1;
        margin: 1 0;
        display: none;
    }
    #tool_permission.visible {
        display: block;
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
        self.thinking_title = ""
        self.last_chats = []  # Store the last fetched chat list for number-based selection
        self.waiting_for_tool_permission = False  # Track when waiting for tool permission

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
                yield InputBox(id="input_box")
            yield CustomFooter(id="footer")

    def on_mount(self) -> None:
        self.state.set_workspace(os.getcwd())
        self.state.model="qwen3.7-plus"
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
            'on_thinking_title': self._on_thinking_title,
            'on_tool_permission': self._on_tool_permission,
        }
        self.agent.register_callbacks(callbacks)
        
        # Set status to Loading while initializing
        status_bar = self.query_one("#status")
        status_bar.start_elapsed_timer("Initializing...")
        self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True
        
        # Initialize agent in a background thread to avoid blocking the UI
        thread = threading.Thread(target=self._initialize_agent_worker, args=(conversation,), daemon=True)
        thread.start()

    def _initialize_agent_worker(self, conversation) -> None:
        """Worker function to initialize agent in background thread."""
        try:
            success = self.agent.initialize()
            if success:
                self.call_from_thread(self._display_init_success, conversation, self.agent.session_id)
            else:
                self.call_from_thread(self._display_init_failure, conversation)
        except Exception as e:
            self.call_from_thread(self._display_init_error, conversation, str(e))

    def _display_init_success(self, conversation, session_id) -> None:
        """Display successful initialization in UI thread."""
        if session_id:
            conversation.write(f"Agent initialized successfully. Session ID: {session_id}")
        else:
            conversation.write("Agent initialized but no session ID returned.")
        self._reset_loading_status()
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
                # Update the agent's model as well
                if self.agent and self.agent.client:
                    self.agent.update_model(new_model)
                conversation.write(f"Model changed to: {new_model}")
                self.query_one("#footer").refresh()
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
        elif cmd == "change_mode":
            self.handle_change_mode_command(conversation)
            self.set_status_with_input("Ready")
        elif cmd == "permission":
            self.handle_permission_command(conversation)
            self.set_status_with_input("Ready")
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
        denied = tool_data.get('denied', False)
        conversation = self.query_one("#conversation")
        display_names = {
            "read_file": "ReadFile",
            "list_directory": "ListDir",
            "edit_file": "EditFile",
            "write_file": "WriteFile",
            "run_command": "RunCommand",
            "current_path": "CurrentPath",
            "search_file": "SearchFile",
            "ask_user": "AskUser",
            "user_response": "UserResponse"
        }
        display = display_names.get(tool, tool)
        
        # Show different indicator for denied tools
        check = "[red]✗[/red]" if denied else "[green]✓[/green]"
        
        # Determine path/command to display
        if tool == "run_command":
            path = args.get('command', '')
        elif tool in ["list_directory", "read_file", "current_path"]:
            path = args.get('path', '')
        else:
            path = args.get('path', '')
        
        if path:
            tool_msg = f"{check} [bold]{display}[/bold] [dim]{path}[/dim]"
        else:
            tool_msg = f"{check} [bold]{display}[/bold]"
        
        if denied:
            tool_msg += " [red](denied)[/red]"
        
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
        self.thinking_title = ""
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
        self.thinking_title = ""
        self.set_status_with_input("Ready")
        self.call_after_refresh(self._scroll_to_bottom)
        input_box = self.query_one("#input_box")
        input_box.focus()

    def _on_thinking_title(self, title: str) -> None:
        """Called when thinking title is updated in thinking mode."""
        self.thinking_title = title
        # Update the status bar to show the thinking title without resetting the timer
        if self.timer_active:
            status_bar = self.query_one("#status")
            # Update just the text, preserving the elapsed seconds
            status_bar.update_status_text(f"Thinking: {title}")

    def _on_tool_permission(self, tool_data: dict) -> None:
        """Called when agent needs permission to execute a tool."""
        tool = tool_data.get('tool', 'unknown')
        args = tool_data.get('arguments', {})
        conversation = self.query_one("#conversation")
        
        # Format tool information for display
        display_names = {
            "read_file": "ReadFile",
            "list_directory": "ListDir",
            "edit_file": "EditFile",
            "write_file": "WriteFile",
            "run_command": "RunCommand",
            "current_path": "CurrentPath",
            "search_file": "SearchFile",
            "ask_user": "AskUser",
            "user_response": "UserResponse"
        }
        display = display_names.get(tool, tool)
        
        # Display header for all tools
        conversation.write(f"[bold yellow]⚠ Tool Permission Required[/bold yellow]")
        conversation.write(f"[bold]Tool:[/bold] [cyan]{display}[/cyan]")
        
        # Special formatting for edit_file and write_file to show code beautifully
        # if tool in ['edit_file', 'write_file']:
        #     path = args.get('path', '')
        #     conversation.write(f"  [dim]File:[/dim] [bold white]{path}[/bold white]")
        #     conversation.write("")
            
        #     if tool == 'edit_file':
        #         search_content = args.get('search', '')
        #         replace_content = args.get('replace', '')
                
        #         # Split content into lines
        #         old_lines = search_content.split('\n') if search_content else []
        #         new_lines = replace_content.split('\n') if replace_content else []
                
        #         # Show removed lines (old content) with line numbers
        #         if old_lines:
        #             for i, line in enumerate(old_lines, 1):
        #                 line_display = f"  [dim]{i:3d}[/dim] [red]- {line}[/red]"
        #                 conversation.write(line_display)
                
        #         # Add separator
        #         conversation.write("  [dim]      ────────────────────────────────────────[/dim]")
                
        #         # Show added lines (new content) with line numbers
        #         if new_lines:
        #             for i, line in enumerate(new_lines, 1):
        #                 line_display = f"  [dim]{i:3d}[/dim] [green]+ {line}[/green]"
        #                 conversation.write(line_display)
            
        #     elif tool == 'write_file':
        #         content = args.get('content', '')
                
        #         # Show file content with line numbers
        #         if content:
        #             lines = content.split('\n')
        #             for i, line in enumerate(lines, 1):
        #                 line_display = f"  [dim]{i:3d}[/dim] [white]{line}[/white]"
        #                 conversation.write(line_display)
        #         else:
        #             conversation.write("  [dim](empty file)[/dim]")
        # else:
        #     # Display arguments for other tools (header already shown above)
        if args:
            for key, value in args.items():
                conversation.write(f"  [dim]{key}:[/dim] [white]{value}[/white]")
        
        conversation.write("")
        
        # Show the permission widget
        permission_widget = self.query_one("#tool_permission")
        permission_widget.add_class("visible")
        permission_widget.reset()
        
        # Disable input box so it doesn't capture keyboard events
        input_box = self.query_one("#input_box")
        input_box.disabled = True
        
        # Focus the permission widget
        permission_widget.focus()
        
        self.waiting_for_tool_permission = True
        self.call_after_refresh(self._scroll_to_bottom)
    
    def on_tool_permission_widget_selected(self, message: ToolPermissionWidget.Selected) -> None:
        """Handle permission option selection."""
        conversation = self.query_one("#conversation")
        
        # Hide the permission widget
        permission_widget = self.query_one("#tool_permission")
        permission_widget.remove_class("visible")
        
        # Display the choice
        choice_text = {
            'allow_once': 'Allow once',
            'allow_session': 'Allow for this session',
            'deny': 'Deny'
        }.get(message.value, message.value)
        
        conversation.write(f"> (permission) {choice_text}")
        
        # Provide the permission decision to the agent
        self.waiting_for_tool_permission = False
        self.set_status_with_input("Thinking...")
        self.agent.provide_tool_permission(message.value)
        
        # Focus back to input box
        input_box = self.query_one("#input_box")
        input_box.focus()
        self.call_after_refresh(self._scroll_to_bottom)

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
        
        # Run fetch_chats in a background thread to avoid blocking the UI
        thread = threading.Thread(target=self._fetch_and_display_chats, args=(conversation,), daemon=True)
        thread.start()

    def _fetch_and_display_chats(self, conversation) -> None:
        """Worker function to fetch chats in background thread."""
        try:
            result = self.agent.client.fetch_chats()
            chats = result
            self.call_from_thread(self._display_chats_result, conversation, chats)
        except Exception as e:
            self.call_from_thread(self._display_chats_error, conversation, str(e))

    def _display_chats_result(self, conversation, chats) -> None:
        """Display chat results in the UI thread."""
        if not chats:
            conversation.write("No chats found.")
            self.last_chats = []
        else:
            # Store the chat list for number-based selection
            self.last_chats = chats
            conversation.write(f"Found {len(chats)} chat(s):")
            conversation.write("")
            for i, chat in enumerate(chats, 1):
                chat_id = chat.get('id', 'N/A')
                title = chat.get('title', 'Untitled')
                conversation.write(f"[bold cyan]{i}.[/bold cyan] [yellow]ID:[/yellow] [bold white]{chat_id}[/bold white]")
                conversation.write(f"   [dim]Title:[/dim] {title}")
                conversation.write("")
            conversation.write("[dim]Use /change_chat <number or ID> to switch to a chat[/dim]")
        self._reset_loading_status()
        # Focus the input box after completion
        self.query_one("#input_box").focus()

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
        
        # Set status to Loading with timer while changing chat (like Thinking)
        if not self.timer_active:
            status_bar = self.query_one("#status")
            status_bar.start_elapsed_timer("Loading...")
            self.timer_active = True
        input_box = self.query_one("#input_box")
        input_box.disabled = True
        
        # Run change_chat in a background thread to avoid blocking the UI
        thread = threading.Thread(target=self._change_chat_worker, args=(conversation, chat_id), daemon=True)
        thread.start()

    def _change_chat_worker(self, conversation, chat_id: str) -> None:
        """Worker function to change chat in background thread."""
        try:
            self.agent.session_id = chat_id
            parent_message_id = self.agent.client.get_chat_parent_Id(chat_id)
            self.agent.parent_message_id = parent_message_id
            
            self.call_from_thread(self._display_change_chat_result, conversation, chat_id, parent_message_id)
        except Exception as e:
            try:
                with open("error.log", 'w', encoding='utf-8') as file:
                    file.write(traceback.format_exc())
            except Exception as log_error:
                # If we can't write to error.log, just log the original error
                import sys
                print(f"Failed to write error log: {log_error}", file=sys.stderr)
            self.call_from_thread(self._display_change_chat_error, conversation, str(e))

    def _display_change_chat_result(self, conversation, chat_id: str, parent_message_id: str) -> None:
        """Display change chat result in the UI thread."""
        conversation.write(f"Changed to chat: {chat_id}")
        if parent_message_id !=None:
            conversation.write(f"Parent message ID: {parent_message_id}")
        self._reset_loading_status()
        # Focus the input box after completion
        self.query_one("#input_box").focus()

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

    def handle_change_mode_command(self, conversation) -> None:
        """Handle the /change_mode command to toggle between thinking and normal mode."""
        if self.agent is None:
            conversation.write("Agent not initialized.")
            return
        
        if self.agent.client is None:
            conversation.write("Agent client not initialized. Cannot change mode.")
            return
        
        # Toggle the mode
        current_mode = self.agent.client.Mode
        new_mode = "thinking" if current_mode == "normal" else "normal"
        self.agent.client.Mode = new_mode
        
        conversation.write(f"Mode changed from '{current_mode}' to '{new_mode}'")
        
        # Refresh the footer to show the new mode
        self.query_one("#footer").refresh()

    def action_toggle_permission(self) -> None:
        """Toggle permission mode via Ctrl+Q shortcut."""
        if self.agent is None:
            return
        
        # Toggle the permission mode
        current_mode = self.agent.permission_mode
        new_mode = "auto" if current_mode == "read-only" else "read-only"
        self.agent.permission_mode = new_mode
        
        conversation = self.query_one("#conversation")
        conversation.write(f"[dim]Permission mode toggled: '{current_mode}' → '{new_mode}'[/dim]")
        
        # Refresh the footer to show the new permission mode
        self.query_one("#footer").refresh()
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
        self.query_one("#footer").refresh()

    def _scroll_to_bottom(self) -> None:
        """Scroll the scrollable area to the bottom."""
        scrollable = self.query_one("#scrollable_area")
        scrollable.scroll_end(animate=False)
