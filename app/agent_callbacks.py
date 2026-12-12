"""Agent-to-UI callbacks: streaming, tool cards, questions, permissions."""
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


class AgentCallbacksMixin:
    """Agent-to-UI callbacks: streaming, tool cards, questions, permissions."""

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

    # ------------------------------------------------------------------
    # Live model reasoning (top-level "reasoning" string in the reply)
    # ------------------------------------------------------------------

    def _reasoning_enabled(self) -> bool:
        """Whether reasoning blocks should be rendered (session toggle)."""
        return bool(getattr(self.state, "show_reasoning", True))

    def _finalize_reasoning_block(self) -> None:
        """Close an open reasoning block, keeping the streamed text.

        Safe to call any time: it is the single cleanup hook for finish,
        error, cancel, retries, and the /reasoning off toggle.
        """
        widget = getattr(self, "_reasoning_widget", None)
        buffer = getattr(self, "_reasoning_buffer", "")
        self._reasoning_widget = None
        self._reasoning_buffer = ""
        if widget is None:
            return
        conversation = self.query_one("#conversation")
        if not buffer.strip():
            # Nothing streamed (empty reasoning value): drop the empty block
            # instead of leaving a bare "Reasoning" header behind.
            container = getattr(widget, "parent", None)
            if container is not None:
                try:
                    container.remove()
                    return
                except Exception:  # noqa: BLE001 - fall back to keeping it
                    pass
        conversation.write_reasoning_end(widget)

    def _on_reasoning_start(self, _data=None) -> None:
        """Called when the model starts streaming its reasoning string."""
        if self.is_canceling or not self._reasoning_enabled():
            return
        # A timeout/invalid_input retry can start reasoning again while the
        # previous block is still open; finalize it before starting over.
        self._finalize_reasoning_block()
        conversation = self.query_one("#conversation")
        self._reasoning_widget = conversation.write_reasoning_start()

    def _on_reasoning_chunk(self, char: str) -> None:
        """Called per character while the reasoning string streams."""
        if self.is_canceling or not self._reasoning_enabled():
            return
        conversation = self.query_one("#conversation")
        if self._reasoning_widget is None:
            # Tolerate a chunk without a start (e.g. a resumed stream).
            self._reasoning_buffer = ""
            self._reasoning_widget = conversation.write_reasoning_start()
        self._reasoning_buffer += char or ""
        conversation.write_reasoning_update(self._reasoning_widget, self._reasoning_buffer)
        self.call_after_refresh(self._scroll_to_bottom)

    def _on_reasoning_end(self, _data=None) -> None:
        """Called when the reasoning string closes."""
        if self.is_canceling:
            return
        self._finalize_reasoning_block()

    def _on_reasoning_full(self, text: str) -> None:
        """Render a complete reasoning value (no live chunks streamed)."""
        if self.is_canceling or not self._reasoning_enabled():
            return
        text = (text or "").strip()
        if not text:
            return
        conversation = self.query_one("#conversation")
        self._finalize_reasoning_block()
        widget = conversation.write_reasoning_start()
        conversation.write_reasoning_update(widget, text)
        conversation.write_reasoning_end(widget)
        self.call_after_refresh(self._scroll_to_bottom)

    def _tool_display(self, tool: str) -> str:
        return self._TOOL_DISPLAY_NAMES.get(tool, tool)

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
        # Close a reasoning block whose end event never arrived.
        self._finalize_reasoning_block()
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
        # Close a reasoning block whose end event never arrived.
        self._finalize_reasoning_block()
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

    def _on_model_fallback(self, data: dict) -> None:
        """Called when a daily-limit notice forces the agent onto a lower model.

        The run continues on its own, so this only writes the notice and keeps
        the footer (which renders ``AppState.model``) in sync with the wrapper.
        """
        if self.is_canceling:
            return
        data = data or {}
        old_model = data.get('from') or 'the current model'
        new_model = data.get('to') or 'a lower model'
        reset_at = data.get('reset_at') or ''
        note = f"Daily limit reached for {old_model}"
        if reset_at:
            note += f" (resets around {reset_at})"
        note += f". Automatically switching to {new_model} and continuing..."
        Logger.info(note)

        conversation = self.query_one("#conversation")
        conversation.write(f"[yellow]{escape(note)}[/yellow]")

        try:
            self.state.set_model(new_model)
            footer = self.query_one("#footer")
            footer.update(footer.render())
        except Exception as footer_err:  # noqa: BLE001 - a repaint must not stop the run
            Logger.warn(f"Failed to refresh footer after model fallback: {footer_err}")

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
