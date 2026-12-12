"""Chat management slash-command handlers."""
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
    _parse_stored_assistant_reply,
    _strip_plan_artifacts,
    _summarize_tool_results,
)


class ChatCommandsMixin:
    """Chat management slash-command handlers."""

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
        self._finalize_reasoning_block()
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
                            reasoning, actions = _parse_stored_assistant_reply(raw)
                            # Stored reasoning renders exactly like the live
                            # path (dim block before the action cards) and
                            # respects the /reasoning toggle.
                            if reasoning:
                                self._on_reasoning_full(reasoning)
                            for action in actions:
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
