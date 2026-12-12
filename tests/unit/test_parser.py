"""Unit tests for the incremental SSE / action parser."""

from __future__ import annotations

import json

import pytest

from app.agent import parser


def _event(payload) -> str:
    return "data: " + json.dumps(payload)


def _created(response_id="r1", chat_id="c1"):
    return _event({"response.created": {"response_id": response_id, "chat_id": chat_id}})


def _chunk(content, response_id="r1", **delta):
    payload = {"response_id": response_id, "choices": [{"delta": {"phase": "answer", "content": content, **delta}}]}
    return _event(payload)


def _finished(response_id="r1"):
    return _event(
        {
            "response_id": response_id,
            "choices": [
                {
                    "delta": {
                        "phase": "answer",
                        "status": "finished",
                        "role": "assistant",
                        "content": "",
                    }
                }
            ],
        }
    )


def _limit_finished(
    response_id="r1",
    content=(
        "You've reached today's Qwen4-Max limit. "
        "Upgrade your membership or switch to another model above to continue."
    ),
    extra=None,
):
    return _event(
        {
            "response_id": response_id,
            "choices": [
                {
                    "delta": {
                        "phase": "answer",
                        "status": "finished",
                        "role": "assistant",
                        "content": content,
                        "extra": (
                            {"update_member": True, "recovery_time": 1797093300000}
                            if extra is None
                            else extra
                        ),
                    }
                }
            ],
        }
    )


class FakeStreamResponse:
    def __init__(self, lines):
        self._lines = lines
        self.closed = False

    def iter_lines(self, decode_unicode=False):
        yield from self._lines

    def close(self):
        self.closed = True


def test_parse_json_block_extracts_fenced_content():
    assert parser.parse_json_block('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert parser.parse_json_block('prefix ```json\n{"a": 1}\n``` suffix') == '{"a": 1}'
    assert parser.parse_json_block('{"a": 1}') == '{"a": 1}'
    assert parser.parse_json_block('```json\n{"a": 1}') == '{"a": 1}'


def test_parse_stream_emits_response_id_answer_chunks_and_finished():
    response = FakeStreamResponse(
        [
            "",
            _created(),
            _chunk("Hello "),
            _chunk("world"),
            _finished(),
            "data: [DONE]",
        ]
    )
    events = list(parser.parse_stream(response))
    types = [e["type"] for e in events]
    assert types == ["response_id", "answer_chunk", "answer_chunk", "finished", "closed"]
    assert events[0]["value"] == "r1"
    assert events[1]["value"] == "Hello "
    assert response.closed is True


def test_parse_stream_surfaces_limit_reached_notice():
    response = FakeStreamResponse([_created(), _limit_finished()])
    events = list(parser.parse_stream(response))
    types = [e["type"] for e in events]
    assert "limit_reached" in types
    assert "finished" not in types
    evt = next(e for e in events if e["type"] == "limit_reached")
    assert "reached today's" in evt["value"]
    assert evt["recovery_time"] == 1797093300000
    assert response.closed is True


def test_parse_stream_detects_limit_notice_by_text_without_flag():
    line = _limit_finished(
        extra={}, content="You've reached today's Qwen3.8-Max limit. Try again later."
    )
    events = list(parser.parse_stream(FakeStreamResponse([_created(), line])))
    assert any(e["type"] == "limit_reached" for e in events)
    assert not any(e["type"] == "finished" for e in events)


def test_parse_stream_emits_usage_and_summary_title():
    summary = _event(
        {
            "response_id": "r1",
            "choices": [
                {
                    "delta": {
                        "phase": "thinking_summary",
                        "content": "",
                        "extra": {"summary_title": {"content": ["Thinking..."]}},
                    }
                }
            ],
        }
    )
    usage = _event({"response_id": "r1", "usage": {"total_tokens": 42}})
    response = FakeStreamResponse([_created(), summary, summary, usage, _finished()])
    events = list(parser.parse_stream(response))
    assert {"type": "summary_title", "value": "Thinking..."} in events
    assert sum(1 for e in events if e["type"] == "summary_title") == 1
    assert {"type": "tokens", "value": 42} in events


def test_parse_stream_function_event_stops_turn():
    function = _event(
        {
            "response_id": "r1",
            "choices": [{"delta": {"role": "function", "name": "web_search", "content": ""}}],
        }
    )
    response = FakeStreamResponse([_created(), _chunk("before"), function, _chunk("after")])
    events = list(parser.parse_stream(response))
    assert events[-2] == {"type": "function", "name": "web_search"}
    assert events[-1]["type"] == "closed"


def test_parse_stream_keep_alive_warns_then_errors():
    keep_alive = _event({"response.info": {"action": "keep_alive"}})
    response = FakeStreamResponse([_created()] + [keep_alive] * 10)
    events = list(parser.parse_stream(response))
    warnings = [e for e in events if e["type"] == "warnning"]
    errors = [e for e in events if e["type"] == "error"]
    assert len(warnings) == 6  # emitted for counts 5..10
    assert errors and errors[0]["code"] == "Timeout"


def test_parse_stream_handles_rate_limited_envelope():
    envelope = json.dumps(
        {
            "success": False,
            "data": {
                "code": "RateLimited",
                "template": "Try again in {{num}} seconds",
                "num": "30",
                "details": "slow down",
            },
        }
    )
    # Error envelopes arrive as a bare JSON line before any SSE data line.
    response = FakeStreamResponse([envelope])
    events = list(parser.parse_stream(response))
    assert events[0] == {
        "type": "error",
        "code": "RateLimited",
        "value": "Try again in 30 seconds",
    }
    assert events[1]["code"] == "RateLimited"
    assert events[1]["value"] == "slow down"


def test_parse_stream_handles_error_object():
    error = _event({"error": {"code": "Bad_Request", "details": "nope"}})
    response = FakeStreamResponse([_created(), error])
    events = list(parser.parse_stream(response))
    assert {"type": "error", "code": "Bad_Request", "value": "nope"} in events


def test_parse_stream_ignores_non_data_lines_and_bad_json():
    response = FakeStreamResponse(["not json", ": comment", "data: {bad json}", _created(), _finished()])
    events = list(parser.parse_stream(response))
    assert events[0]["type"] == "response_id"


def _parse_chunks(chunks):
    return list(parser.parse_answer(iter([{"type": "answer_chunk", "value": c} for c in chunks])))


def test_parse_answer_emits_status_action_and_final():
    payload = json.dumps(
        {
            "status": "working",
            "reasoning": "because",
            "actions": [
                {
                    "id": "a1",
                    "tool": "user_response",
                    "arguments": {"description": "Done"},
                }
            ],
        }
    )
    events = _parse_chunks([payload])
    assert {"type": "status", "value": "working"} in events
    assert {"type": "reasoning", "value": "because"} in events
    assert {"type": "action", "value": json.loads(payload)["actions"][0]} in events
    assert events[-1]["type"] == "final"
    streamed = "".join(e["value"] for e in events if e["type"] == "stream_text")
    assert streamed == "Done"


def test_parse_answer_handles_arbitrarily_split_chunks():
    payload = json.dumps(
        {
            "status": "ok",
            "actions": [
                {"id": "a1", "tool": "user_response", "arguments": {"description": "hello"}}
            ],
        }
    )
    chunks = [payload[i : i + 3] for i in range(0, len(payload), 3)]
    events = _parse_chunks(chunks)
    actions = [e["value"] for e in events if e["type"] == "action"]
    assert actions == [json.loads(payload)["actions"][0]]


def test_parse_answer_streams_reasoning_chunks_and_complete_value():
    reasoning = 'User wants "qwen agent cli".\nPlan: three searches.'
    payload = json.dumps(
        {
            "status": "running",
            "reasoning": reasoning,
            "actions": [
                {
                    "id": "a1",
                    "tool": "user_response",
                    "arguments": {"description": "Done"},
                }
            ],
        }
    )
    chunks = [payload[i : i + 4] for i in range(0, len(payload), 4)]
    events = _parse_chunks(chunks)
    types = [e["type"] for e in events]

    assert "reasoning_start" in types
    assert "reasoning_end" in types
    assert types.index("reasoning_start") < types.index("reasoning_end")

    streamed = "".join(e["value"] for e in events if e["type"] == "reasoning_chunk")
    assert streamed == reasoning  # escapes are decoded (quotes, newline)

    # The complete event is kept (used when no chunks streamed), and now also
    # carries the decoded text.
    assert {"type": "reasoning", "value": reasoning} in events
    # Reasoning must fully finish before the action is emitted.
    assert types.index("reasoning_end") < types.index("action")


def test_parse_answer_ignores_reasoning_key_inside_action_arguments():
    payload = json.dumps(
        {
            "status": "running",
            "actions": [
                {
                    "id": "a1",
                    "tool": "write_file",
                    "arguments": {
                        "reasoning": "this is an argument, not model reasoning",
                        "path": "a.txt",
                        "content": "x",
                    },
                }
            ],
        }
    )
    events = _parse_chunks([payload])
    reasoning_types = {"reasoning_start", "reasoning_chunk", "reasoning_end", "reasoning"}
    assert not any(e["type"] in reasoning_types for e in events)


def test_parse_answer_drops_duplicate_and_missing_ids():
    payload = json.dumps(
        {
            "status": "ok",
            "actions": [
                {"id": "same", "tool": "read_file", "arguments": {"path": "a"}},
                {"id": "same", "tool": "read_file", "arguments": {"path": "b"}},
                {"tool": "read_file", "arguments": {"path": "c"}},
            ],
        }
    )
    events = _parse_chunks([payload])
    actions = [e["value"] for e in events if e["type"] == "action"]
    assert len(actions) == 1
    assert actions[0]["arguments"]["path"] == "a"


def test_parse_answer_tracks_nested_arrays_in_tool_arguments():
    payload = json.dumps(
        {
            "status": "ok",
            "actions": [
                {
                    "id": "q1",
                    "tool": "ask_questions",
                    "arguments": {
                        "questions": [
                            {"question": "Pick", "options": ["a", "b"]},
                            {"question": "Other", "options": ["c"]},
                        ]
                    },
                }
            ],
        }
    )
    events = _parse_chunks([payload])
    actions = [e["value"] for e in events if e["type"] == "action"]
    assert len(actions) == 1
    assert len(actions[0]["arguments"]["questions"]) == 2


def test_parse_answer_repairs_malformed_action_json():
    payload = '{"status":"ok","actions":[{"id":"a1","tool":"user_response","arguments":{"description":"hi",}}]}'
    events = _parse_chunks([payload])
    actions = [e["value"] for e in events if e["type"] == "action"]
    assert actions and actions[0]["arguments"]["description"] == "hi"


def test_parse_answer_passes_through_function_and_closed():
    events = list(
        parser.parse_answer(
            iter(
                [
                    {"type": "answer_chunk", "value": "{"},
                    {"type": "function", "name": "x"},
                    {"type": "closed"},
                ]
            )
        )
    )
    assert events == [{"type": "function", "name": "x"}]


def test_parse_answer_does_not_stream_question_text():
    payload = json.dumps(
        {
            "status": "ok",
            "actions": [
                {
                    "id": "q1",
                    "tool": "ask_questions",
                    "arguments": {"questions": [{"question": "Secret question", "options": ["a"]}]},
                }
            ],
        }
    )
    events = _parse_chunks([payload])
    assert not [e for e in events if e["type"] == "stream_text"]


def test_stream_events_composes_both_layers():
    payload = json.dumps(
        {
            "status": "ok",
            "actions": [
                {"id": "a1", "tool": "user_response", "arguments": {"description": "hi"}}
            ],
        }
    )
    response = FakeStreamResponse([_created(), _chunk(payload), _finished()])
    events = list(parser.stream_events(response))
    types = [e["type"] for e in events]
    assert "action" in types
    assert types[-1] == "closed"
