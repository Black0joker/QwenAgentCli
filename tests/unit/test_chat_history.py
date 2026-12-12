"""Unit tests for stored chat-history replay helpers."""

from __future__ import annotations

import json

from app.utils.chat_history import (
    _parse_stored_assistant_actions,
    _parse_stored_assistant_reply,
)


def _reply(reasoning, description="Done"):
    return json.dumps(
        {
            "status": "running",
            "reasoning": reasoning,
            "actions": [
                {
                    "id": "a1",
                    "tool": "user_response",
                    "arguments": {"description": description},
                }
            ],
        }
    )


def test_parse_stored_reply_extracts_reasoning_and_actions():
    # Stored answers are fenced JSON; escapes inside the reasoning are real.
    raw = "```json\n" + _reply('He said "hi".\nNext: search.') + "\n```"

    reasoning, actions = _parse_stored_assistant_reply(raw)

    assert reasoning == 'He said "hi".\nNext: search.'
    assert actions == [
        {
            "id": "a1",
            "tool": "user_response",
            "arguments": {"description": "Done"},
        }
    ]


def test_parse_stored_actions_wrapper_matches_reply_actions():
    raw = _reply("why")
    assert _parse_stored_assistant_actions(raw) == _parse_stored_assistant_reply(raw)[1]


def test_parse_stored_reply_without_reasoning_returns_empty_text():
    raw = json.dumps(
        {
            "status": "ok",
            "actions": [
                {"id": "a1", "tool": "read_file", "arguments": {"path": "a.txt"}}
            ],
        }
    )

    reasoning, actions = _parse_stored_assistant_reply(raw)

    assert reasoning == ""
    assert [a["tool"] for a in actions] == ["read_file"]


def test_parse_stored_reply_ignores_reasoning_argument_inside_actions():
    raw = json.dumps(
        {
            "status": "ok",
            "actions": [
                {
                    "id": "a1",
                    "tool": "write_file",
                    "arguments": {
                        "reasoning": "this is a tool argument, not model reasoning",
                        "path": "a.txt",
                        "content": "x",
                    },
                }
            ],
        }
    )

    reasoning, actions = _parse_stored_assistant_reply(raw)

    assert reasoning == ""
    assert len(actions) == 1


def test_parse_stored_reply_handles_empty_and_plain_text():
    assert _parse_stored_assistant_reply("") == ("", [])
    assert _parse_stored_assistant_reply("just some legacy history text") == ("", [])