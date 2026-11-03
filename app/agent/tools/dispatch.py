"""Tool dispatch: workspace path jail plus routing to per-tool handlers."""
from __future__ import annotations

import os

from app.agent import workspace
from app.agent.logger import Logger
from app.agent.mcp_client import call_mcp_tool, is_mcp_tool
from app.agent.code_interpreter import _handle_code_interpreter
from app.agent.processes import (
    _handle_kill_process,
    _handle_list_background_processes,
    _handle_read_background_output,
    _handle_shell_command,
)
from app.agent.tools.edit import _handle_replace
from app.agent.tools.filesystem import (
    _handle_current_path,
    _handle_glob,
    _handle_grep_search,
    _handle_list_directory,
    _handle_read_file,
    _handle_write_file,
)
from app.agent.tools.web import _handle_google_web_search, _handle_web_fetch


def execute_tool(name: str, arguments: dict):
    """Execute a tool by name with the provided arguments."""
    # Security: Validate file paths to prevent path traversal
    if name in ('read_file', 'write_file', 'replace', 'list_directory', 'run_shell_command', 'glob', 'grep_search'):
        if 'path' in arguments or 'cwd' in arguments:
            # Use cached workspace path to avoid repeated os.path.abspath
            workspace_path = workspace._get_workspace_path()

            # Determine the target path to validate
            if name == 'run_shell_command':
                target_cwd = arguments.get('cwd', '.')
                target_path = os.path.abspath(os.path.join(workspace.CURRENT_PATH, target_cwd))
            else:
                target_path = os.path.abspath(os.path.join(workspace.CURRENT_PATH, arguments.get('path', '.')))
            
            # Fast prefix check before expensive commonpath call
            # Normalize both paths with trailing separator for accurate prefix matching
            norm_target = target_path.rstrip(os.sep) + os.sep
            norm_workspace = workspace_path.rstrip(os.sep) + os.sep
            
            if not norm_target.startswith(norm_workspace) and target_path != workspace_path:
                # Double-check with commonpath for edge cases (symlinks, case sensitivity)
                try:
                    common = os.path.commonpath([target_path, workspace_path])
                    if common != workspace_path:
                        error_msg = "Path traversal detected: path must be within workspace directory"
                        Logger.error(f"Tool '{name}' blocked: {error_msg} (path={arguments.get('path', arguments.get('cwd', ''))})")
                        if name == "read_file":
                            return {
                                "status": "error",
                                "tool": name,
                                "error": {
                                    "code": "PATH_TRAVERSAL",
                                    "message": error_msg
                                }
                            }
                        return {
                            "status": "error",
                            "tool": name,
                            "result": {
                                "path": arguments.get('path', arguments.get('cwd', '')),
                                "error_msg": error_msg
                            }
                        }
                except ValueError:
                    error_msg = "Path traversal detected: path must be within workspace directory"
                    Logger.error(f"Tool '{name}' blocked: {error_msg} (path={arguments.get('path', arguments.get('cwd', ''))})")
                    if name == "read_file":
                        return {
                            "status": "error",
                            "tool": name,
                            "error": {
                                "code": "PATH_TRAVERSAL",
                                "message": error_msg
                            }
                        }
                    return {
                        "status": "error",
                        "tool": name,
                        "result": {
                            "path": arguments.get('path', arguments.get('cwd', '')),
                            "error_msg": error_msg
                        }
                    }

    try:
        if name == "code_interpreter":
            return _handle_code_interpreter(arguments)
        elif name == "run_shell_command":
            return _handle_shell_command(arguments)

        elif name == "current_path":
            return _handle_current_path(arguments)

        elif name == "list_directory":
            return _handle_list_directory(arguments)

        elif name == "search_file" or name == "glob":
            return _handle_glob(arguments, name)

        elif name == "grep_search":
            return _handle_grep_search(arguments)

        elif name == "list_background_processes":
            return _handle_list_background_processes()

        elif name == "read_background_output":
            return _handle_read_background_output(arguments)

        elif name == "kill_process":
            return _handle_kill_process(arguments)

        elif name == "google_web_search":
            return _handle_google_web_search(arguments)

        elif name == "web_fetch":
            return _handle_web_fetch(arguments)

        elif name == "write_file":
            return _handle_write_file(arguments)

        elif name == "read_file":
            return _handle_read_file(arguments)

        elif name == "replace":
            return _handle_replace(arguments)

        elif is_mcp_tool(name):
            # MCP tools are namespaced mcp__<server>__<tool> and dispatched to
            # their server. They are deliberately excluded from the workspace
            # path jail above: the server owns its own sandboxing, which is
            # scoped by config/mcp.json (allow_outside_workspace).
            Logger.tool(name, arguments)
            result = call_mcp_tool(name, arguments)
            Logger.tool_result(name, result)
            return result
        else:
            Logger.error(f"Tool execution failed: Unknown tool '{name}' with args={arguments}")
            return {
                    "status": "error",
                    "tool": "unknown tool",
                    "result":{
                        "tool":name,
                        "args":arguments
                    }
                    }

    except Exception as e:
        Logger.error(f"Tool '{name}' failed with unexpected exception: {e} (args={arguments})")
        return {
            "status": "error",
            "tool": name,
            "result": {
                "error_msg": str(e)
            }
        }
