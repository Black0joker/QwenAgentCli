"""Backward-compatible facade over the split agent modules.

This module used to hold the entire agent core. The implementation now lives in
focused sibling modules:

* ``_base``            - filesystem base paths (source checkout vs frozen exe)
* ``workspace``        - workspace root, cached path resolution, path jail
* ``plan_mode``        - user-owned plan-mode flag
* ``processes``        - shell execution + background-process lifecycle
* ``code_interpreter`` - the code_interpreter tool
* ``qwen_client``      - the Qwen chat API client
* ``system_prompt``    - system prompt resolution + MCP catalog composition
* ``tool_catalog``     - built-in tool catalogue and shared constants
* ``tools/*``          - per-tool handlers and the dispatcher

Everything is re-exported here so existing imports (``app/``, tests) keep
working unchanged. New code should import from the focused module directly.
"""
from __future__ import annotations

from app.agent._base import _BASE, _CERT_PATH
from app.agent.workspace import (
    CURRENT_PATH,
    _CACHED_WORKSPACE_PATH,
    _get_workspace_path,
    _resolve_cwd,
    get_working_directory,
    set_working_directory,
)
from app.agent.plan_mode import (
    PLAN_MODE_ENABLED,
    PLAN_MODE_MARKER,
    is_plan_mode,
    set_plan_mode,
)
from app.agent.processes import (
    BACKGROUND_PROCESSES,
    _ACTIVE_FOREGROUND_PROCESS,
    _WHICH_CACHE,
    _execute_subprocess,
    _handle_kill_process,
    _handle_list_background_processes,
    _handle_read_background_output,
    _handle_shell_command,
    _parse_command,
    _run_background_process,
    _state_lock,
    _which_cached,
    kill_active_foreground_process,
    kill_all_background_processes,
)
from app.agent.code_interpreter import _handle_code_interpreter
from app.agent.tools.upload import (
    _FILE_UPLOAD_BASE_URL,
    _build_upload_canonical_request,
    _compute_signature_v4,
    _get_sts_token,
    _handle_file_upload,
    _trigger_file_parse,
    _upload_to_oss,
    _wait_for_file_parse_status,
    upload_file_content,
)
from app.agent.tools.web import (
    _DDGParser,
    _handle_google_web_search,
    _handle_web_fetch,
)
from app.agent.tools.filesystem import (
    _GREP_PATTERN_CACHE,
    _MAX_GREP_CACHE_SIZE,
    _get_compiled_pattern,
    _handle_current_path,
    _handle_glob,
    _handle_grep_search,
    _handle_list_directory,
    _handle_read_file,
    _handle_write_file,
)
from app.agent.tools.edit import _handle_replace
from app.agent.tools.dispatch import execute_tool
from app.agent.qwen_client import (
    QwenClient,
    _UNAUTHORIZED_CODES,
    _is_unauthorized_payload,
    _response_is_unauthorized,
    create_client,
)
from app.agent.system_prompt import (
    DEFAULT_SYSTEM_PROMPT_CHOICE,
    MCP_SYSTEM_PROMPT_HEADER,
    MCP_SYSTEM_PROMPT_INTRO,
    SYSTEM_PROMPT_FILES,
    compose_system_prompt,
    get_system_prompt_filename,
    get_system_prompt_path,
    load_system_prompt,
    load_system_prompt_by_choice,
    mcp_prompt_signature,
)
from app.agent.tool_catalog import (
    EXPECTED_TOOLS,
    IMAGE_CONTENT_TYPES,
    IMAGE_EXTENSIONS,
    get_expected_tools,
    json_size_kb,
)
