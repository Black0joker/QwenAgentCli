"""User-owned plan mode, toggled only by TAB or the /plan command."""
from __future__ import annotations

import threading

# Plan mode is user-owned: toggled via the TAB key or the /plan command (set_plan_mode).
# The model has no tool for it and must never change it by itself.
PLAN_MODE_ENABLED = False
# Marker opening the plan-mode reminder prepended to prompts at send time.
# History replay detects this marker (not the full wording) so stored plan
# turns can be displayed without the instruction wall.
PLAN_MODE_MARKER = "[PLAN MODE ACTIVE]"
_plan_mode_lock = threading.Lock()


def set_plan_mode(enabled: bool) -> bool:
    """Enable/disable plan mode (thread-safe). Returns the new state."""
    global PLAN_MODE_ENABLED
    with _plan_mode_lock:
        PLAN_MODE_ENABLED = bool(enabled)
        return PLAN_MODE_ENABLED


def is_plan_mode() -> bool:
    """Return the current plan-mode state (thread-safe)."""
    with _plan_mode_lock:
        return PLAN_MODE_ENABLED
