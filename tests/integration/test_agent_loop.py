"""Integration tests for the AgentWrapper loop (mocked client, no network).

These tests exercise the real ``_run_agent_task`` / ``_run_agent_loop`` code
with a fake ``QwenClient``, a scripted event stream, and a mocked tool
dispatcher. Nothing here touches chat.qwen.ai, requests, Selenium, or Chrome.
"""

from __future__ import annotations

import asyncio
import json
from collections import defaultdict
from types import SimpleNamespace

import pytest
import requests

from app import agent_wrapper as aw


class FakeApp:
    """Minimal Textual app stand-in: callbacks run synchronously."""

    def call_later(self, callback, data):
        callback(data)

    def call_from_thread(self, callback, data):
        callback(data)


class FakeClient:
    def __init__(self, responses, cookies=None):
        self._cookies = {"token": "fake"} if cookies is None else cookies
        # QwenClient.session is a requests.Session; only the cookie jar is used.
        self.session = SimpleNamespace(cookies=requests.cookies.RequestsCookieJar())
        self.responses = list(responses)
        self.sent = []
        self.stopped = []
        self.created = 0
        self.system_prompt = None
        self.settings_updated = 0

    def create_chat(self):
        self.created += 1
        return "chat-1"

    def send_prompt(self, prompt, chat_id, parent_message_id=None, files=None):
        self.sent.append(
            {
                "prompt": prompt,
                "chat_id": chat_id,
                "parent": parent_message_id,
                "files": files,
            }
        )
        if not self.responses:
            raise AssertionError("FakeClient ran out of scripted responses")
        return self.responses.pop(0)

    def StopSendingPrompt(self, chat_id, parent_message_id):
        self.stopped.append((chat_id, parent_message_id))

    def upload_image(self, path):
        return {"name": path, "id": "file-1"}

    def fetch_all_chats(self):
        return {"data": []}

    def upload_chat(self, data):
        return {"success": True}

    def get_chat_parent_Id(self, chat_id):
        return None

    def update_system_prompt(self, instruction):
        self.system_prompt = instruction

    def update_settings(self):
        self.settings_updated += 1


CALLBACK_NAMES = (
    "on_message",
    "on_tool",
    "on_tool_start",
    "on_status",
    "on_finish",
    "on_error",
    "on_error_display",
    "on_error_warnning",
    "on_stream_text",
    "on_thinking_title",
    "on_tool_permission",
    "on_questions",
    "on_captcha_progress",
    "on_model_fallback",
    "on_reasoning_start",
    "on_reasoning_chunk",
    "on_reasoning_end",
    "on_reasoning_full",
)


def build_wrapper(responses, cookies=None):
    app = FakeApp()
    wrapper = aw.AgentWrapper(app)
    wrapper.client = FakeClient(responses, cookies=cookies)
    events = defaultdict(list)
    wrapper.register_callbacks(
        {name: (lambda data, _name=name: events[_name].append(data)) for name in CALLBACK_NAMES}
    )
    return wrapper, events


@pytest.fixture
def stream_batches(monkeypatch):
    """Patch stream_events and return a queue of event lists, one per prompt.

    ``AgentWrapper`` pumps stream events through an ``asyncio.Queue`` from a
    real worker thread. ``asyncio.Queue.put_nowait`` is not thread-safe, so the
    event loop can miss the wakeup and hang. Tests replace the thread with an
    inline runner: all events are queued before the consumer awaits them.
    """
    import threading

    class InlineStreamThread(threading.Thread):
        """Run only the stream worker inline; leave pool threads untouched."""

        _inlined = False

        def start(self):
            if getattr(self._target, "__name__", "") == "_stream_worker":
                self._inlined = True
                self._target()
            else:
                super().start()

        def join(self, timeout=None):
            if self._inlined:
                return
            super().join(timeout)

    monkeypatch.setattr(threading, "Thread", InlineStreamThread)

    batches = []

    def fake_stream_events(_response):
        if not batches:
            raise AssertionError("No scripted stream batch left")
        return iter(batches.pop(0))

    monkeypatch.setattr(aw, "stream_events", fake_stream_events)
    return batches


@pytest.fixture
def fast_sleep(monkeypatch):
    """Collapse retry backoff sleeps while keeping the event loop yielding."""
    real_sleep = asyncio.sleep

    async def _fast_sleep(_seconds):
        await real_sleep(0)

    monkeypatch.setattr(aw.asyncio, "sleep", _fast_sleep)


def user_response(description="Done"):
    return {
        "type": "action",
        "value": {
            "id": "resp-action",
            "tool": "user_response",
            "arguments": {"description": description},
        },
    }


async def run_wrapper(wrapper, prompt="hello"):
    wrapper.run(prompt)
    assert wrapper._task is not None
    await wrapper._task
    assert wrapper.running is False


async def test_simple_user_response_finishes_run(stream_batches):
    wrapper, events = build_wrapper(["resp-1"])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {"type": "stream_text", "value": "Hello"},
            user_response("Hello"),
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert wrapper.client.created == 1
    assert wrapper.client.sent[0]["prompt"] == "hi"
    assert wrapper.client.sent[0]["chat_id"] == "chat-1"
    assert wrapper.client.sent[0]["parent"] is None
    assert events["on_stream_text"] == ["Hello"]
    assert events["on_finish"] == [""]
    assert events["on_status"][-1] == "finished"
    assert wrapper.parent_message_id == "msg-1"
    assert wrapper.total_tokens == 0


async def test_tool_result_is_fed_back_to_next_prompt(stream_batches, monkeypatch):
    wrapper, events = build_wrapper(["resp-1", "resp-2"])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {
                "type": "action",
                "value": {
                    "id": "a1",
                    "tool": "read_file",
                    "arguments": {"path": "a.txt"},
                },
            },
        ]
    )
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-2"},
            user_response("Read it"),
        ]
    )

    tool_calls = []

    def fake_execute_tool(name, args):
        tool_calls.append((name, args))
        return {
            "status": "success",
            "tool": name,
            "result": {"path": args["path"], "content": "data"},
        }

    monkeypatch.setattr(aw, "execute_tool", fake_execute_tool)

    await run_wrapper(wrapper, "read a.txt")

    assert tool_calls == [("read_file", {"path": "a.txt"})]
    assert len(wrapper.client.sent) == 2
    feedback = json.loads(wrapper.client.sent[1]["prompt"])
    assert feedback[0]["tool"] == "read_file"
    assert feedback[0]["result"]["content"] == "data"
    assert events["on_tool_start"][0]["tool"] == "read_file"
    assert events["on_tool"][0]["status"] == "success"
    assert wrapper.parent_message_id == "msg-2"


async def test_captcha_retry_solves_then_resends(
    stream_batches, monkeypatch, fast_sleep
):
    from app.agent import captcha_solver

    wrapper, events = build_wrapper(
        [{"error": "captcha", "url": "https://punish.example/x"}, "resp-2"]
    )
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-2"},
            user_response("Solved"),
        ]
    )

    solved = []

    def fake_solve(session, on_progress=None):
        solved.append(session)
        if on_progress:
            on_progress("solving captcha inline")
        return "x5sec-token"

    monkeypatch.setattr(captcha_solver, "solve_captcha", fake_solve)

    await run_wrapper(wrapper, "hi")

    assert solved and solved[0] is wrapper.client.session
    assert wrapper.client.session.cookies.get("x5sec") == "x5sec-token"
    assert len(wrapper.client.sent) == 2
    assert any("Security check detected" in m for m in events["on_captcha_progress"])
    assert any("solving captcha inline" in m for m in events["on_captcha_progress"])
    assert any("Captcha solved" in m for m in events["on_captcha_progress"])
    assert events["on_error"] == []


async def test_captcha_failure_reports_error_and_stops(
    stream_batches, monkeypatch, fast_sleep
):
    from app.agent import captcha_solver

    wrapper, events = build_wrapper([{"error": "captcha", "url": "https://punish"}])
    monkeypatch.setattr(captcha_solver, "solve_captcha", lambda *a, **k: None)

    await run_wrapper(wrapper, "hi")

    assert len(wrapper.client.sent) == 1
    assert events["on_error"] == [
        "Captcha was not solved. Please try again."
    ]
    assert events["on_status"][-1] == "finished"


async def test_timeout_retries_same_prompt_with_previous_parent(
    stream_batches, fast_sleep
):
    wrapper, events = build_wrapper(["resp-1", "resp-2"])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {"type": "error", "code": "Timeout", "value": "stream stalled"},
        ]
    )
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-2"},
            user_response("Recovered"),
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert len(wrapper.client.sent) == 2
    assert wrapper.client.sent[0]["prompt"] == "hi"
    assert wrapper.client.sent[1]["prompt"] == "hi"
    assert wrapper.client.sent[1]["parent"] is None
    assert wrapper.client.stopped
    assert any("Retrying" in m for m in events["on_error_display"])
    assert wrapper.parent_message_id == "msg-2"


async def test_ask_questions_are_merged_and_flushed_once(stream_batches):
    wrapper, events = build_wrapper(["resp-1"])
    q1 = {"question": "Pick one", "options": ["a", "b"]}
    q2 = {"question": "Pick two", "options": ["c", "d"]}
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {
                "type": "action",
                "value": {
                    "id": "q1",
                    "tool": "ask_questions",
                    "arguments": {"questions": [q1]},
                },
            },
            {
                "type": "action",
                "value": {
                    "id": "q2",
                    "tool": "ask_questions",
                    "arguments": {"questions": [q2]},
                },
            },
        ]
    )

    await run_wrapper(wrapper, "ask me")

    assert len(wrapper.client.sent) == 1
    assert len(events["on_questions"]) == 1
    payload = events["on_questions"][0]
    assert payload["tool"] == "ask_questions"
    assert payload["arguments"]["questions"] == [q1, q2]
    assert events["on_finish"] == [""]
    assert events["on_status"][-1] == "finished"


async def test_todos_sequence_sends_one_task_per_turn(stream_batches):
    wrapper, events = build_wrapper(["resp-1", "resp-2"])
    todos = [
        {"content": "first task", "status": "pending"},
        {"content": "second task", "status": "pending"},
    ]
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {
                "type": "action",
                "value": {
                    "id": "t1",
                    "tool": "todos",
                    "arguments": {"todos": todos},
                },
            },
        ]
    )
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-2"},
            user_response("First done"),
        ]
    )

    await run_wrapper(wrapper, "plan the work")

    assert len(wrapper.client.sent) == 2
    subprompt = wrapper.client.sent[1]["prompt"]
    assert subprompt.startswith("Task 1/2: first task")
    assert "Do not mark completed without verification evidence" in subprompt
    assert wrapper.todos[0]["status"] == "in_progress"
    assert wrapper.todos[1]["status"] == "pending"
    assert events["on_tool"][0]["tool"] == "todos"
    assert events["on_tool_start"][0]["tool"] == "todos"


async def test_todos_completion_without_verification_is_bounced(stream_batches):
    wrapper, events = build_wrapper(["resp-1", "resp-2"])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {
                "type": "action",
                "value": {
                    "id": "t1",
                    "tool": "todos",
                    "arguments": {
                        "todos": [{"content": "finish me", "status": "completed"}]
                    },
                },
            },
        ]
    )
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-2"},
            user_response("Will verify"),
        ]
    )

    await run_wrapper(wrapper, "do it")

    assert wrapper.todos == []  # rejected update is not stored
    bounce = wrapper.client.sent[1]["prompt"]
    assert bounce.startswith("Todo completion NOT accepted for: finish me")
    assert events["on_tool"][0]["status"] == "success"
    assert "NOT accepted" in events["on_tool"][0]["result"]["note"]


async def test_no_action_turn_is_retried_with_tool_hint(stream_batches):
    wrapper, _events = build_wrapper(["resp-1", "resp-2"])
    stream_batches.append([{"type": "response_id", "value": "msg-1"}])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-2"},
            user_response("Now with a tool"),
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert len(wrapper.client.sent) == 2
    retry_prompt = wrapper.client.sent[1]["prompt"]
    assert retry_prompt.startswith("hi")
    assert "you should request tool from these" in retry_prompt


async def test_rate_limited_without_spare_token_reports_error(
    stream_batches, monkeypatch
):
    from app.agent import configData

    wrapper, events = build_wrapper(["resp-1"])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {"type": "error", "code": "RateLimited", "value": "slow down"},
        ]
    )
    monkeypatch.setattr(configData, "get_token_count", lambda: 1)

    await run_wrapper(wrapper, "hi")

    assert len(wrapper.client.sent) == 1
    assert events["on_error"] == [
        "Rate limited and no additional tokens available."
    ]


async def test_limit_reached_falls_back_to_next_model_and_resends(
    stream_batches, monkeypatch
):
    wrapper, events = build_wrapper(["resp-1", "resp-2"])
    created = []

    def fake_create_client(mode=None, model=None):
        created.append({"mode": mode, "model": model})
        return wrapper.client

    monkeypatch.setattr(aw, "create_client", fake_create_client)

    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {
                "type": "limit_reached",
                "value": "You've reached today's Qwen4-Max limit.",
                "recovery_time": 1797092719000,
            },
        ]
    )
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-2"},
            user_response("Recovered"),
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert len(wrapper.client.sent) == 2
    assert wrapper.client.sent[0]["prompt"] == "hi"
    assert wrapper.client.sent[1]["prompt"] == "hi"
    # The limited answer must not become the retry's parent message.
    assert wrapper.client.sent[1]["parent"] is None
    assert wrapper.model == "qwen3.8-max"
    assert created == [{"mode": "thinking", "model": "qwen3.8-max"}]
    payload = events["on_model_fallback"][0]
    assert payload["from"] == "qwen4-max"
    assert payload["to"] == "qwen3.8-max"
    assert payload["reset_at"]
    assert events["on_error"] == []
    assert events["on_status"][-1] == "finished"
    assert wrapper.parent_message_id == "msg-2"


async def test_repeated_limits_walk_down_the_whole_model_chain(
    stream_batches, monkeypatch
):
    wrapper, events = build_wrapper(["resp-1", "resp-2", "resp-3"])
    monkeypatch.setattr(
        aw, "create_client", lambda mode=None, model=None: wrapper.client
    )

    for _ in range(2):
        stream_batches.append(
            [
                {"type": "response_id", "value": "msg-x"},
                {
                    "type": "limit_reached",
                    "value": "You've reached today's limit.",
                    "recovery_time": 1797092719000,
                },
            ]
        )
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-3"},
            user_response("Recovered"),
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert wrapper.model == "qwen3.7-max"
    assert [p["to"] for p in events["on_model_fallback"]] == [
        "qwen3.8-max",
        "qwen3.7-max",
    ]
    assert len(wrapper.client.sent) == 3
    assert events["on_error"] == []


async def test_limit_reached_on_lowest_model_is_terminal(stream_batches):
    wrapper, events = build_wrapper(["resp-1"])
    wrapper.model = "qwen3.7-plus"
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {
                "type": "limit_reached",
                "value": "You've reached today's Qwen3.7-Plus limit.",
                "recovery_time": 1797092719000,
            },
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert len(wrapper.client.sent) == 1
    assert events["on_model_fallback"] == []
    assert len(events["on_error"]) == 1
    assert "You've reached today's Qwen3.7-Plus limit." in events["on_error"][0]
    assert "resets around" in events["on_error"][0]


async def test_reasoning_chunks_are_forwarded_and_full_event_suppressed(
    stream_batches,
):
    wrapper, events = build_wrapper(["resp-1"])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {"type": "reasoning_start"},
            {"type": "reasoning_chunk", "value": "think"},
            {"type": "reasoning_chunk", "value": "ing"},
            {"type": "reasoning_end"},
            {"type": "reasoning", "value": "thinking"},
            user_response("Done"),
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert events["on_reasoning_start"] == [None]
    assert events["on_reasoning_chunk"] == ["think", "ing"]
    assert events["on_reasoning_end"] == [None]
    # The complete event must not duplicate the streamed block.
    assert events["on_reasoning_full"] == []


async def test_reasoning_full_event_renders_when_no_chunks_streamed(
    stream_batches,
):
    wrapper, events = build_wrapper(["resp-1"])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {"type": "reasoning", "value": "Recovered reasoning"},
            user_response("Done"),
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert events["on_reasoning_full"] == ["Recovered reasoning"]
    assert events["on_reasoning_chunk"] == []


async def test_reasoning_sentinel_without_value_is_ignored(stream_batches):
    wrapper, events = build_wrapper(["resp-1"])
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {"type": "reasoning", "value": None},
            user_response("Done"),
        ]
    )

    await run_wrapper(wrapper, "hi")

    assert events["on_reasoning_full"] == []
    assert events["on_reasoning_start"] == []


async def test_tokenless_client_warns_and_never_sends(stream_batches):
    wrapper, events = build_wrapper([], cookies={})

    await run_wrapper(wrapper, "hi")

    assert wrapper.client.sent == []
    assert wrapper.client.created == 0
    assert events["on_error_warnning"] == [
        "There is no token. you should register a new account using `/register_account` command"
    ]
    assert events["on_status"][-1] == "finished"


@pytest.mark.parametrize(
    ("permission", "expect_executed"),
    [("allow_once", True), ("allow_session", True), ("deny", False)],
)
async def test_read_only_permission_branches(
    stream_batches, monkeypatch, permission, expect_executed
):
    wrapper, events = build_wrapper(["resp-1", "resp-2"])
    wrapper.permission_mode = "read-only"
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-1"},
            {
                "type": "action",
                "value": {
                    "id": "w1",
                    "tool": "write_file",
                    "arguments": {"path": "a.txt", "content": "x"},
                },
            },
        ]
    )
    stream_batches.append(
        [
            {"type": "response_id", "value": "msg-2"},
            user_response("Done"),
        ]
    )

    executed = []

    def fake_execute_tool(name, args):
        executed.append((name, args))
        return {"status": "success", "tool": name, "result": {}}

    monkeypatch.setattr(aw, "execute_tool", fake_execute_tool)

    async def fake_permission():
        return permission

    monkeypatch.setattr(wrapper, "_wait_for_tool_permission", fake_permission)

    await run_wrapper(wrapper, "write")

    assert events["on_tool_permission"] == [
        {"tool": "write_file", "arguments": {"path": "a.txt", "content": "x"}}
    ]
    assert bool(executed) is expect_executed
    if permission == "allow_session":
        assert "write_file" in wrapper.allowed_tools_session
    if permission == "deny":
        assert events["on_tool"][0]["denied"] is True
        feedback = json.loads(wrapper.client.sent[1]["prompt"])
        assert feedback[0]["error"] == "Tool execution denied by user"


async def test_run_ignored_while_already_running(stream_batches):
    wrapper, _events = build_wrapper(["resp-1"])
    wrapper.running = True

    wrapper.run("hi")

    assert wrapper._task is None
    assert wrapper.client.sent == []
