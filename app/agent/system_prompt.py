"""System prompt resolution and MCP catalog composition (single source of truth)."""
from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Optional

from app.agent._base import _BASE
from app.agent.logger import Logger

# ---------------------------------------------------------------------------
# System prompt resolution (single source of truth)
# ---------------------------------------------------------------------------
# Canonical mapping of user choices (from /update_system_prompt) to files.
# UI (app/app.py), rotation (agent_wrapper.py) and account creation
# (qwen_account_creator.py) must all resolve through these helpers so the
# remembered choice survives token rotation and new accounts.
SYSTEM_PROMPT_FILES = {
    "1": "system_software_engineer.md",
    "2": "system_cyber_security.md",
    "software_engineer": "system_software_engineer.md",
    "cyber_security": "system_cyber_security.md",
}

DEFAULT_SYSTEM_PROMPT_CHOICE = "1"


def get_system_prompt_filename(choice=None) -> str:
    """Return the prompt filename for a user choice, falling back to default."""
    if choice is None:
        return SYSTEM_PROMPT_FILES[DEFAULT_SYSTEM_PROMPT_CHOICE]
    key = str(choice).lower().strip()
    return SYSTEM_PROMPT_FILES.get(key, SYSTEM_PROMPT_FILES[DEFAULT_SYSTEM_PROMPT_CHOICE])


def get_system_prompt_path(choice=None) -> Path:
    """Return the absolute prompt path under _BASE for a user choice."""
    return Path(_BASE) / get_system_prompt_filename(choice)


def load_system_prompt_by_choice(choice=None) -> str:
    """Load the system prompt for a user choice. Raises FileNotFoundError if missing."""
    path = get_system_prompt_path(choice)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# Header for the MCP section appended to the system prompt. Kept next to the
# composer so the wording and the section can never drift apart.
MCP_SYSTEM_PROMPT_HEADER = "## MCP TOOLS (LIVE)"

MCP_SYSTEM_PROMPT_INTRO = (
    "These tools come from MCP servers connected to this client. Call them "
    "exactly like built-in tools using the full mcp__<server>__<tool> name. "
    "Arguments show their type plus a short hint or the allowed values in "
    "parentheses; optional arguments are marked with '?'. Read the hint before "
    "building a value: servers often require a specific ID format, and a wrong "
    "format fails with an unhelpful error such as 'Requested entity was not "
    "found'. When a hint is truncated or ambiguous, call a read-only lookup tool "
    "(for example get_*/list_* ) to obtain the exact identifier instead of "
    "guessing or reusing a value another tool returned under a different name. "
    "Tools marked [read-only] never modify state. Only the names listed here "
    "exist: never invent one. If a call returns error_code MCP_SERVER_DOWN or "
    "MCP_NOT_STARTED the server is unreachable, so fall back to a built-in tool "
    "instead of retrying. A result with a 'note' saying the result is empty "
    "means the server found nothing - do not repeat the identical call. This "
    "list is refreshed by /mcp reload; after a reload the names below may be "
    "out of date until the next prompt."
)


def compose_system_prompt(choice=None, catalog: Optional[str] = None) -> str:
    """Return the base persona prompt plus a live MCP tool section.

    ``catalog`` defaults to the running manager's catalogue, so every caller
    (startup, /update_system_prompt, token rotation, /register_account, /mcp)
    produces byte-identical output for the same server set. When no MCP server
    is running the result is exactly the base prompt file.
    """
    base = load_system_prompt_by_choice(choice)

    if catalog is None:
        try:
            from app.agent.mcp_client import get_mcp_manager
            manager = get_mcp_manager()
            catalog = manager.catalog() if manager.started else ""
        except Exception as exc:  # noqa: BLE001 - a prompt must always load
            Logger.warn(f"Could not read MCP catalog for the system prompt: {exc}")
            catalog = ""

    catalog = (catalog or "").strip()
    if not catalog:
        return base

    return f"{base.rstrip()}\n\n{MCP_SYSTEM_PROMPT_HEADER}\n\n{MCP_SYSTEM_PROMPT_INTRO}\n\n{catalog}\n"


def mcp_prompt_signature(catalog: Optional[str] = None) -> str:
    """Stable fingerprint of the MCP tool set, used to skip redundant uploads.

    Returns an empty string when no catalog is available, so "no MCP tools"
    has a single well-defined signature.
    """
    if catalog is None:
        try:
            from app.agent.mcp_client import get_mcp_manager
            manager = get_mcp_manager()
            catalog = manager.catalog() if manager.started else ""
        except Exception:  # noqa: BLE001
            catalog = ""
    catalog = (catalog or "").strip()
    if not catalog:
        return ""
    return hashlib.sha256(catalog.encode("utf-8")).hexdigest()[:16]


def load_system_prompt(path: str = "system_qwen.md") -> str:
    """Loads the system prompt from the specified file.

    Kept for backward compatibility. The legacy default ``system_qwen.md``
    no longer exists on disk; when requested (or when the path does not
    exist), fall back to the default choice file so auto-paths keep working.
    """
    candidate = Path(path)
    if not candidate.is_absolute():
        # Resolve legacy relative paths against _BASE for determinism.
        candidate = Path(_BASE) / path
    if candidate.exists():
        with open(candidate, "r", encoding="utf-8") as f:
            return f.read()
    # Legacy/fallback: use the default choice file.
    return load_system_prompt_by_choice()
