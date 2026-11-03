"""Built-in tool catalogue and shared constants (image types, size helper)."""
from __future__ import annotations

import json

from app.agent.logger import Logger
from app.agent.mcp_client import get_mcp_manager

def json_size_kb(results):
    return len(json.dumps(results).encode('utf-8')) / 1024


# Image extensions recognized for vision attachments (single source of truth;
# reused by the input-box drop/paste detector). Keys must stay lowercase.
IMAGE_CONTENT_TYPES = {
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.gif': 'image/gif',
    '.bmp': 'image/bmp',
    '.webp': 'image/webp',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.tiff': 'image/tiff',
    '.tif': 'image/tiff',
}

IMAGE_EXTENSIONS = frozenset(IMAGE_CONTENT_TYPES)


EXPECTED_TOOLS=[
  {
    "tool": "current_path",
    "arguments": {}
  },
  {
    "tool": "list_directory",
    "arguments": {
      "path": "string"
    }
  },
  {
    "tool": "glob",
    "arguments": {
      "pattern": "string",
      "path": "string (optional)"
    }
  },
  {
    "tool": "grep_search",
    "arguments": {
      "pattern": "string",
      "path": "string (optional)",
      "include": "string (optional)"
    }
  },
  {
      "tool": "read_file",
      "arguments": {
          "path": "string",
          "start_line": "integer (optional)",
          "end_line": "integer (optional)"
      }
  },
  {
    "tool": "replace",
    "arguments": {
      "path": "string",
      "search": "string",
      "replace": "string"
    }
  },
  {
    "tool": "write_file",
    "arguments": {
      "path": "string",
      "content": "string"
    }
  },
  {
  "tool": "run_shell_command",
  "arguments": {
  "command": "string",
  "cwd": "string (optional)",
  "timeout": "integer (optional)",
  "background": "boolean (optional)"
  }
  },
  {
  "tool": "code_interpreter",
  "arguments": {
  "code": "string",
  "timeout": "integer (optional)"
  }
  },
  {
    "tool": "list_background_processes",
    "arguments": {}
  },
  {
    "tool": "read_background_output",
    "arguments": {
      "id": "string"
    }
  },
  {
    "tool": "kill_process",
    "arguments": {
      "id": "string"
    }
  },
  {
    "tool": "google_web_search",
    "arguments": {
      "query": "string"
    }
  },
  {
    "tool": "web_fetch",
    "arguments": {
      "url": "string"
    }
  },
  {
    "tool": "ask_questions",
    "arguments": {
      "questions": "array of {question: string, options: string[]} (1+ questions, 1+ options each)"
    }
  },
  {
    "tool": "todos",
    "arguments": {
      "todos": "array of {content: string, status: pending|in_progress|completed, verification?: string} (full list replacement per call; verification required on newly completed items)"
    }
  },
  {
    "tool": "user_response",
    "arguments": {
      "description": "string"
    }
  }
]


def get_expected_tools() -> list:
    """Return the built-in tool catalogue plus any live MCP tools.

    MCP entries are appended from the running manager so the no-action retry
    hint advertises them without duplicating a static list. When no MCP server
    is running this is exactly ``EXPECTED_TOOLS``.
    """
    tools = list(EXPECTED_TOOLS)
    try:
        manager = get_mcp_manager()
        if manager.started:
            for info in manager.list_tools().values():
                tools.append(
                    {
                        "tool": info.qualified_name,
                        "arguments": info.input_schema or {},
                    }
                )
    except Exception as exc:  # noqa: BLE001 - never break the retry hint
        Logger.warn(f"Could not append MCP tools to the expected-tool list: {exc}")
    return tools
