"""Unit tests for file/shell tools dispatched by execute_tool."""

from __future__ import annotations

import os
import sys
import time

import pytest

from app.agent import module
from app.agent import processes, tool_catalog
from app.agent import workspace as workspace_mod
from app.agent.tools import dispatch as dispatch_mod


def test_current_path_returns_workspace(workspace):
    result = module.execute_tool("current_path", {})
    assert result["status"] == "success"
    assert result["result"]["path"] == str(workspace)


def test_write_then_read_file(workspace):
    write = module.execute_tool("write_file", {"path": "pkg/a.txt", "content": "hello\nworld\n"})
    assert write["status"] == "success"
    assert (workspace / "pkg" / "a.txt").read_text(encoding="utf-8") == "hello\nworld\n"

    read = module.execute_tool("read_file", {"path": "pkg/a.txt"})
    assert read["status"] == "success"
    assert read["result"]["content"] == "hello\nworld\n"
    assert read["result"]["total_lines"] == 2
    assert read["result"]["start_line"] == 1
    assert read["result"]["end_line"] == 2
    assert read["result"]["truncated"] is False


def test_read_file_line_range(workspace):
    (workspace / "a.txt").write_text("1\n2\n3\n4\n", encoding="utf-8")
    result = module.execute_tool("read_file", {"path": "a.txt", "start_line": 2, "end_line": 3})
    assert result["result"]["content"] == "2\n3\n"
    assert result["result"]["start_line"] == 2
    assert result["result"]["end_line"] == 3
    assert result["result"]["truncated"] is True


def test_read_file_range_beyond_eof(workspace):
    (workspace / "a.txt").write_text("1\n", encoding="utf-8")
    result = module.execute_tool("read_file", {"path": "a.txt", "start_line": 5})
    assert result["status"] == "success"
    assert result["result"]["content"] == ""
    assert result["result"]["start_line"] == 5


@pytest.mark.parametrize(
    "args",
    [
        {"path": "a.txt", "start_line": "x"},
        {"path": "a.txt", "start_line": 0},
        {"path": "a.txt", "end_line": "x"},
        {"path": "a.txt", "end_line": 0},
        {"path": "a.txt", "start_line": 3, "end_line": 2},
    ],
)
def test_read_file_invalid_ranges(workspace, args):
    (workspace / "a.txt").write_text("1\n2\n3\n", encoding="utf-8")
    result = module.execute_tool("read_file", args)
    assert result["status"] == "error"
    assert result["error"]["code"] == "INVALID_LINE_RANGE"


def test_read_file_missing(workspace):
    result = module.execute_tool("read_file", {"path": "missing.txt"})
    assert result["status"] == "error"
    assert result["error"]["code"] == "FILE_NOT_FOUND"


def test_list_directory(workspace):
    (workspace / "sub").mkdir()
    (workspace / "a.txt").write_text("x", encoding="utf-8")
    result = module.execute_tool("list_directory", {"path": "."})
    assert result["status"] == "success"
    assert sorted(result["result"]["entries"]) == ["a.txt", "sub"]


def test_list_directory_missing(workspace):
    result = module.execute_tool("list_directory", {"path": "nope"})
    assert result["status"] == "error"
    assert "not found" in result["result"]["error_msg"].lower()


def test_glob_and_search_file(workspace):
    (workspace / "pkg").mkdir()
    (workspace / "pkg" / "a.py").write_text("x", encoding="utf-8")
    (workspace / "pkg" / "b.txt").write_text("x", encoding="utf-8")

    result = module.execute_tool("glob", {"path": "pkg", "pattern": "*.py"})
    assert result["status"] == "success"
    assert result["result"]["matches"] == [os.path.join("pkg", "a.py")]

    alias = module.execute_tool("search_file", {"path": "pkg", "pattern": "*.txt"})
    assert alias["status"] == "success"
    assert alias["result"]["matches"] == [os.path.join("pkg", "b.txt")]


def test_grep_search_directory_and_file(workspace):
    (workspace / "pkg").mkdir()
    (workspace / "pkg" / "a.py").write_text("alpha\nbeta\n", encoding="utf-8")
    (workspace / "pkg" / "b.txt").write_text("alpha\n", encoding="utf-8")

    result = module.execute_tool("grep_search", {"pattern": "alpha", "path": "pkg", "include": "*.py"})
    assert result["status"] == "success"
    assert result["result"]["results"] == [
        {"file": os.path.join("pkg", "a.py"), "line": 1, "content": "alpha"}
    ]

    file_result = module.execute_tool("grep_search", {"pattern": "beta", "path": "pkg/a.py"})
    assert file_result["result"]["results"][0]["content"] == "beta"


def test_grep_search_invalid_regex(workspace):
    result = module.execute_tool("grep_search", {"pattern": "[", "path": "."})
    assert result["status"] == "error"


def test_replace_tool_success_and_failure(workspace):
    (workspace / "a.py").write_text("value = 1\n", encoding="utf-8")
    result = module.execute_tool("replace", {"path": "a.py", "search": "value = 1", "replace": "value = 2"})
    assert result["status"] == "success"
    assert result["result"]["replacements_made"] == 1
    assert (workspace / "a.py").read_text(encoding="utf-8") == "value = 2\n"

    missing = module.execute_tool("replace", {"path": "a.py", "search": "nope", "replace": "x"})
    assert missing["status"] == "error"
    assert missing["result"]["error_type"] == "no_match"


def test_path_traversal_is_blocked_for_read_and_write(workspace):
    read = module.execute_tool("read_file", {"path": "../outside.txt"})
    assert read["status"] == "error"
    assert read["error"]["code"] == "PATH_TRAVERSAL"

    write = module.execute_tool("write_file", {"path": "../outside.txt", "content": "x"})
    assert write["status"] == "error"
    assert "Path traversal" in write["result"]["error_msg"]

    shell = module.execute_tool("run_shell_command", {"command": "echo hi", "cwd": ".."})
    assert shell["status"] == "error"
    assert "Path traversal" in shell["result"]["error_msg"]


def test_unknown_tool(workspace):
    result = module.execute_tool("does_not_exist", {"a": 1})
    assert result["status"] == "error"
    assert result["result"]["tool"] == "does_not_exist"


# ---------------------------------------------------------------------------
# MCP dispatch
# ---------------------------------------------------------------------------

def test_mcp_tool_dispatches_to_manager(monkeypatch):
    calls = []

    def fake_call(name, arguments):
        calls.append((name, arguments))
        return {"status": "success", "tool": name, "result": {"content": "ok"}}

    monkeypatch.setattr(dispatch_mod, "call_mcp_tool", fake_call)
    result = module.execute_tool("mcp__filesystem__read_file", {"path": "a.txt"})
    assert result["status"] == "success"
    assert calls == [("mcp__filesystem__read_file", {"path": "a.txt"})]


def test_mcp_tool_bypasses_workspace_path_jail(monkeypatch):
    """An MCP path argument must reach the server, not trip the traversal guard."""
    captured = {}

    def fake_call(name, arguments):
        captured.update(arguments)
        return {"status": "success", "tool": name, "result": {}}

    monkeypatch.setattr(dispatch_mod, "call_mcp_tool", fake_call)
    result = module.execute_tool("mcp__fs__read_file", {"path": "../../etc/passwd"})
    assert result["status"] == "success"
    assert captured["path"] == "../../etc/passwd"


def test_mcp_tool_unstarted_returns_error(workspace):
    """With no manager running the dispatch returns a structured error."""
    result = module.execute_tool("mcp__ghost__tool", {})
    assert result["status"] == "error"
    assert result["result"]["error_code"] in ("MCP_NOT_STARTED", "MCP_SERVER_DOWN")


def test_expected_tools_includes_live_mcp_tools(monkeypatch):
    class FakeManager:
        started = True

        def list_tools(self):
            from app.agent.mcp_client import MCPToolInfo
            return {
                "mcp__fs__read": MCPToolInfo(
                    server="fs",
                    tool="read",
                    qualified_name="mcp__fs__read",
                    input_schema={"properties": {"path": {"type": "string"}}},
                )
            }

    monkeypatch.setattr(tool_catalog, "get_mcp_manager", lambda: FakeManager())
    names = [tool["tool"] for tool in module.get_expected_tools()]
    assert "mcp__fs__read" in names
    assert "read_file" in names


def test_expected_tools_without_mcp_is_static(monkeypatch):
    class DeadManager:
        started = False

        def list_tools(self):  # pragma: no cover - must not be called
            raise AssertionError("should not be consulted")

    monkeypatch.setattr(tool_catalog, "get_mcp_manager", lambda: DeadManager())
    assert module.get_expected_tools() == module.EXPECTED_TOOLS



def test_run_shell_command_foreground(workspace):
    result = module.execute_tool(
        "run_shell_command",
        {"command": f'{sys.executable} -c "print(123)"', "timeout": 30},
    )
    assert result["status"] == "success"
    assert result["result"]["returncode"] == 0
    assert "123" in result["result"]["stdout"]


def test_run_shell_command_missing_command(workspace):
    result = module.execute_tool("run_shell_command", {})
    assert result["status"] == "error"
    assert "Missing 'command'" in result["result"]["error_msg"]


def test_run_shell_command_invalid_timeout(workspace):
    result = module.execute_tool("run_shell_command", {"command": "echo hi", "timeout": "abc"})
    assert result["status"] == "error"
    assert "Invalid timeout" in result["result"]["error_msg"]


def test_run_shell_command_missing_cwd(workspace):
    result = module.execute_tool("run_shell_command", {"command": "echo hi", "cwd": "nope"})
    assert result["status"] == "error"
    assert "does not exist" in result["result"]["error_msg"]


def test_code_interpreter(workspace):
    result = module.execute_tool("code_interpreter", {"code": "print(6 * 7)"})
    assert result["status"] == "success"
    assert result["result"]["stdout"].strip() == "42"
    assert result["result"]["returncode"] == 0


def test_code_interpreter_missing_code(workspace):
    result = module.execute_tool("code_interpreter", {})
    assert result["status"] == "error"
    assert "Missing 'code'" in result["result"]["error_msg"]


def test_background_process_lifecycle_helpers(monkeypatch):
    class FakeProcess:
        def __init__(self, returncode=None):
            self.returncode = returncode

        def poll(self):
            return self.returncode

        def kill(self):
            self.returncode = -9

        def wait(self, timeout=None):
            return self.returncode

    module.BACKGROUND_PROCESSES.clear()
    module.BACKGROUND_PROCESSES["p1"] = {
        "command": "sleep",
        "status": "running",
        "output": "partial\n",
        "thread": None,
        "process": FakeProcess(),
        "returncode": None,
    }

    listing = module.execute_tool("list_background_processes", {})
    assert listing["result"]["processes"][0]["id"] == "p1"
    assert listing["result"]["processes"][0]["status"] == "running"

    output = module.execute_tool("read_background_output", {"id": "p1"})
    assert output["result"]["output"] == "partial\n"
    assert output["result"]["status"] == "running"

    killed = module.execute_tool("kill_process", {"id": "p1"})
    assert killed["status"] == "success"
    assert module.BACKGROUND_PROCESSES["p1"]["status"] == "killed"

    module.BACKGROUND_PROCESSES["p2"] = {
        "command": "done",
        "status": "completed",
        "output": "done\n",
        "thread": None,
        "process": None,
        "returncode": 0,
    }
    read_done = module.execute_tool("read_background_output", {"id": "p2"})
    assert read_done["result"]["status"] == "completed"
    assert "p2" not in module.BACKGROUND_PROCESSES

    module.BACKGROUND_PROCESSES.clear()


def test_background_tool_validation_errors():
    assert module.execute_tool("read_background_output", {})["status"] == "error"
    assert module.execute_tool("kill_process", {})["status"] == "error"
    assert module.execute_tool("kill_process", {"id": "nope"})["status"] == "error"


def test_kill_all_and_foreground_helpers(monkeypatch):
    class FakeProcess:
        def __init__(self, running=True):
            self.running = running

        def poll(self):
            return None if self.running else 0

        def kill(self):
            self.running = False

        def wait(self, timeout=None):
            return 0

        @property
        def pid(self):
            return 1

    module.BACKGROUND_PROCESSES.clear()
    module.BACKGROUND_PROCESSES["a"] = {"status": "running", "process": FakeProcess(True)}
    module.BACKGROUND_PROCESSES["b"] = {"status": "running", "process": FakeProcess(False)}
    killed = module.kill_all_background_processes()
    assert killed == ["a"]
    assert all(info["status"] == "killed" for info in module.BACKGROUND_PROCESSES.values())
    module.BACKGROUND_PROCESSES.clear()

    monkeypatch.setattr(processes, "_ACTIVE_FOREGROUND_PROCESS", FakeProcess(True))
    assert module.kill_active_foreground_process() is True
    monkeypatch.setattr(processes, "_ACTIVE_FOREGROUND_PROCESS", FakeProcess(False))
    assert module.kill_active_foreground_process() is False


def test_set_and_get_working_directory(workspace):
    original = workspace_mod.CURRENT_PATH
    try:
        assert module.set_working_directory(str(workspace)) is True
        assert module.get_working_directory() == str(workspace)
        assert module.set_working_directory(str(workspace / "missing")) is False
        assert module.get_working_directory() == str(workspace)
    finally:
        module.set_working_directory(original)


def test_plan_mode_toggle():
    assert module.is_plan_mode() is False
    assert module.set_plan_mode(True) is True
    assert module.is_plan_mode() is True
    assert module.set_plan_mode(False) is False
    assert module.is_plan_mode() is False


def test_json_size_kb():
    assert module.json_size_kb([{"a": 1}]) > 0
    assert module.json_size_kb([]) == pytest.approx(len("[]") / 1024)
