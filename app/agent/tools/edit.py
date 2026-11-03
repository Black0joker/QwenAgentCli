"""The ``replace`` tool: delegates to the layered edit engine."""
from __future__ import annotations

import os

from app.agent import workspace
from app.agent.edit_file import edit_file as _edit_file
from app.agent.logger import Logger

def _handle_replace(arguments: dict) -> dict:
    edit_result = _edit_file(
        file_path=os.path.join(workspace.CURRENT_PATH, arguments['path']),
        search=arguments['search'],
        replace=arguments['replace'],
        operation="replace"
    )
    if edit_result.success:
        result_data = {
            "replacements_made": 1,
            "match_type": edit_result.match_type,
            "confidence": edit_result.confidence
        }
        if edit_result.diff_preview:
            result_data["diff_preview"] = edit_result.diff_preview
        if edit_result.lines_added > 0:
            result_data["lines_added"] = edit_result.lines_added
        if edit_result.lines_removed > 0:
            result_data["lines_removed"] = edit_result.lines_removed
        if edit_result.start_line is not None:
            result_data["start_line"] = edit_result.start_line
        if edit_result.end_line is not None:
            result_data["end_line"] = edit_result.end_line
        return {
            "status": "success",
            "tool": "replace",
            "path": arguments['path'],
            "result": result_data
        }
    else:
        Logger.error(f"Tool 'replace' failed: {edit_result.error} - {edit_result.message} (path={arguments['path']}, match_count={edit_result.match_count})")
        error_result = {
            "error_msg": edit_result.message or "Target code not found.",
            "error_type": edit_result.error
        }
        if edit_result.hint:
            error_result["hint"] = edit_result.hint
        if edit_result.suggested_action:
            error_result["suggested_action"] = edit_result.suggested_action
        if edit_result.match_count > 0:
            error_result["match_count"] = edit_result.match_count
        if edit_result.candidates:
            error_result["candidates"] = edit_result.candidates
        return {
            "status": "error",
            "tool": "replace",
            "path": arguments['path'],
            "result": error_result
        }
