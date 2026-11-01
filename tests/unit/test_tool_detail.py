"""Tests for the expandable MCP tool payload block."""

from __future__ import annotations

import json

import pytest

from app.widgets.conversation import (
    MAX_DETAIL_CHARS,
    MAX_DETAIL_LINES,
    format_detail,
)


# ---------------------------------------------------------------------------
# format_detail (display-only capping)
# ---------------------------------------------------------------------------

def test_format_detail_renders_dict_as_json():
    text = format_detail({"projectId": "123", "deviceType": "DESKTOP"})
    assert '"projectId": "123"' in text
    assert '"deviceType": "DESKTOP"' in text


def test_format_detail_passes_strings_through():
    assert format_detail("plain text") == "plain text"


def test_format_detail_handles_empty():
    assert format_detail({}) == "{}"
    assert format_detail("") == ""
    # None renders as JSON null; callers skip empty sections themselves.
    assert format_detail(None) == "null"


def test_format_detail_caps_long_lines():
    big = "\n".join(f"line {i}" for i in range(MAX_DETAIL_LINES + 100))
    text = format_detail(big)
    assert text.count("\n") <= MAX_DETAIL_LINES + 1  # +1 for the truncation note
    assert "truncated for display" in text


def test_format_detail_caps_long_text():
    text = format_detail("x" * (MAX_DETAIL_CHARS + 5000))
    assert len(text) < MAX_DETAIL_CHARS + 200
    assert "truncated for display" in text


def test_format_detail_does_not_truncate_small_payloads():
    text = format_detail({"a": 1})
    assert "truncated" not in text


def test_format_detail_survives_unserialisable():
    class Weird:
        def __repr__(self):
            return "<weird>"

    assert format_detail({"o": Weird()})  # uses default=str, must not raise


def test_format_detail_truncation_note_mentions_model():
    """The note must reassure that the model received the full value."""
    text = format_detail("y" * (MAX_DETAIL_CHARS + 10))
    assert "full value was sent to the model" in text


# ---------------------------------------------------------------------------
# App-side section building
# ---------------------------------------------------------------------------

@pytest.fixture
def app_stub():
    """Minimal object exposing MainApp's detail helpers."""
    from app.app import MainApp

    class Stub:
        TOOLS_WITH_DETAIL = MainApp.TOOLS_WITH_DETAIL
        _wants_detail = MainApp._wants_detail
        _tool_detail_sections = MainApp._tool_detail_sections
        _tool_arg_summary = MainApp._tool_arg_summary

    return Stub()


def test_wants_detail_only_for_mcp(app_stub):
    assert app_stub._wants_detail("mcp__stitch__list_projects") is True
    assert app_stub._wants_detail("read_file") is False
    assert app_stub._wants_detail("run_shell_command") is False


def test_sections_include_arguments(app_stub):
    sections = app_stub._tool_detail_sections("mcp__s__t", {"a": 1})
    assert sections is not None
    titles = [t for t, _ in sections]
    assert titles == ["arguments"]
    assert '"a": 1' in sections[0][1]


def test_sections_include_response_when_given(app_stub):
    sections = app_stub._tool_detail_sections("mcp__s__t", {"a": 1}, {"ok": True})
    assert [t for t, _ in sections] == ["arguments", "response"]
    assert '"ok": true' in sections[1][1]


def test_sections_none_for_builtin(app_stub):
    assert app_stub._tool_detail_sections("read_file", {"path": "a"}) is None


def test_sections_handle_empty_args(app_stub):
    """list_projects takes {} — the block must still render something."""
    sections = app_stub._tool_detail_sections("mcp__stitch__list_projects", {})
    assert sections is not None
    assert sections[0][0] == "arguments"
    assert sections[0][1] == "{}"


# ---------------------------------------------------------------------------
# MCP header summary
# ---------------------------------------------------------------------------

def test_arg_summary_shows_identifying_fields(app_stub):
    summary = app_stub._tool_arg_summary(
        "mcp__stitch__generate_screen_from_text",
        {"projectId": "11430684447514844846", "prompt": "a cafe", "deviceType": "DESKTOP"},
    )
    assert "projectId=11430684447514844846" in summary
    assert "prompt=a cafe" in summary


def test_arg_summary_truncates_long_values(app_stub):
    summary = app_stub._tool_arg_summary("mcp__s__t", {"prompt": "x" * 200})
    assert "..." in summary
    assert len(summary) < 100


def test_arg_summary_empty_for_no_args(app_stub):
    assert app_stub._tool_arg_summary("mcp__stitch__list_projects", {}) == ""


def test_arg_summary_falls_back_to_keys(app_stub):
    summary = app_stub._tool_arg_summary("mcp__s__t", {"alpha": 1, "beta": 2})
    assert "alpha" in summary and "beta" in summary
