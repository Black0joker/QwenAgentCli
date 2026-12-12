import sys
import os
import json
import asyncio
from datetime import datetime
import requests,traceback
from pathlib import Path
from typing import Callable, Dict, Any, Optional

# Import agent modules
from app.agent.module import execute_tool, create_client, EXPECTED_TOOLS, QwenClient, PLAN_MODE_ENABLED, upload_file_content, _BASE, _trigger_file_parse, _wait_for_file_parse_status,json_size_kb, get_system_prompt_path, load_system_prompt_by_choice, DEFAULT_SYSTEM_PROMPT_CHOICE, get_expected_tools
from app.agent.logger import Logger
from app.agent.parser import stream_events
from app.agent.mcp_client import is_mcp_tool, get_mcp_manager
from app.agent.module import compose_system_prompt, mcp_prompt_signature
from app.agent.configData import save_x5sec
from app.command_defs import next_fallback_model

# Consecutive no-action turns (a finished stream with no tool call and no
# usable content) are retried, but only up to this many times — beyond that the
# model is clearly not producing a usable response and looping would just burn
# the daily token quota (e.g. after a "You've reached today's limit" notice).
MAX_NO_ACTION_RETRIES = 3


def _format_reset_at(recovery_time) -> str:
    """Local ``YYYY-MM-DD HH:MM`` for the server's epoch-ms reset time, or ''."""
    if not recovery_time:
        return ""
    try:
        ts = float(recovery_time)
        if ts > 1e12:  # milliseconds -> seconds
            ts /= 1000.0
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001 - never let a formatting hiccup break the error path
        return ""


def _format_recovery_hint(recovery_time) -> str:
    """Human-readable 'resets around <time>' hint from the server's epoch ms."""
    when = _format_reset_at(recovery_time)
    if not when:
        return ""
    return f" It resets around {when} — switch models with /model to continue now."

# ---------------------------------------------------------------------------
# Todos tool (wrapper-managed sequential task list)
# ---------------------------------------------------------------------------
# The model divides multi-step work via `todos` (full-list replacement per
# call). The wrapper owns sequencing: exactly one item is in_progress at a
# time, each pending item is sent as its own sub-prompt turn, and a
# `completed` status is only accepted with `verification` evidence text.

TODO_STATUSES = ('pending', 'in_progress', 'completed')

# Tools the wrapper intercepts before execute_tool and that never reach
# on_tool_start, so their transient activity indicator must be cleared as soon
# as the intent arrives instead of waiting for a completion callback.
# (todos is intentionally absent: it does emit on_tool_start, and the UI also
# clears on every on_tool callback as a safety net.)
WRAPPER_INTERCEPTED_TOOLS = ('user_response', 'ask_questions')

# Hard cap on merged questions per turn (pathological-payload guard).
MAX_QUESTIONS_PER_TURN = 20


def accumulate_ask_questions(collected, arguments):
    """Merge one ask_questions payload into the turn accumulator (pure).

    Keeps items that are dicts with a non-empty 'question' string and a
    non-empty 'options' list of non-empty strings, preserving order and
    stripping whitespace. Malformed items are dropped with a warning.
    Returns the extended list (capped at MAX_QUESTIONS_PER_TURN).
    """
    if not isinstance(collected, list):
        collected = []
    else:
        collected = list(collected)
    items = arguments.get('questions') if isinstance(arguments, dict) else None
    if not isinstance(items, list):
        return collected
    for item in items:
        if len(collected) >= MAX_QUESTIONS_PER_TURN:
            Logger.warn(
                f"ask_questions merge capped at {MAX_QUESTIONS_PER_TURN}; "
                f"dropping the rest."
            )
            break
        if not isinstance(item, dict):
            Logger.warn("ask_questions: dropping non-object question item.")
            continue
        question = item.get('question')
        options = item.get('options')
        if not isinstance(question, str) or not question.strip():
            Logger.warn("ask_questions: dropping item with empty question.")
            continue
        if (
            not isinstance(options, list) or not options
            or not all(isinstance(o, str) and o.strip() for o in options)
        ):
            Logger.warn("ask_questions: dropping item with invalid options.")
            continue
        collected.append({
            'question': question.strip(),
            'options': [o.strip() for o in options],
        })
    return collected


def validate_todos_payload(arguments):
    """Validate a todos tool arguments payload (pure, testable).

    Returns (error, normalized). On success error is None and normalized is
    a list of {"content": str, "status": str, "verification": str}.
    `in_progress` is wrapper-managed and coerced to `pending` (reported via
    the coerced flag). Lists are full replacements: keep order stable across
    updates so completion tracking stays aligned.
    """
    if not isinstance(arguments, dict):
        return ("todos arguments must be an object with a 'todos' list.", None)
    items = arguments.get('todos')
    if not isinstance(items, list) or not items:
        return ("'todos' must be a non-empty list.", None)
    normalized = []
    coerced = False
    for i, item in enumerate(items, 1):
        if not isinstance(item, dict):
            return (f"todos[{i}] must be an object.", None)
        content = item.get('content')
        if not isinstance(content, str) or not content.strip():
            return (f"todos[{i}] needs a non-empty 'content' string.", None)
        status = item.get('status')
        if status not in TODO_STATUSES:
            return (f"todos[{i}] needs 'status' one of {list(TODO_STATUSES)}.", None)
        if status == 'in_progress':
            # Only the wrapper moves items into in_progress (sequencing).
            status = 'pending'
            coerced = True
        verification = item.get('verification', '')
        if verification is None:
            verification = ''
        if not isinstance(verification, str):
            return (f"todos[{i}] 'verification' must be a string.", None)
        normalized.append({
            'content': content.strip(),
            'status': status,
            'verification': verification.strip(),
        })
    return (None, (normalized, coerced))


def todos_evidence_gaps(previous, updated):
    """Return contents newly marked completed without verification (pure).

    Compares by index (lists are full replacements with stable order).
    """
    previous = previous if isinstance(previous, list) else []
    gaps = []
    for i, item in enumerate(updated):
        prev = previous[i] if i < len(previous) and isinstance(previous[i], dict) else None
        was_done = bool(prev) and prev.get('status') == 'completed'
        if item.get('status') == 'completed' and not was_done and not item.get('verification'):
            gaps.append(item.get('content', f'item {i + 1}'))
    return gaps


class AgentWrapper:
    """
    Wraps the autonomous agent for integration with the Textual UI.
    
    The agent runs as an asyncio task and communicates with the UI via callbacks.
    Uses async/await for better concurrency control instead of threading.
    """
    
    def __init__(self, app, response_timeout=300):
        self.app = app
        self.client = None
        self.session_id = None
        self.parent_message_id = None
        self.previous_message_id=None
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self.system_prompt = None
        # Remembered /update_system_prompt choice ("1"/"2"/names). Reused on
        # token rotation so the new account keeps the user's selected persona.
        self.system_prompt_choice = DEFAULT_SYSTEM_PROMPT_CHOICE
        # Fingerprint of the MCP tool set baked into the applied system prompt.
        # Empty means "no MCP tools"; used to skip redundant uploads.
        self.system_prompt_mcp_signature = ""
        # Set when the tool set changes mid-run; applied after the loop ends.
        self._pending_system_prompt_refresh = False
        self.callbacks = {}
        self.pending_response = None
        self.response_event = asyncio.Event()
        self.response_timeout = response_timeout
        # Tool permission tracking
        # Pre-allowed tools that don't require permission (read-only operations
        # plus wrapper-managed bookkeeping with no side effects)
        self.allowed_tools_session = {'current_path', 'list_directory', 'read_file', 'todos'}
        self.pending_tool_permission = None
        self.tool_permission_event = asyncio.Event()
        # Wrapper-managed sequential task list (see TODOS tool). Reset per run.
        self.todos = []
        # Permission mode: "auto" (all tools allowed) or "read-only" (only read-only tools allowed, others ask permission)
        self.permission_mode = "auto"
        # Token tracking: accumulated total across all loop iterations
        self.total_tokens = 0
        # Mode tracking: "normal" or "thinking"
        self.mode = "thinking"
        self.model = "qwen4-max"
        # Pending file attachments (list of file.json-style dicts)
        self.pending_files = []
    
    def _get_allowed_tools(self):
        """Getter for allowed_tools_session."""
        return set(self.allowed_tools_session)
    
    def _add_allowed_tool(self, tool: str):
        """Adder for allowed_tools_session."""
        self.allowed_tools_session.add(tool)

    def _mcp_tool_needs_permission(self, tool: str) -> bool:
        """True when read-only mode must prompt for this MCP tool.

        MCP tools are never in ``allowed_tools_session`` by default: the server
        decides what a tool does, so only tools flagged read-only by config or
        by the server's ``readOnlyHint`` annotation run unattended.
        """
        if tool in self.allowed_tools_session:
            return False
        server = self._mcp_server_of(tool)
        if server and f"mcp__{server}__*" in self.allowed_tools_session:
            return False
        try:
            return not get_mcp_manager().is_read_only(tool)
        except Exception:  # noqa: BLE001 - fail safe (ask the user)
            return True

    def _requires_permission(self, tool: str) -> bool:
        """Single gate used by the agent loop for one tool call."""
        if tool in self.allowed_tools_session:
            return False
        if is_mcp_tool(tool):
            return self._mcp_tool_needs_permission(tool)
        return True

    def _mcp_server_of(self, tool: str) -> Optional[str]:
        try:
            return get_mcp_manager().server_for(tool)
        except Exception:  # noqa: BLE001
            return None

    def _next_todo_subprompt(self):
        """Advance sequencing: mark first pending todo in_progress, build its sub-prompt.

        Returns the sub-prompt string, or None when there is nothing to
        sequence (no pending items, or one already in_progress this turn).
        Mutates self.todos.
        """
        if not isinstance(self.todos, list) or not self.todos:
            return None
        if any(isinstance(t, dict) and t.get('status') == 'in_progress' for t in self.todos):
            return None
        total = len(self.todos)
        for i, item in enumerate(self.todos, 1):
            if isinstance(item, dict) and item.get('status') == 'pending':
                item['status'] = 'in_progress'
                Logger.info(f"Todo {i}/{total} in progress: {item.get('content', '')}")
                return (
                    f"Task {i}/{total}: {item.get('content', '')}\n"
                    f"Complete ONLY this task now (do not start other todos). "
                    f"Verify with the smallest real check (targeted test, build, or run) "
                    f"and report the evidence, then update todos marking this item "
                    f"completed WITH 'verification' text (what check ran + result). "
                    f"Do not mark completed without verification evidence."
                )
        return None

    def set_system_prompt_choice(self, choice: str) -> str:
        """Remember the user's system-prompt choice (\"1\"/\"2\"/names).

        Returns the normalized filename for observability. Never raises for
        unknown choices — resolution falls back to the default file.
        """
        normalized = str(choice).lower().strip() if choice else DEFAULT_SYSTEM_PROMPT_CHOICE
        self.system_prompt_choice = normalized
        # Keep the raw instruction in sync when possible (best-effort).
        try:
            self.system_prompt = load_system_prompt_by_choice(normalized)
        except (FileNotFoundError, OSError):
            pass
        return self.system_prompt_choice

    def _compose_system_prompt(self, choice=None) -> str:
        """Base persona + live MCP section, through the shared composer."""
        return compose_system_prompt(choice or self.system_prompt_choice)

    def refresh_system_prompt(self) -> dict:
        """Re-apply the system prompt when the MCP tool set changed.

        The prompt is the single source of truth for MCP tools, so this is the
        only place that pushes it. Skips the network call when the tool set is
        unchanged. If a run is in flight the refresh is deferred until the loop
        ends, so the catalog the model is using never changes mid-run.
        """
        signature = mcp_prompt_signature()
        if signature == self.system_prompt_mcp_signature:
            return {"applied": False, "reason": "unchanged", "signature": signature}

        if self.running:
            self._pending_system_prompt_refresh = True
            Logger.info("MCP tool set changed; system prompt refresh deferred until the run ends")
            return {"applied": False, "reason": "deferred", "signature": signature}

        return self._apply_system_prompt(signature)

    def _apply_system_prompt(self, signature: Optional[str] = None) -> dict:
        """Upload the composed prompt to the account and record the signature."""
        if signature is None:
            signature = mcp_prompt_signature()
        try:
            instruction = self._compose_system_prompt()
            self.client.update_system_prompt(instruction)
            self.client.update_settings()
        except Exception as exc:  # noqa: BLE001 - never break a run over this
            Logger.error(f"Failed to refresh the system prompt: {exc}")
            return {"applied": False, "reason": "error", "error": str(exc), "signature": signature}

        self.system_prompt = instruction
        self.system_prompt_mcp_signature = signature
        Logger.success(
            "System prompt refreshed "
            f"(MCP tools signature={signature or 'none'}, {len(instruction)} chars)"
        )
        return {"applied": True, "reason": "updated", "signature": signature}

    def flush_pending_system_prompt_refresh(self) -> dict:
        """Apply a deferred refresh once the run has finished. No-op otherwise."""
        if not self._pending_system_prompt_refresh:
            return {"applied": False, "reason": "nothing pending"}
        self._pending_system_prompt_refresh = False
        return self._apply_system_prompt()
    
    @property
    def running(self):
        return self._running
    
    @running.setter
    def running(self, value):
        self._running = value
        
    def initialize(self):
        """Initialize the agent client (without creating a chat session)."""
        try:
            # Step 1: Create client
            Logger.info("Creating agent client...")
            self.client = create_client(mode=self.mode)
            if self.client._cookies=={}:
                self._call_callback('on_error_warnning', f"There is no tokens yet. register a new account using `/register_account` command.")
            else:
                # Step 2: Apply the default software-engineer system prompt so
                # every launch starts with the same persona without requiring
                # a manual /update_system_prompt call.
                try:
                    self.set_system_prompt_choice("1")
                    # Compose once: base persona + the live MCP catalog, so the
                    # tool list lives in the prompt instead of every message.
                    instruction = self._compose_system_prompt("1")
                    self.client.update_system_prompt(instruction)
                    self.client.update_settings()
                    self.system_prompt = instruction
                    self.system_prompt_mcp_signature = mcp_prompt_signature()
                    Logger.success(
                        "System prompt applied (system_software_engineer.md"
                        f", MCP signature={self.system_prompt_mcp_signature or 'none'})"
                    )
                except (FileNotFoundError, OSError) as e:
                    Logger.warn(f"System prompt file not found, skipping apply: {e}")
                except Exception as e:
                    Logger.warn(f"Failed to apply system prompt on startup: {e}")
            Logger.success("Agent client initialized successfully")
            return True
            
        except requests.exceptions.RequestException as e:
            Logger.error(f"Network error during initialization: {e}")
            return False
        except FileNotFoundError as e:
            Logger.error(f"File not found during initialization: {e}")
            return False
        except KeyError as e:
            Logger.error(f"Missing expected data in API response: {e}")
            return False
        except Exception as e:
            Logger.error(f"Unexpected error during initialization: {e}")
            import traceback
            Logger.error(traceback.format_exc())
            return False
    
    def _ensure_chat_session(self):
        """Create a new chat session if one doesn't exist yet."""
        if self.session_id is None and self.client:
            Logger.info("Creating chat session...")
            self._call_callback("on_status","Creating chat session...")
            self.session_id = self.client.create_chat()
            
            if not self.session_id:
                Logger.error("Failed to create chat session - no session ID returned")
                return False
            
            Logger.success(f"Chat session created: {self.session_id}")
        return True
    
    def register_callbacks(self, callbacks: Dict[str, Callable]):
        """
        Register callbacks for UI updates.
        
        Expected callbacks:
        - on_message: Called when agent sends a message
        - on_tool: Called when agent executes a tool
        - on_status: Called when agent status changes
        - on_questions: Called when agent asks questions (payload: {'tool', 'arguments'})
        - on_finish: Called when agent finishes
        - on_error: Called on error
        - on_thinking_title: Called when thinking title is updated (in thinking mode)
        - on_tool_permission: Called when tool permission is needed
        """
        self.callbacks = callbacks
    
    def attach_file(self, file_path: str) -> dict:
        """
        Upload an image and queue it as a pending file attachment.

        Returns the file object dict (file.json structure) on success.
        Raises on failure.
        """
        if not self.client:
            raise RuntimeError("Agent not initialized")
        file_obj = self.client.upload_image(file_path)
        self.pending_files.append(file_obj)
        Logger.info(f"File attached: {file_obj.get('name', file_path)} ({len(self.pending_files)} pending)")
        return file_obj

    def clear_pending_files(self):
        """Remove all pending file attachments."""
        self.pending_files.clear()

    def run(self, user_prompt: str):
        """Run the agent with the given prompt using asyncio."""
        if self.running:
            Logger.warn("Agent is already running")
            return
        
        if not self.client:
            Logger.error("Agent not initialized")
            return
        
        self.running = True
        # Create asyncio task instead of thread
        self._task = asyncio.create_task(self._run_agent_task(user_prompt))
    
    async def _run_agent_task(self, user_prompt: str):
        """Run the agent as an async task."""
        try:
            if self.client._cookies=={}:
                self._call_callback('on_error_warnning', 'There is no token. you should register a new account using `/register_account` command')
                return
            # Ensure chat session exists before sending first prompt
            if not await asyncio.to_thread(self._ensure_chat_session):
                Logger.error("Failed to create chat session")
                self._call_callback('on_error', 'Failed to create chat session')
                return
            # Run the agent loop
            await self._run_agent_loop(user_prompt)
            
        except asyncio.CancelledError:
            self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
            self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
            Logger.info("Agent task cancelled")
        except Exception as e:
            Logger.error(f"Agent task error: {e}")
            Logger.error(traceback.format_exc())
            self._call_callback('on_error', str(e))
        finally:
            self.running = False
            # Apply a system-prompt refresh that was deferred while the loop
            # was running (e.g. /mcp reload issued mid-run).
            try:
                self.flush_pending_system_prompt_refresh()
            except Exception as flush_err:  # noqa: BLE001
                Logger.error(f"Deferred system prompt refresh failed: {flush_err}")
            self._call_callback('on_status', 'finished')
    
    async def _run_agent_loop(self, initial_prompt: str):
        """Main agent loop - async version using asyncio for concurrency."""
        prompt = initial_prompt
        files_to_send = None
        last_tool_file = None  # Track the last uploaded tool output file for retries
        self.todos = []  # Fresh task list per run; never leaks across runs
        no_action_retries = 0  # Consecutive no-action turns; capped via MAX_NO_ACTION_RETRIES
        while True:
            try:

                # await asyncio.sleep(1)
                # Send prompt to API using asyncio.to_thread to avoid blocking
                if prompt!=initial_prompt:
                    # self._call_callback('on_status', 'Sending Results .....')
                    Logger.info(f"{prompt}")
                    
                self._call_callback('on_status', 'running')
                
                # Check if plan mode is enabled and prepend a reminder to the prompt
                from app.agent.plan_mode import PLAN_MODE_ENABLED as _PLAN_MODE, PLAN_MODE_MARKER as _PLAN_MARKER
                if _PLAN_MODE:
                    mcp_plan_note = ""
                    try:
                        _mcp = get_mcp_manager()
                        if _mcp.started:
                            _ro = [n for n in _mcp.list_tools() if _mcp.is_read_only(n)]
                            if _ro:
                                mcp_plan_note = (
                                    " MCP tools flagged [read-only] are also allowed: "
                                    + ", ".join(sorted(_ro)[:15])
                                    + ("..." if len(_ro) > 15 else "")
                                    + ". All other MCP tools are write-capable here."
                                )
                    except Exception:  # noqa: BLE001 - plan prefix must always build
                        mcp_plan_note = ""
                    plan_mode_prefix = f"{_PLAN_MARKER} You are in plan mode. Plan mode is user-controlled: only the user toggles it (TAB key or /plan command), and you can NEVER enter or exit it yourself (no tool exists for it). Research and analyze using read-only tools only (current_path, list_directory, read_file, glob, grep_search, web tools): do NOT request write operations (write_file, replace, run_shell_command that modifies state).{mcp_plan_note} Do NOT open with a clarification questionnaire: ask via a single batched ask_questions action ONLY if a genuine blocker (including missing scope/authorization for the work) prevents producing a usable plan; otherwise state your assumptions inside the plan. Present the finished plan via user_response and stop.\n"
                    prompt_to_send = plan_mode_prefix + prompt
                else:
                    prompt_to_send = prompt
                
                # Collect pending files for the initial prompt only
                
                if prompt == initial_prompt and self.pending_files:
                    files_to_send = list(self.pending_files)
                    self.pending_files.clear()
                    Logger.info(f"Sending {len(files_to_send)} attached file(s) with prompt")

                # MCP tools are advertised through the system prompt (see
                # compose_system_prompt), not per turn: the catalog is uploaded
                # once and refreshed only when the tool set changes.
                response = await asyncio.to_thread(
                    self.client.send_prompt,
                    prompt_to_send,
                    self.session_id,
                    self.parent_message_id,
                    files_to_send,
                )
                if isinstance(response, dict) and response.get("error") is not None:
                    if response.get("error") == "captcha":
                        captcha_url = response.get("url", "")
                        Logger.warn(f"Captcha detected (url: {captcha_url}), opening chat.qwen.ai for manual solving...")
                        captcha_progress = self._make_captcha_progress_callback()
                        self._call_callback(
                            'on_captcha_progress',
                            "Security check detected. Opening chat.qwen.ai in your browser — "
                            "please solve the captcha there, then return to the terminal.",
                        )
                        self._call_callback('on_status', 'Solving captcha...')
                        try:
                            # The AWSC behavioral analysis rejects synthetic
                            # drags, and the standalone punish URL rejects even
                            # correct manual solves; a visible browser opens the
                            # real chat.qwen.ai page (session cookies injected,
                            # logged in) so the user solves the captcha inline.
                            from app.agent.captcha_solver import solve_captcha
                            x5sec = await asyncio.to_thread(
                                solve_captcha,
                                self.client.session,
                                captcha_progress,
                            )
                            if x5sec:
                                self.client.session.cookies.set("x5sec", x5sec, domain="chat.qwen.ai")
                                # Persist so the next process starts already
                                # verified instead of solving the slider again.
                                if save_x5sec(x5sec):
                                    Logger.success("Captcha solved, x5sec set and saved to cookies.json")
                                else:
                                    Logger.warn("Captcha solved, x5sec set (could not persist to cookies.json)")
                                self._call_callback('on_captcha_progress', "Captcha solved. Resuming your request...")
                                self._call_callback('on_status', 'running')
                                await asyncio.sleep(1)
                                continue
                            else:
                                Logger.error("Captcha solver failed to obtain x5sec")
                                self._call_callback('on_error', "Captcha was not solved. Please try again.")
                                return
                        except Exception as captcha_err:
                            Logger.error(f"Captcha solver error: {captcha_err}")
                            Logger.error(traceback.format_exc())
                            self._call_callback('on_error', f"Captcha solver error: {captcha_err}")
                            return
                    else:
                        code = response.get("code", "")
                        details = response.get("details", "")
                        Logger.error(f"Prompt rejected by API: {code} {details}")
                        self._call_callback(
                            'on_error',
                            f"Failed to send prompt: {code} {details}".strip(),
                        )
                        return
                files_to_send = None  # Reset after sending
                # self._call_callback('on_status', 'Sent ......')
            except Exception as e:
                Logger.error(f"Failed to send prompt: {e}")
                Logger.error(f"Prompt: {prompt_to_send}")
                Logger.error(traceback.format_exc())
                self._call_callback('on_error', f"Failed to send prompt: {e}")
                return
            
            status = None
            results = []
            
            # Stream events one-by-one from a background thread via asyncio.Queue
            queue: asyncio.Queue = asyncio.Queue()
            lastEvent=None
            def _stream_worker():
                nonlocal lastEvent
                try:
                    for evt in stream_events(response):
                        queue.put_nowait(evt)
                        lastEvent=evt
                except Exception as stream_err:
                    Logger.error(f"Stream worker error: {stream_err}")
                    Logger.error(traceback.format_exc())
                    queue.put_nowait({'type': 'error', 'value': str(stream_err)})
                finally:
                    if lastEvent is None or lastEvent.get("type") != "closed":
                        Logger.warn("Stream ended without 'closed' event")
                        Logger.warn(str(lastEvent))
                    queue.put_nowait(None)
            
            import threading as _threading
            _stream_thread = _threading.Thread(target=_stream_worker, daemon=True)
            _stream_thread.start()
            
            action_received = False
            timeout_retry = False
            quota_retry = False
            limit_retry = False  # Auto model fallback after a daily-limit notice
            rate_limited_retry = False
            reasoning_streamed = False  # Live reasoning chunks arrived this turn
            todos_next_prompt = None  # Sub-prompt / bounce override from todos sequencing
            pending_questions = []  # ask_questions payloads merged at stream end
            while True:
                event = await queue.get()
                if event is None:
                    _stream_thread.join(timeout=1)
                    break

                try:
                    evt_type = event.get('type')

                    if evt_type=="limit_reached":
                        # Daily model limit returned as a normal finished answer
                        # (extra.update_member / "reached today's limit"). Fall
                        # back to the next lower model in AVAILABLE_MODELS and
                        # resend the same prompt so the run continues without
                        # user intervention. Only when the lowest model is also
                        # spent does this become terminal.
                        message = (event.get('value') or "").strip() or "You've reached this model's daily limit."
                        Logger.warn(f"Model limit reached: {message}")
                        try:
                            self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
                            self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                        except Exception as stop_err:
                            Logger.error(f"Failed to stop prompt on limit_reached: {stop_err}")

                        old_model = self.model
                        new_model = next_fallback_model(old_model)
                        if new_model is None:
                            Logger.error(
                                f"Daily limit reached on the lowest model ({old_model}); "
                                f"no fallback left."
                            )
                            self._call_callback(
                                'on_error',
                                f"{message}{_format_recovery_hint(event.get('recovery_time'))}",
                            )
                            return

                        Logger.warn(
                            f"Daily limit on {old_model}; falling back to {new_model} "
                            f"and resending the prompt."
                        )
                        self.model = new_model
                        self.client = create_client(mode=self.mode, model=new_model)
                        # Retry from the last good message: the limited answer must
                        # not become the next turn's parent.
                        self.parent_message_id = self.previous_message_id
                        self._call_callback(
                            'on_model_fallback',
                            {
                                'from': old_model,
                                'to': new_model,
                                'message': message,
                                'recovery_time': event.get('recovery_time'),
                                'reset_at': _format_reset_at(event.get('recovery_time')),
                            },
                        )
                        limit_retry = True
                        break

                    if evt_type=="finished":
                        self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
                        self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                        break
                    
                    if evt_type == 'error':
                        code = event.get('code')


                        if code == 'Timeout':
                            # Stream timeout: display error in red (without enabling input) and retry with previous parent_message_id
                            Logger.warn(f"Stream timeout detected, stopping completion and retrying with previous parent_message_id")
                            self._call_callback('on_error_display', f"{event.get('value')}")
                            self._call_callback('on_error_display', "Retrying.......")
                            try:
                                self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
                                self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                            except Exception as stop_err:
                                Logger.error(f"Failed to stop prompt on timeout: {stop_err}")
                            self.parent_message_id = self.previous_message_id
                            await asyncio.sleep(2)
                            timeout_retry = True
                            break
                        elif code=="invalid_input":
                            # Stream timeout: display error in red (without enabling input) and retry with previous parent_message_id
                            Logger.warn(f"{event.get('value')}")
                            self._call_callback('on_error_display', f"{event.get('value')}")
                            self._call_callback('on_error_display', "Retrying.......")
                            try:
                                self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
                                self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                            except Exception as stop_err:
                                Logger.error(f"Failed to stop prompt on timeout: {stop_err}")
                            self.parent_message_id = self.previous_message_id
                            await asyncio.sleep(2)
                            timeout_retry = True
                            break
                        elif code=="internal_error":
                            # Stream timeout: display error in red (without enabling input) and retry with previous parent_message_id
                            Logger.warn(f"{event.get('value')}")
                            self._call_callback('on_error_display', f"{event.get('value')}")
                            self._call_callback('on_error_display', "Retrying.......")
                            try:
                                self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
                                self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                            except Exception as stop_err:
                                Logger.error(f"Failed to stop prompt on timeout: {stop_err}")
                            self.parent_message_id = self.previous_message_id
                            await asyncio.sleep(2)
                            timeout_retry = True
                            break
                        elif code == 'quota_limit':
                            # Quota limit: display error in red (without enabling input), wait 5s, then retry
                            Logger.warn(f"Quota limit reached: {event.get('value')}. Retrying in 5 seconds...")
                            self._call_callback('on_error_display', f"{event.get('value')} (retrying in 5s...)")
                            try:
                                self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
                                self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                            except Exception as stop_err:
                                Logger.error(f"Failed to stop prompt on quota_limit: {stop_err}")
                            self.parent_message_id = self.previous_message_id
                            await asyncio.sleep(5)
                            quota_retry = True
                            break
                        
                        elif code == 'Bad_Request':
                            continue
                        elif code == 'RateLimited':
                            Logger.warn(f"Rate limited on current token. Rotating to next token and migrating chats...")
                            self._call_callback('on_error_display', "Rate limited. Migrating chats to next token...")
                            try:
                                self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
                                self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                            except Exception as stop_err:
                                Logger.error(f"Failed to stop prompt on RateLimited: {stop_err}")
                            rate_limited_retry = True
                            break
                        else:
                            self._call_callback('on_error', f"{event.get('value')}")
                            return
                    elif evt_type=="warnning":
                        code = event.get('code')
                        if code == 'Timeout':
                            # Stream timeout: display error in red (without enabling input) and retry with previous parent_message_id
                            Logger.warn(f"Stream timeout detected, stopping completion and retrying with previous parent_message_id")
                            self._call_callback('on_error_warnning', f"{event.get('value')}")
                            continue
                    elif evt_type == 'function':
                        # Hallucinated server-side function ad: stop any
                        # server-side execution but KEEP consuming the stream so
                        # later actions in this turn still process (breaking
                        # here used to truncate turns, e.g. to 1 question).
                        Logger.warn(f"Ignoring hallucinated server function '{event.get('name')}'; continuing stream.")
                        self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                        continue
                    
                    elif evt_type == 'tokens':
                        self.total_tokens = event['value']
                        self._call_callback('on_status', {'tokens': self.total_tokens})
                        continue
                    
                    elif evt_type == 'response_id':
                        self.previous_message_id=self.parent_message_id
                        self.parent_message_id = event['value']
                        continue
                    
                    elif evt_type == 'status':
                        # self._call_callback('on_thinking_title', '')
                        status = event['value']
                        if status=='finished' or status=='waiting':
                            continue
                        self._call_callback('on_status', status)
                        continue
                    
                    elif evt_type == 'action':
                        self._call_callback('on_thinking_title', '')
                        action_received = True
                        no_action_retries = 0  # Any real action resets the cap
                        Logger.info(f"Action received: {action_received}")
                        action_data = event['value']
                        tool = action_data.get('tool')
                        args = action_data.get('arguments', {})
                        # TEMP-DIAG(ask-debug): trace every action event this turn.
                        Logger.info(f"[diag] action event: tool={tool} id={action_data.get('id')!r}")

                        if not tool:
                            continue

                        if tool == 'read_file' and args.get('path', '').replace('\\', '/').endswith('tool_output.txt'):
                            prompt="The tools output is in this uploaded file 'tool_output.txt'"
                            if last_tool_file is not None:
                                files_to_send = [last_tool_file]
                                Logger.info("Resending previous tool output file with no-action retry")
                            self.parent_message_id=self.previous_message_id
                            continue
                        
                        # Handle user_response tool specially
                        if tool == 'user_response':
                            # Text was already streamed via stream_text events;
                            # finalize the streaming widget without duplicating text.
                            self._call_callback('on_finish', '')
                            self._call_callback('on_status', status)
                            return

                        # Handle ask_questions tool (terminal: collect answers via
                        # the questions widget, then continue with a new run).
                        # Accumulate across the whole stream turn: a turn may
                        # carry several ask_questions actions (one question
                        # each); they are merged in order and the widget opens
                        # once at stream end with the full set.
                        if tool == 'ask_questions':
                            pending_questions = accumulate_ask_questions(pending_questions, args)
                            continue

                        # Handle todos tool (wrapper-managed sequential task list).
                        # Intercepted here so it never reaches execute_tool: the
                        # wrapper owns statuses, sequencing, and the evidence gate.
                        if tool == 'todos':
                            err, validated = validate_todos_payload(args)
                            if err:
                                result = {'status': 'error', 'tool': 'todos', 'result': {'error_msg': err}}
                                Logger.tool_result(tool, result)
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'status': 'error', 'result': result['result']})
                                results.append(result)
                                continue
                            normalized, coerced = validated
                            gaps = todos_evidence_gaps(self.todos, normalized)
                            if gaps:
                                # Bounce: keep the stored list, demand verification evidence.
                                names = '; '.join(gaps)
                                todos_next_prompt = (
                                    f"Todo completion NOT accepted for: {names}. "
                                    f"Re-verify each with the smallest real check (targeted test, "
                                    f"build, or run) and resubmit the todos update with "
                                    f"'verification' evidence text (what check ran + result) on "
                                    f"every completed item."
                                )
                                Logger.warn(f"Todos evidence gate bounced: {names}")
                                result = {'status': 'success', 'tool': 'todos', 'result': {'todos': self.todos, 'note': 'completion NOT accepted without verification evidence'}}
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'status': 'success', 'result': result['result']})
                                results.append(result)
                                continue
                            self.todos = normalized
                            Logger.tool(tool, args)
                            result_payload = {'todos': list(normalized)}
                            if coerced:
                                result_payload['note'] = "'in_progress' is wrapper-managed; coerced to 'pending'"
                            result = {'status': 'success', 'tool': 'todos', 'result': result_payload}
                            Logger.tool_result(tool, result)
                            self._call_callback('on_tool_start', {'tool': tool, 'arguments': args})
                            self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'status': 'success', 'result': result_payload})
                            results.append(result)
                            subprompt = self._next_todo_subprompt()
                            if subprompt is not None:
                                todos_next_prompt = subprompt
                            continue
                        
                        # Notify the UI that a tool call is about to run (renders a "running" card)
                        self._call_callback('on_tool_start', {'tool': tool, 'arguments': args})

                        # Execute tool based on permission mode
                        if self.permission_mode == 'auto':
                            Logger.tool(tool, args)
                            result = await asyncio.to_thread(execute_tool, tool, args)
                            Logger.tool_result(tool, result)
                            self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'status': result.get('status', 'error'), 'result': result.get('result', {})})
                            results.append(result)
                        elif self._requires_permission(tool):
                            self._call_callback('on_tool_permission', {'tool': tool, 'arguments': args})
                            permission = await self._wait_for_tool_permission()
                            
                            valid_permissions = ['allow_once', 'allow_session', 'deny']
                            if permission not in valid_permissions:
                                Logger.warn(f"Invalid permission value '{permission}', defaulting to 'deny'")
                                permission = 'deny'
                            
                            if permission == 'allow_once':
                                Logger.tool(tool, args)
                                result = await asyncio.to_thread(execute_tool, tool, args)
                                Logger.tool_result(tool, result)
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'status': result.get('status', 'error'), 'result': result.get('result', {})})
                                results.append(result)
                            elif permission == 'allow_session':
                                # MCP tools are remembered per server so one
                                # approval does not have to be repeated for
                                # every tool the server exposes.
                                if is_mcp_tool(tool):
                                    server = self._mcp_server_of(tool)
                                    if server:
                                        self._add_allowed_tool(f"mcp__{server}__*")
                                self._add_allowed_tool(tool)
                                Logger.tool(tool, args)
                                result = await asyncio.to_thread(execute_tool, tool, args)
                                Logger.tool_result(tool, result)
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'status': result.get('status', 'error'), 'result': result.get('result', {})})
                                results.append(result)
                            elif permission == 'deny':
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'denied': True, 'status': 'error'})
                                result = {'error': 'Tool execution denied by user'}
                                results.append(result)
                        else:
                            Logger.tool(tool, args)
                            result = await asyncio.to_thread(execute_tool, tool, args)
                            Logger.tool_result(tool, result)
                            self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'status': result.get('status', 'error'), 'result': result.get('result', {})})
                            results.append(result)
                        continue
                    
                    
                    
                    elif evt_type == 'stream_text':
                        self._call_callback('on_stream_text', event.get('value'))
                        continue

                    elif evt_type == 'tool_intent':
                        # Fires while the action's arguments are still
                        # streaming, so the UI can show activity before the
                        # tool is dispatched. Wrapper-intercepted tools
                        # (user_response/ask_questions) never reach
                        # on_tool_start, so they must clear it here instead.
                        tool_name = event.get('value') or ''
                        if tool_name in WRAPPER_INTERCEPTED_TOOLS:
                            self._call_callback('on_tool_intent_end', {'tool': tool_name})
                        else:
                            self._call_callback('on_tool_intent', {'tool': tool_name})
                        continue

                    elif evt_type == 'summary_title':
                        self._call_callback('on_thinking_title', event.get('value'))
                        continue
                    
                    elif evt_type == 'reasoning_start':
                        reasoning_streamed = True
                        self._call_callback('on_reasoning_start', None)
                        continue

                    elif evt_type == 'reasoning_chunk':
                        self._call_callback('on_reasoning_chunk', event.get('value') or '')
                        continue

                    elif evt_type == 'reasoning_end':
                        self._call_callback('on_reasoning_end', None)
                        continue

                    elif evt_type == 'reasoning':
                        # The complete value is only rendered when chunks did
                        # not stream (e.g. a malformed stream recovered from
                        # the final JSON parse). The parse_stream sentinel
                        # carries value=None and is ignored.
                        text = event.get('value')
                        if text and not reasoning_streamed:
                            self._call_callback('on_reasoning_full', text)
                        continue
                    
                except Exception as ex:
                    Logger.error(traceback.format_exc())

            # Stream-end flush for ask_questions: open the widget once with
            # the merged set from the whole turn (terminal — same as before,
            # same-turn tool results are not fed back on this path).
            if pending_questions:
                # Finalize the streaming widget without duplicating text.
                self._call_callback('on_finish', '')
                self._call_callback('on_questions', {'tool': 'ask_questions', 'arguments': {'questions': pending_questions}})
                self._call_callback('on_status', 'finished')
                return

            # Upload all collected tool results as a single file
            if action_received and results:
                # if json_size_kb(results) > 118:
                #     # Results too large for text prompt — upload as file attachment
                #     try:
                #         file_obj = await asyncio.to_thread(upload_file_content, json.dumps(results), 'tool_output.txt')
                #         # Trigger server-side parsing and wait until status is 'success'
                #         file_id = file_obj.get('id', '')
                #         self._call_callback('on_status', 'Parsing.....')
                #         if file_id:
                #             await asyncio.to_thread(_trigger_file_parse, file_id)
                #             await asyncio.to_thread(_wait_for_file_parse_status, file_id)
                #         self._call_callback('on_status', '')
                #         files_to_send = [file_obj]
                #         last_tool_file = file_obj  # Save for retry scenarios
                #         prompt = "The tools output is in this uploaded file 'tool_output.txt'"
                #         Logger.info(f"Uploaded {len(results)} tool result(s) as file attachment ({json_size_kb(results):.1f}KB)")
                #     except Exception as upload_err:
                #         Logger.warn(f"File upload failed, falling back to text: {upload_err}")
                #         prompt = f"{json.dumps(results)}"
                # else:
                prompt = f"{json.dumps(results)}"

            # Todos sequencing overrides the results-feedback prompt: each
            # pending todo is sent as its own sub-prompt turn (or a bounce
            # demanding verification evidence). Retry paths above `continue`
            # past this point with their own prompts.
            if todos_next_prompt is not None:
                prompt = todos_next_prompt

            if rate_limited_retry:
                from app.agent.configData import remove_first_token, get_token_count
                current_count = get_token_count()
                if current_count <= 1:
                    Logger.error("RateLimited but no additional tokens available.")
                    self._call_callback('on_error', "Rate limited and no additional tokens available.")
                    return

                # Step 1: Download all chats from the current (rate-limited) account
                all_chats_data = None
                try:
                    self._call_callback('on_status', 'Uploading the current chats')
                    all_chats_data = await asyncio.to_thread(self.client.fetch_all_chats)
                    Logger.info(f"Downloaded {len(all_chats_data.get('data', []))} chat(s) from rate-limited account.")
                except Exception as fetch_err:
                    Logger.error(f"Failed to download all chats before token rotation: {fetch_err}")
                    Logger.error(traceback.format_exc())
                    self._call_callback('on_error', f"Failed to download chats before token rotation: {fetch_err}")
                    return

                # Step 2: Remove (discard) the rate-limited (first) token
                if not remove_first_token():
                    Logger.error("Failed to remove first token in cookies.json.")
                    self._call_callback('on_error', "Failed to remove rate-limited token.")
                    return

                # Step 3 & 4: Recreate client - this auto-selects the new first token
                self.client = create_client(mode=self.mode, model=self.model)
                Logger.info("Client recreated with next available token.")

                # Step 5: Upload all chats to the new account (in-memory upload)
                chats_list = all_chats_data.get('data', [])
                # chat_index = next(
                #     (i for i, c in enumerate(chats_list) if c.get('id') == self.session_id),
                #     None
                # )
                # if chat_index is None:
                #     Logger.error(f"Current session_id '{self.session_id}' not found in downloaded chats.")
                #     chat_index = 0  # Fallback to first chat
                chat_index=len(chats_list)-1

                Logger.info(f"Found current session_id in downloaded chats at index {chat_index}.")


                try:
                    self._call_callback('on_status', 'Uploading the chats to the other account')
                    upload_result = await asyncio.to_thread(self.client.upload_chat, all_chats_data)
                    Logger.info(f"Uploaded chats to new account: {upload_result}")
                    self._call_callback('on_error_display', f"Migrated {len(all_chats_data.get('data', []))} chat(s) to new account.")
                    Logger.info(f"Selected chat index after migration: {chat_index}")
                except Exception as upload_err:
                    Logger.error(f"Failed to upload chats to new account: {upload_err}")
                    Logger.error(traceback.format_exc())
                    self._call_callback('on_error_display', f"Warning: failed to migrate chats: {upload_err}")


                # Step 5.5: Update system prompt on the new account after migration
                # Reuse the remembered choice so token removal preserves the persona.
                try:
                    self._call_callback('on_status', 'Uploading the system prompt.')
                    instruction = await asyncio.to_thread(
                        self._compose_system_prompt, self.system_prompt_choice
                    )
                    await asyncio.to_thread(self.client.update_system_prompt, instruction)
                    await asyncio.to_thread(self.client.update_settings)
                    self.system_prompt = instruction
                    self.system_prompt_mcp_signature = mcp_prompt_signature()
                    Logger.info(
                        "System prompt updated on new account after token removal "
                        f"(choice={self.system_prompt_choice}, "
                        f"MCP signature={self.system_prompt_mcp_signature or 'none'})."
                    )
                except Exception as prompt_err:
                    Logger.warn(f"Failed to update system prompt on new account: {prompt_err}")
                    # Step 6: Fetch chats from the new account and select the first one
                    
                    self._call_callback('on_error_display', "Token removed. Retrying with new account...")
                    await asyncio.sleep(2)
                    

                try:
                    self._call_callback('on_status', 'Selecting the current chat')
                    new_chats = await asyncio.to_thread(self.client.fetch_all_chats)
                    new_chats= new_chats.get('data', [])
                    if new_chats and len(new_chats) > 0:
                        first_chat = new_chats[chat_index]
                        self.session_id = first_chat.get('id')
                        self.parent_message_id = await asyncio.to_thread(self.client.get_chat_parent_Id, self.session_id)
                        self.previous_message_id = self.parent_message_id
                        Logger.info(f"Selected first chat from new account: session_id={self.session_id}, parent_id={self.parent_message_id}")
                        self._call_callback('on_error_display', f"Resuming with chat: {self.session_id}")
                    else:
                        Logger.warn("No chats found in new account after upload. Starting fresh session.")
                        self.session_id = None
                        self.parent_message_id = None
                        self.previous_message_id = None
                except Exception as fetch_err:
                    Logger.error(f"Failed to fetch chats from new account: {fetch_err}")
                    Logger.error(traceback.format_exc())
                    self._call_callback('on_error_display', f"Warning: failed to fetch chats: {fetch_err}")
                    self.session_id = None
                    self.parent_message_id = None
                    self.previous_message_id = None

                if last_tool_file is not None:
                    files_to_send = [last_tool_file]
                    prompt = "The tools output is in this uploaded file 'tool_output.txt'"
                continue

            if timeout_retry or quota_retry or limit_retry:
                # Resend the same prompt with the restored previous parent_message_id
                Logger.warn(f"timeout : {timeout_retry} ---- quota : {quota_retry} ---- limit : {limit_retry}")
                # If tools were executed previously, resend the tool output file
                if last_tool_file is not None:
                    prompt = "The tools output is in this uploaded file 'tool_output.txt'"
                    files_to_send = [last_tool_file]
                continue
            
            if not action_received:
                no_action_retries += 1
                if no_action_retries > MAX_NO_ACTION_RETRIES:
                    # Safety net: the model keeps finishing without any tool call
                    # or usable content (e.g. it already burned the quota).
                    # Retrying further would only waste tokens, so stop.
                    Logger.error(
                        f"No usable action after {no_action_retries} consecutive no-action turns; stopping."
                    )
                    try:
                        self.client.StopSendingPrompt(self.session_id, self.previous_message_id)
                        self.client.StopSendingPrompt(self.session_id, self.parent_message_id)
                    except Exception as stop_err:
                        Logger.error(f"Failed to stop prompt on no-action cap: {stop_err}")
                    self._call_callback(
                        'on_error',
                        "The model did not return a usable response after several attempts. "
                        "Please try again, or switch models with /model.",
                    )
                    return
                Logger.warn(f"{self.parent_message_id} - {self.previous_message_id} ==> this message isn't good\nStatus: {status} - Action Rec: {action_received} - \nPrompt: {prompt}")
                # self.client.StopSendingPrompt(self.session_id,self.parent_message_id)
                # self.client.StopSendingPrompt(self.session_id,self.previous_message_id)
                self.parent_message_id=self.previous_message_id
                # If tools were executed previously, resend the tool output file with the prompt
                if last_tool_file is not None:
                    files_to_send = [last_tool_file]
                    prompt = "The tools output is in this uploaded file 'tool_output.txt'"
                    Logger.info("Resending previous tool output file with no-action retry")
                if json.dumps(EXPECTED_TOOLS) not in prompt:
                    expected = get_expected_tools()
                    prompt+= f".\nyou should request tool from these \n{json.dumps(expected)}"
                continue

    
    async def _wait_for_response(self) -> Optional[str]:
        """Wait asynchronously for the user to provide a response to the agent's question."""
        self.response_event.clear()
        self.pending_response = None
        
        # Wait for response asynchronously (with timeout)
        try:
            await asyncio.wait_for(self.response_event.wait(), timeout=self.response_timeout)
        except asyncio.TimeoutError:
            self._call_callback('on_error', f'Timeout waiting for user response ({self.response_timeout}s)')
            return None
        
        return self.pending_response
    
    def provide_response(self, response: str):
        """Provide a response to the agent's question from the UI."""
        self.pending_response = response
        self.response_event.set()
    
    async def _wait_for_tool_permission(self) -> Optional[str]:
        """Wait asynchronously for the user to provide permission for tool execution."""
        self.tool_permission_event.clear()
        self.pending_tool_permission = None
        
        # Wait for permission asynchronously (with timeout)
        try:
            await asyncio.wait_for(self.tool_permission_event.wait(), timeout=self.response_timeout)
        except asyncio.TimeoutError:
            self._call_callback('on_error', f'Timeout waiting for tool permission ({self.response_timeout}s)')
            return 'deny'
        
        return self.pending_tool_permission
    
    def provide_tool_permission(self, permission: str):
        """Provide permission decision for tool execution from the UI."""
        self.pending_tool_permission = permission
        self.tool_permission_event.set()
    
    def _call_callback(self, name: str, data: Any):
        """Call a registered callback safely from async context."""
        if name in self.callbacks:
            callback = self.callbacks[name]
            try:
                # In async context, use call_later to schedule on the event loop
                # This ensures UI updates happen safely from async tasks
                self.app.call_later(callback, data)
            except Exception as e:
                Logger.error(f"Callback error '{name}': {e}")
                Logger.error(traceback.format_exc())

    def _make_captcha_progress_callback(self):
        """Build a thread-safe progress callback for the captcha solver.

        The solver runs in a worker thread (via asyncio.to_thread), so UI
        updates are marshalled back onto the app event loop.
        """
        def progress(message: str):
            try:
                self.app.call_from_thread(self._handle_captcha_progress, message)
            except Exception:
                Logger.info(f"Captcha progress: {message}")
        return progress

    def _handle_captcha_progress(self, message: str):
        """Write a captcha progress line into the conversation (runs on the event loop)."""
        callback = self.callbacks.get('on_captcha_progress')
        if callback:
            callback(message)

    def cancel(self):
        """Cancel the running agent task."""
        if self.running:
            # Cancel the asyncio task
            if self._task and not self._task.done():
                self._task.cancel()
            self.running = False
            Logger.info("Agent cancelled")
    
    def update_model(self, model_name: str):
        """Update the model used by the agent, recreating the client with the new model while preserving mode."""
        self.client = create_client(mode=self.mode, model=model_name)
        self.model=model_name
        Logger.info(f"Agent model updated to: {model_name} (client recreated)")
        return True

    def toggle_mode(self):
        """Toggle between normal and thinking mode, recreating the client with the new mode."""
        self.mode = "thinking" if self.mode == "normal" else "normal"
        self.client = create_client(mode=self.mode,model=self.model)
        Logger.info(f"Agent mode toggled to: {self.mode}")
        return self.mode
