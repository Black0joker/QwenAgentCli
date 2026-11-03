"""Workspace root tracking, cached path resolution and path-jail helpers."""
from __future__ import annotations

import os

# Global working directory that can be updated dynamically
CURRENT_PATH = os.getcwd()

# Cached workspace path to avoid repeated os.path.abspath calls
_CACHED_WORKSPACE_PATH = None

def _get_workspace_path():
    """Get cached absolute workspace path. Recomputes only when CURRENT_PATH changes."""
    global _CACHED_WORKSPACE_PATH
    if _CACHED_WORKSPACE_PATH is None or _CACHED_WORKSPACE_PATH[0] != CURRENT_PATH:
        _CACHED_WORKSPACE_PATH = (CURRENT_PATH, os.path.abspath(CURRENT_PATH))
    return _CACHED_WORKSPACE_PATH[1]

def _resolve_cwd(cwd: str) -> str:
    """Resolve a cwd argument to an absolute path relative to CURRENT_PATH."""
    if os.path.isabs(cwd):
        return cwd
    return os.path.abspath(os.path.join(CURRENT_PATH, cwd))

def set_working_directory(path):
    """Update the global working directory for tool operations."""
    global CURRENT_PATH, _CACHED_WORKSPACE_PATH
    abs_path = os.path.abspath(path)
    if os.path.isdir(abs_path):
        CURRENT_PATH = abs_path
        # Invalidate workspace path cache
        _CACHED_WORKSPACE_PATH = None
        return True
    return False

def get_working_directory():
    """Get the current working directory for tool operations."""
    return CURRENT_PATH
