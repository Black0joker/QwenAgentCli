"""Unit tests for the console/file Logger."""

from __future__ import annotations

import json

from app.agent.logger import Logger


def _read(path):
    return path.read_text(encoding="utf-8")


def test_info_success_warn_error_write_levels(tmp_path):
    Logger.info("hello")
    Logger.success("done")
    Logger.warn("careful")
    Logger.error("boom")
    text = _read(Logger.LOG_FILE)
    assert "[INFO] hello" in text
    assert "[SUCCESS] done" in text
    assert "[WARNING] careful" in text
    assert "[ERROR] boom" in text


def test_tool_log_is_json_lines():
    Logger.tool("read_file", {"path": "a.py"})
    Logger.tool_result("read_file", {"status": "success", "result": {"content": "x"}})
    lines = _read(Logger.TOOL_LOG_FILE).strip().splitlines()
    assert len(lines) == 2
    first = json.loads(lines[0])
    assert first["tool"] == "read_file"
    assert first["display_name"] == "ReadFile"
    assert first["summary"] == "a.py"
    assert first["arguments"] == {"path": "a.py"}
    second = json.loads(lines[1])
    assert second["type"] == "result"
    assert second["display_name"] == "ReadFile"
    assert second["status"] == "success"


def test_tool_display_names_and_summaries():
    Logger.tool("run_shell_command", {"command": "pytest", "cwd": ".", "background": True})
    Logger.tool("grep_search", {"pattern": "x", "path": "app", "include": "*.py"})
    Logger.tool("glob", {"pattern": "*.py"})
    Logger.tool("write_file", {"path": "a.txt", "content": "abc"})
    Logger.tool("ask_questions", {"questions": [{"question": "Q?"}]})
    Logger.tool("todos", {"todos": [{"status": "completed"}, {"status": "pending"}]})
    Logger.tool("user_response", {"description": "answer"})
    Logger.tool("unknown_tool", {"x": 1})
    lines = [json.loads(line) for line in _read(Logger.TOOL_LOG_FILE).strip().splitlines()]
    assert lines[0]["display_name"] == "RunShellCmd"
    assert "BG=true" in lines[0]["summary"]
    assert lines[1]["display_name"] == "GrepSearch"
    assert "pattern='x'" in lines[1]["summary"]
    assert lines[2]["display_name"] == "Glob"
    assert lines[3]["display_name"] == "WriteFile"
    assert lines[4]["display_name"] == "AskQuestions"
    assert lines[5]["summary"] == "1/2 done"
    assert lines[6]["display_name"] == "UserResponse"
    assert lines[7]["display_name"] == "unknown_tool"


def test_logger_does_not_raise_when_file_cannot_be_written(monkeypatch, capsys):
    monkeypatch.setattr(Logger, "LOG_FILE", Logger.LOG_FILE.parent / "nul" / "x" / "y.log")
    # On Windows a path containing a reserved device name raises OSError.
    Logger.info("still alive")
    out = capsys.readouterr().out
    assert "still alive" in out
