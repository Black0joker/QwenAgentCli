"""Token and account slash-command handlers."""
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


class TokenCommandsMixin:
    """Token and account slash-command handlers."""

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
