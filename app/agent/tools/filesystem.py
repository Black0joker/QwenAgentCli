"""Filesystem tools: read/write/list/glob/grep plus the workspace query."""
from __future__ import annotations

import glob as glob_module
import itertools
import json
import os
import re
from pathlib import Path

from app.agent import workspace
from app.agent.logger import Logger

# Pre-compiled regex for grep_search to avoid recompilation
_GREP_PATTERN_CACHE = {}
_MAX_GREP_CACHE_SIZE = 32

def _get_compiled_pattern(pattern_str):
    """Get a compiled regex pattern from cache, compiling if necessary."""
    if pattern_str in _GREP_PATTERN_CACHE:
        return _GREP_PATTERN_CACHE[pattern_str]
    compiled = re.compile(pattern_str)
    # Evict oldest entries if cache is full
    if len(_GREP_PATTERN_CACHE) >= _MAX_GREP_CACHE_SIZE:
        oldest_key = next(iter(_GREP_PATTERN_CACHE))
        del _GREP_PATTERN_CACHE[oldest_key]
    _GREP_PATTERN_CACHE[pattern_str] = compiled
    return compiled


def _handle_current_path(arguments: dict) -> dict:
    return {
        "status": "success",
        "tool": "current_path",
        "result": {"path": workspace.CURRENT_PATH},
    }


def _handle_list_directory(arguments: dict) -> dict:
    try:
        target_path = os.path.join(workspace.CURRENT_PATH, arguments['path'])
        entries = os.listdir(target_path)
        return {
            "status": "success",
            "tool": "list_directory",
            "path": arguments['path'],
            "result": {
                "entries": entries
            }
        }
    except PermissionError as e:
        Logger.error(f"Tool 'list_directory' failed: Permission denied for path={arguments['path']} ({e})")
        return {
            "status": "error",
            "tool": "list_directory",
            "path": arguments['path'],
            "result": {
                "error_msg": f"Permission denied: {e}"
            }
        }
    except FileNotFoundError as e:
        Logger.error(f"Tool 'list_directory' failed: Directory not found path={arguments['path']} ({e})")
        return {
            "status": "error",
            "tool": "list_directory",
            "path": arguments['path'],
            "result": {
                "error_msg": f"Directory not found: {e}"
            }
        }


def _handle_glob(arguments: dict, name: str = "glob") -> dict:
    try:
        matches = []
        search_path = os.path.join(workspace.CURRENT_PATH, arguments.get('path', '.'))
        pattern = arguments['pattern']
        full_pattern = os.path.join(search_path, pattern)
        for match in glob_module.glob(full_pattern, recursive=True):
            matches.append(os.path.relpath(match, workspace.CURRENT_PATH))
        return {
            "status": "success",
            "tool": name,
            "path": arguments.get('path', '.'),
            "result": {
                "pattern": pattern,
                "matches": matches
            }
        }
    except PermissionError as e:
        Logger.error(f"Tool '{name}' failed: Permission denied for path={arguments.get('path', '.')} ({e})")
        return {
            "status": "error",
            "tool": name,
            "path": arguments.get('path', '.'),
            "result": {
                "path": arguments.get('path', '.'),
                "error_msg": f"Permission denied: {e}"
            }
        }
    except FileNotFoundError as e:
        Logger.error(f"Tool '{name}' failed: Directory not found path={arguments.get('path', '.')} ({e})")
        return {
            "status": "error",
            "tool": name,
            "path": arguments.get('path', '.'),
            "result": {
                "path": arguments.get('path', '.'),
                "error_msg": f"Directory not found: {e}"
            }
        }


def _handle_grep_search(arguments: dict) -> dict:
    try:
        results = []
        search_path = os.path.join(workspace.CURRENT_PATH, arguments.get('path', '.'))
        # Use cached compiled pattern to avoid recompilation on repeated searches
        pattern = _get_compiled_pattern(arguments['pattern'])
        include = arguments.get('include', '*')
        # Pre-compute relpath base to avoid repeated string operations
        current_path_norm = workspace.CURRENT_PATH
        max_results = 500  # Cap results to prevent memory issues on large codebases

        # If search_path is a file, search it directly instead of globbing
        if os.path.isfile(search_path):
            try:
                with open(search_path, 'r', encoding='utf-8', errors='ignore') as f:
                    rel_file = os.path.relpath(search_path, current_path_norm)
                    for line_num, line in enumerate(f, 1):
                        if pattern.search(line):
                            results.append({
                                "file": rel_file,
                                "line": line_num,
                                "content": line.rstrip()
                            })
                            if len(results) >= max_results:
                                break
            except (PermissionError, UnicodeDecodeError):
                pass
        else:
            full_pattern = os.path.join(search_path, '**', include)
            for filepath in glob_module.glob(full_pattern, recursive=True):
                if os.path.isfile(filepath):
                    try:
                        with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                            rel_file = os.path.relpath(filepath, current_path_norm)
                            for line_num, line in enumerate(f, 1):
                                if pattern.search(line):
                                    results.append({
                                        "file": rel_file,
                                        "line": line_num,
                                        "content": line.rstrip()
                                    })
                                    if len(results) >= max_results:
                                        break
                    except (PermissionError, UnicodeDecodeError):
                        continue
                if len(results) >= max_results:
                    break
        return {
            "status": "success",
            "tool": "grep_search",
            "result": {
                "results": results
            }
        }
    except Exception as e:
        Logger.error(f"Tool 'grep_search' failed: {e}")
        return {
            "status": "error",
            "tool": "grep_search",
            "result": {
                "error_msg": str(e)
            }
        }


def _handle_write_file(arguments: dict) -> dict:
    try:
        file_path = Path(os.path.join(workspace.CURRENT_PATH, arguments['path']))
        file_path.parent.mkdir(parents=True, exist_ok=True)

        with open(file_path, "w", encoding="utf-8") as f:
            f.write(arguments["content"])

        return {
            "status": "success",
            "tool": "write_file",
            "path": arguments['path'],
            "result": {
                "path": arguments['path']
            }
        }
    except PermissionError as e:
        Logger.error(f"Tool 'write_file' failed: Permission denied for path={arguments['path']} ({e})")
        return {
            "status": "error",
            "tool": "write_file",
            "path": arguments['path'],
            "result": {
                "error_msg": f"Permission denied: {e}"
            }
        }
    except OSError as e:
        Logger.error(f"Tool 'write_file' failed: OS error for path={arguments['path']} ({e})")
        return {
            "status": "error",
            "tool": "write_file",
            "path": arguments['path'],
            "result": {
                "error_msg": f"OS error writing file: {e}"
            }
        }


def _handle_read_file(arguments: dict) -> dict:
    try:
        file_path = os.path.join(workspace.CURRENT_PATH, arguments['path'])
        # Validate line range arguments
        start_line = arguments.get('start_line')
        end_line = arguments.get('end_line')
        if start_line is not None:
            try:
                start_line = int(start_line)
            except (ValueError, TypeError):
                return {
                    "status": "error",
                    "tool": "read_file",
                    "error": {
                        "code": "INVALID_LINE_RANGE",
                        "message": f"start_line must be an integer, got: {start_line!r}"
                    }
                }
            if start_line < 1:
                return {
                    "status": "error",
                    "tool": "read_file",
                    "error": {
                        "code": "INVALID_LINE_RANGE",
                        "message": "start_line must be >= 1."
                    }
                }
        if end_line is not None:
            try:
                end_line = int(end_line)
            except (ValueError, TypeError):
                return {
                    "status": "error",
                    "tool": "read_file",
                    "error": {
                        "code": "INVALID_LINE_RANGE",
                        "message": f"end_line must be an integer, got: {end_line!r}"
                    }
                }
            if end_line < 1:
                return {
                    "status": "error",
                    "tool": "read_file",
                    "error": {
                        "code": "INVALID_LINE_RANGE",
                        "message": "end_line must be >= 1."
                    }
                }
        if start_line is not None and end_line is not None and end_line < start_line:
            return {
                "status": "error",
                "tool": "read_file",
                "error": {
                    "code": "INVALID_LINE_RANGE",
                    "message": "start_line must be less than or equal to end_line."
                }
            }
        # Count total lines with chunked reads (memory-safe) instead of
        # loading the entire file via readlines(). Text mode with universal
        # newlines keeps line semantics identical to readlines() and
        # surfaces UnicodeDecodeError the same way.
        _COUNT_CHUNK = 65536
        newline_count = 0
        last_char = ''
        with open(file_path, encoding="utf-8") as f:
            while True:
                chunk = f.read(_COUNT_CHUNK)
                if not chunk:
                    break
                newline_count += chunk.count('\n')
                last_char = chunk[-1]
        total_lines = newline_count + (1 if last_char and last_char != '\n' else 0)
        # Determine effective range
        if start_line is None:
            start_line = 1
        range_end = min(end_line, total_lines) if end_line is not None else total_lines
        # Clamp start_line to file bounds
        if start_line > total_lines:
            # Requested range is beyond EOF - return empty content
            return {
                "status": "success",
                "tool": "read_file",
                "result": {
                    "path": arguments['path'],
                    "content": "",
                    "start_line": start_line,
                    "end_line": start_line,
                    "total_lines": total_lines,
                    "truncated": False
                }
            }
        # Stream only the requested lines and stop accumulating once the
        # serialized result would exceed the 100 KB cap. This avoids holding
        # the whole file in memory in a single pass (the old 20 KB
        # halving loop was removed).
        MAX_RESULT_SIZE_KB = 100
        max_bytes = MAX_RESULT_SIZE_KB * 1024
        # Fixed envelope overhead (result object with empty content)
        base_bytes = len(json.dumps({
            "status": "success",
            "tool": "read_file",
            "result": {
                "path": arguments['path'],
                "content": "",
                "start_line": start_line,
                "end_line": range_end,
                "total_lines": total_lines,
                "truncated": False
            }
        }).encode('utf-8'))
        selected_lines = []
        used_bytes = base_bytes
        with open(file_path, encoding="utf-8") as f:
            for line in itertools.islice(f, start_line - 1, range_end):
                line_bytes = len(json.dumps(line).encode('utf-8'))
                if selected_lines and used_bytes + line_bytes > max_bytes:
                    break
                selected_lines.append(line)
                used_bytes += line_bytes
        effective_end = start_line + len(selected_lines) - 1
        content_str = "".join(selected_lines)
        truncated = effective_end < total_lines

        return {
            "status": "success",
            "tool": "read_file",
            "result": {
                "path": arguments['path'],
                "content": content_str,
                "start_line": start_line,
                "end_line": effective_end,
                "total_lines": total_lines,
                "truncated": truncated
            }
        }
    except FileNotFoundError:
        Logger.error(f"Tool 'read_file' failed: File not found path={arguments['path']}")
        return {
            "status": "error",
            "tool": "read_file",
            "error": {
                "code": "FILE_NOT_FOUND",
                "message": f"File '{arguments['path']}' does not exist."
            }
        }
    except PermissionError:
        Logger.error(f"Tool 'read_file' failed: Permission denied for path={arguments['path']}")
        return {
            "status": "error",
            "tool": "read_file",
            "error": {
                "code": "PERMISSION_DENIED",
                "message": f"Permission denied while reading '{arguments['path']}'."
            }
        }
    except UnicodeDecodeError:
        Logger.error(f"Tool 'read_file' failed: Invalid UTF-8 for path={arguments['path']}")
        return {
            "status": "error",
            "tool": "read_file",
            "error": {
                "code": "INVALID_ENCODING",
                "message": f"File '{arguments['path']}' is not valid UTF-8 text."
            }
        }
