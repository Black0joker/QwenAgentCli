"""Unit tests for AgentWrapper pure helpers and small state methods."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app import agent_wrapper as aw


class FakeApp:
    def __init__(self):
        self.calls = []

    def call_later(self, callback, data):
        self.calls.append((callback, data))
        callback(data)

    def call_from_thread(self, callback, data):
        callback(data)


def make_wrapper():
    app = FakeApp()
    wrapper = aw.AgentWrapper(app)
    wrapper.callbacks = {}
    return wrapper, app


def test_accumulate_ask_questions_valid_and_invalid():
    collected = aw.accumulate_ask_questions(
        [],
        {
            "questions": [
                {"question": "  Q1  ", "options": [" a ", "b"]},
                "not a dict",
                {"question": "", "options": ["a"]},
                {"question": "Q2", "options": []},
                {"question": "Q3", "options": ["a", ""]},
                {"question": "Q4", "options": ["c"]},
            ]
        },
    )
    assert collected == [
        {"question": "Q1", "options": ["a", "b"]},
        {"question": "Q4", "options": ["c"]},
    ]


def test_accumulate_ask_questions_handles_bad_inputs():
    assert aw.accumulate_ask_questions(None, None) == []
    assert aw.accumulate_ask_questions([], {"questions": "no"}) == []


def test_accumulate_ask_questions_caps_items(monkeypatch):
    monkeypatch.setattr(aw, "MAX_QUESTIONS_PER_TURN", 2)
    collected = aw.accumulate_ask_questions(
        [],
        {
            "questions": [
                {"question": "Q1", "options": ["a"]},
                {"question": "Q2", "options": ["a"]},
                {"question": "Q3", "options": ["a"]},
            ]
        },
    )
    assert len(collected) == 2


def test_validate_todos_payload_errors():
    assert aw.validate_todos_payload(None)[0]
    assert aw.validate_todos_payload({})[0]
    assert aw.validate_todos_payload({"todos": []})[0]
    assert aw.validate_todos_payload({"todos": ["x"]})[0]
    assert aw.validate_todos_payload({"todos": [{"content": "", "status": "pending"}]})[0]
    assert aw.validate_todos_payload({"todos": [{"content": "x", "status": "nope"}]})[0]
    assert aw.validate_todos_payload(
        {"todos": [{"content": "x", "status": "pending", "verification": 1}]}
    )[0]


def test_validate_todos_payload_normalizes_and_coerces():
    error, result = aw.validate_todos_payload(
        {
            "todos": [
                {"content": "  first  ", "status": "completed", "verification": " ran tests "},
                {"content": "second", "status": "in_progress"},
            ]
        }
    )
    assert error is None
    normalized, coerced = result
    assert coerced is True
    assert normalized == [
        {"content": "first", "status": "completed", "verification": "ran tests"},
        {"content": "second", "status": "pending", "verification": ""},
    ]


def test_todos_evidence_gaps():
    previous = [
        {"content": "a", "status": "completed"},
        {"content": "b", "status": "pending"},
    ]
    updated = [
        {"content": "a", "status": "completed"},
        {"content": "b", "status": "completed"},
        {"content": "c", "status": "completed", "verification": "ok"},
    ]
    assert aw.todos_evidence_gaps(previous, updated) == ["b"]


def test_next_todo_subprompt_sequences_first_pending():
    wrapper, _ = make_wrapper()
    wrapper.todos = [
        {"content": "one", "status": "completed"},
        {"content": "two", "status": "pending"},
    ]
    prompt = wrapper._next_todo_subprompt()
    assert "Task 2/2: two" in prompt
    assert wrapper.todos[1]["status"] == "in_progress"
    assert wrapper._next_todo_subprompt() is None


def test_next_todo_subprompt_empty():
    wrapper, _ = make_wrapper()
    assert wrapper._next_todo_subprompt() is None
    wrapper.todos = [{"content": "x", "status": "completed"}]
    assert wrapper._next_todo_subprompt() is None


def test_set_system_prompt_choice_normalizes(monkeypatch):
    wrapper, _ = make_wrapper()
    monkeypatch.setattr(aw, "load_system_prompt_by_choice", lambda choice: f"prompt:{choice}")
    assert wrapper.set_system_prompt_choice("2") == "2"
    assert wrapper.system_prompt == "prompt:2"
    assert wrapper.set_system_prompt_choice(None) == aw.DEFAULT_SYSTEM_PROMPT_CHOICE
    assert wrapper.set_system_prompt_choice("unknown") == "unknown"


def test_set_system_prompt_choice_ignores_missing_file(monkeypatch):
    wrapper, _ = make_wrapper()

    def missing(choice):
        raise FileNotFoundError(choice)

    monkeypatch.setattr(aw, "load_system_prompt_by_choice", missing)
    assert wrapper.set_system_prompt_choice("1") == "1"


def test_allowed_tools_helpers():
    wrapper, _ = make_wrapper()
    assert "read_file" in wrapper._get_allowed_tools()
    wrapper._add_allowed_tool("write_file")
    assert "write_file" in wrapper._get_allowed_tools()
    # Returned set is a copy: mutating it must not mutate wrapper state.
    wrapper._get_allowed_tools().add("run_shell_command")
    assert "run_shell_command" not in wrapper.allowed_tools_session


def test_call_callback_uses_app_call_later():
    wrapper, app = make_wrapper()
    seen = []
    wrapper.callbacks["on_status"] = seen.append
    wrapper._call_callback("on_status", "running")
    assert seen == ["running"]
    assert app.calls


def test_call_callback_missing_and_error():
    wrapper, _ = make_wrapper()
    wrapper._call_callback("missing", "x")  # no-op

    def boom(_):
        raise RuntimeError("callback failed")

    wrapper.callbacks["on_status"] = boom
    wrapper._call_callback("on_status", "x")  # must not raise


def test_captcha_progress_callback_falls_back_without_app_method():
    class NoCallFromThread:
        def call_from_thread(self, *a):
            raise RuntimeError("not in thread")

    wrapper = aw.AgentWrapper(NoCallFromThread())
    wrapper._make_captcha_progress_callback()("hello")  # must not raise


def test_attach_file_and_clear(monkeypatch):
    wrapper, _ = make_wrapper()

    class Client:
        def upload_image(self, path):
            return {"name": path, "id": "f1"}

    wrapper.client = Client()
    assert wrapper.attach_file("a.png") == {"name": "a.png", "id": "f1"}
    assert wrapper.pending_files == [{"name": "a.png", "id": "f1"}]
    wrapper.clear_pending_files()
    assert wrapper.pending_files == []


def test_attach_file_requires_client():
    wrapper, _ = make_wrapper()
    with pytest.raises(RuntimeError, match="not initialized"):
        wrapper.attach_file("a.png")


def test_running_property_and_cancel(monkeypatch):
    wrapper, _ = make_wrapper()
    assert wrapper.running is False
    wrapper.running = True
    assert wrapper.running is True

    cancelled = []

    class Task:
        def done(self):
            return False

        def cancel(self):
            cancelled.append(True)

    wrapper._task = Task()
    wrapper.cancel()
    assert cancelled == [True]
    assert wrapper.running is False


@pytest.mark.asyncio
async def test_provide_response_and_tool_permission():
    wrapper, _ = make_wrapper()

    async def wait_response():
        return await wrapper._wait_for_response()

    task = asyncio.create_task(wait_response())
    await asyncio.sleep(0)
    wrapper.provide_response("yes")
    assert await task == "yes"

    async def wait_permission():
        return await wrapper._wait_for_tool_permission()

    task = asyncio.create_task(wait_permission())
    await asyncio.sleep(0)
    wrapper.provide_tool_permission("allow_once")
    assert await task == "allow_once"


@pytest.mark.asyncio
async def test_wait_for_response_timeout(monkeypatch):
    wrapper, _ = make_wrapper()
    wrapper.response_timeout = 0.01
    errors = []
    wrapper.callbacks["on_error"] = errors.append
    assert await wrapper._wait_for_response() is None
    assert errors and "Timeout" in errors[0]


@pytest.mark.asyncio
async def test_wait_for_tool_permission_timeout(monkeypatch):
    wrapper, _ = make_wrapper()
    wrapper.response_timeout = 0.01
    errors = []
    wrapper.callbacks["on_error"] = errors.append
    assert await wrapper._wait_for_tool_permission() == "deny"
    assert errors and "Timeout" in errors[0]


# ---------------------------------------------------------------------------
# MCP prompt injection + permission gate
# ---------------------------------------------------------------------------

def test_mcp_catalog_not_injected_when_stopped(monkeypatch):
    wrapper, _ = make_wrapper()

    class Dead:
        started = False

        def catalog(self):  # pragma: no cover - must not be called
            raise AssertionError("catalog must not be consulted")

    monkeypatch.setattr(aw, "get_mcp_manager", lambda: Dead())
    assert wrapper._inject_mcp_catalog("hello") == "hello"


def test_mcp_catalog_is_prepended(monkeypatch):
    wrapper, _ = make_wrapper()

    class Live:
        started = True

        def catalog(self):
            return "- mcp__fs__read {path: string} - read a file [read-only]"

    monkeypatch.setattr(aw, "get_mcp_manager", lambda: Live())
    injected = wrapper._inject_mcp_catalog("hello")
    assert injected.endswith("hello")
    assert "[MCP TOOLS]" in injected
    assert "mcp__fs__read" in injected


def test_mcp_catalog_failure_returns_prompt(monkeypatch):
    wrapper, _ = make_wrapper()

    class Boom:
        started = True

        def catalog(self):
            raise RuntimeError("nope")

    monkeypatch.setattr(aw, "get_mcp_manager", lambda: Boom())
    assert wrapper._inject_mcp_catalog("hello") == "hello"


def test_requires_permission_builtin_and_mcp(monkeypatch):
    wrapper, _ = make_wrapper()

    class Live:
        started = True

        def is_read_only(self, name):
            return name == "mcp__fs__read"

        def server_for(self, name):
            return name.split("__")[1]

    monkeypatch.setattr(aw, "get_mcp_manager", lambda: Live())

    # Built-ins still prompt unless already allowed.
    assert wrapper._requires_permission("write_file") is True
    assert wrapper._requires_permission("read_file") is False  # pre-allowed
    # Read-only MCP tools run unattended; write-capable ones prompt.
    assert wrapper._requires_permission("mcp__fs__read") is False
    assert wrapper._requires_permission("mcp__fs__write") is True


def test_requires_permission_respects_server_allowlist(monkeypatch):
    wrapper, _ = make_wrapper()

    class Live:
        started = True

        def is_read_only(self, name):
            return False

        def server_for(self, name):
            return name.split("__")[1]

    monkeypatch.setattr(aw, "get_mcp_manager", lambda: Live())
    wrapper._add_allowed_tool("mcp__fs__*")
    assert wrapper._requires_permission("mcp__fs__write") is False
    assert wrapper._requires_permission("mcp__git__commit") is True


def test_mcp_permission_check_fails_safe(monkeypatch):
    wrapper, _ = make_wrapper()

    def boom():
        raise RuntimeError("manager unavailable")

    monkeypatch.setattr(aw, "get_mcp_manager", boom)
    assert wrapper._requires_permission("mcp__fs__write") is True
