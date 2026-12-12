"""Misc slash-command handlers (me, mode, plan, attach, mcp, prompt)."""
from __future__ import annotations

import os
import asyncio
import time
import json
import traceback
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Container, VerticalScroll
from textual.binding import Binding
from rich.text import Text

from app.widgets.header import CustomHeader
from app.widgets.conversation import ConversationView, FINISH_BODY_STYLE, FINISH_MARKER_STYLE
from app.widgets.input_box import InputBox
from app.widgets.footer import CustomFooter
from app.widgets.status import StatusBar
from app.widgets.suggestions import SuggestionsList
from app.widgets.tool_permission import ToolPermissionWidget
from app.widgets.questions import QuestionsWidget
from app.widgets import Logo
from app.screens.chats import ChatsScreen
from app.state import AppState
from app.command_defs import COMMANDS, AVAILABLE_MODELS
from app.agent_wrapper import AgentWrapper
from app.agent.configData import get_token_count, add_token
from app.agent.qwen_account_creator import QwenAccountCreator
from app.agent.module import (
    create_client,
    _BASE,
    kill_all_background_processes,
    kill_active_foreground_process,
    SYSTEM_PROMPT_FILES as _MODULE_PROMPT_FILES,
    get_system_prompt_path,
    set_plan_mode,
    is_plan_mode,
    compose_system_prompt,
    mcp_prompt_signature,
)
from app.agent.logger import Logger
from app.agent.parser import parse_answer
from app.utils.markup import safe_escape as escape, render_model_markup
from app.utils.mentions import build_augmented_prompt
from app.utils.chat_history import (
    ANSWERS_CONTINUE_SUFFIX,
    _extract_ordered_chat_messages,
    _format_static_questions,
    _mcp_tool_names,
    _parse_mention_envelope,
    _parse_stored_assistant_actions,
    _strip_plan_artifacts,
    _summarize_tool_results,
)


class MiscCommandsMixin:
    """Misc slash-command handlers (me, mode, plan, attach, mcp, prompt)."""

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

    def handle_reasoning_command(self, conversation, value=None) -> None:
        """Handle /reasoning [on|off]: toggle conversation reasoning rendering."""
        if value is None:
            enabled = not self.state.show_reasoning
        else:
            normalized = str(value).strip().lower()
            if normalized in ("on", "true", "1", "yes"):
                enabled = True
            elif normalized in ("off", "false", "0", "no"):
                enabled = False
            else:
                conversation.write("Usage: /reasoning [on|off] (no argument toggles)")
                self.set_status_with_input("Ready")
                return

        self.state.set_show_reasoning(enabled)
        if not enabled:
            # Keep whatever was already streamed; just stop extending it.
            self._finalize_reasoning_block()
        conversation.write(f"Reasoning rendering: {'ON' if enabled else 'OFF'}.")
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

    def handle_plan_command(self, conversation) -> None:
        """Handle the /plan command to toggle user-owned plan mode."""
        self.toggle_plan_mode()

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
