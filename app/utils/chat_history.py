"""Pure helpers for replaying and formatting stored chat history in the UI."""
from __future__ import annotations

import json

from app.agent.logger import Logger
from app.agent.parser import parse_answer

def _extract_ordered_chat_messages(payload) -> list:
    """Return the ordered message list from a get_chat_messages payload.

    get_chat_messages wraps the chat dict as ``{"data": [<chat_dict>]}`` and
    the chronological list lives at ``data[0].chat.messages``. Falls back to
    the ``chat.history.messages`` dict (insertion order) when the list is
    missing so older/damaged payloads still replay.
    """
    try:
        if not isinstance(payload, dict):
            return []
        data = payload.get("data")
        chat_dict = data[0] if isinstance(data, list) and data else None
        if not isinstance(chat_dict, dict):
            return []
        chat = chat_dict.get("chat")
        if not isinstance(chat, dict):
            return []
        messages = chat.get("messages")
        if isinstance(messages, list):
            return messages
        history = chat.get("history")
        if isinstance(history, dict):
            hist_messages = history.get("messages")
            if isinstance(hist_messages, dict):
                return list(hist_messages.values())
        return []
    except Exception:
        return []


def _parse_stored_assistant_reply(answer_content: str) -> tuple:
    """Parse one stored assistant ``answer`` string into (reasoning, actions).

    Reuses the live incremental parser so stored turns get the same
    missing/duplicate-id handling, malformed-JSON repair, and reasoning
    extraction as live turns. ``reasoning`` is the top-level string the model
    wrote before its actions, or ``""`` when the stored reply has none.
    """
    try:
        if not isinstance(answer_content, str) or not answer_content.strip():
            return "", []
        reasoning_chunks = []
        reasoning_full = ""
        actions = []
        for evt in parse_answer(iter([{"type": "answer_chunk", "value": answer_content}])):
            if not isinstance(evt, dict):
                continue
            evt_type = evt.get("type")
            if evt_type == "action":
                value = evt.get("value")
                if isinstance(value, dict):
                    actions.append(value)
            elif evt_type == "reasoning_chunk":
                value = evt.get("value")
                if isinstance(value, str):
                    reasoning_chunks.append(value)
            elif evt_type == "reasoning":
                value = evt.get("value")
                if isinstance(value, str):
                    reasoning_full = value
        reasoning = "".join(reasoning_chunks).strip() or reasoning_full.strip()
        return reasoning, actions
    except Exception as e:
        Logger.warn(f"Failed to parse stored assistant answer: {e}")
        return "", []


def _parse_stored_assistant_actions(answer_content: str) -> list:
    """Parse one stored assistant ``answer`` content string into actions."""
    return _parse_stored_assistant_reply(answer_content)[1]


# Suffix appended to the answers resubmit prompt (terminal Q&A pattern).
ANSWERS_CONTINUE_SUFFIX = "Continue the previous task using these answers."


def _strip_plan_artifacts(content) -> tuple:
    """Remove plan-mode send-time artifacts from a stored user message.

    Returns (clean_text, was_plan). The wrapper prepends ``PLAN_MODE_MARKER``
    + instructions to the sent prompt and the server stores the full string,
    so replay must cut through the first newline. Detection uses the marker
    (imported from module.py) rather than the full wording.
    """
    try:
        from app.agent.module import PLAN_MODE_MARKER as _MARKER
    except Exception:
        _MARKER = "[PLAN MODE ACTIVE]"
    if not isinstance(content, str):
        return "", False
    text = content
    was_plan = False
    if text.startswith(_MARKER):
        was_plan = True
        nl = text.find("\n")
        text = text[nl + 1:] if nl != -1 else ""
        text = text.lstrip()
    if "User answers:" in text and ANSWERS_CONTINUE_SUFFIX in text:
        text = text.replace(ANSWERS_CONTINUE_SUFFIX, "").strip()
    return text, was_plan


def _summarize_tool_results(text: str):
    """Return a one-line summary for a stored tool-result feedback turn.

    Live these turns are fed back silently and never displayed; replay shows
    ``Tool results: a, b, c`` instead of the raw JSON array. Returns None
    when the text is not a tool-results array.
    """
    try:
        if not isinstance(text, str):
            return None
        stripped = text.strip()
        if not stripped.startswith("["):
            return None
        data = json.loads(stripped)
        if not isinstance(data, list) or not data:
            return None
        if not any(isinstance(i, dict) and "tool" in i for i in data):
            return None
        names = [str(i.get("tool", "unknown")) for i in data if isinstance(i, dict)]
        if not names:
            return None
        return "Tool results: " + ", ".join(names)
    except Exception:
        return None


# Markers of the @-mention envelope built by mentions.build_augmented_prompt
# ("Read files :\n\n<json>\n\nthe user prompt :\n\n<prompt>"). Kept as
# literals here so replay keeps working even if the builder is refactored;
# update both sides together if the format ever changes.
_MENTION_FILES_HEADER = "Read files :"
_MENTION_PROMPT_MARKER = "the user prompt :"


def _parse_mention_envelope(text: str):
    """Split a stored @-mention prompt into (files_array, user_prompt).

    Returns None when the text is not such an envelope or the embedded
    JSON is unusable (caller falls back to the one-line tool summary).
    """
    try:
        if not isinstance(text, str):
            return None
        stripped = text.strip()
        if not stripped.startswith(_MENTION_FILES_HEADER):
            return None
        marker = "\n\n" + _MENTION_PROMPT_MARKER + "\n\n"
        idx = stripped.find(marker)
        if idx == -1:
            return None
        raw_json = stripped[len(_MENTION_FILES_HEADER):idx].strip()
        user_prompt = stripped[idx + len(marker):].strip()
        data = json.loads(raw_json)
        if not isinstance(data, list) or not data:
            return None
        if not any(isinstance(i, dict) and "tool" in i for i in data):
            return None
        return data, user_prompt
    except Exception:
        return None


def _format_static_questions(questions: list) -> list:
    """Format stored ask_questions args as read-only history lines.

    History replay never reopens the interactive widget and never starts a
    new run; this renders the questions + options as plain numbered lines.
    """
    lines = []
    try:
        for i, q in enumerate(questions or [], 1):
            if not isinstance(q, dict):
                continue
            lines.append(f"{i}. {str(q.get('question', '')).strip()}")
            opts = q.get("options", [])
            if isinstance(opts, list):
                for j, o in enumerate(opts):
                    letter = chr(ord("a") + j) if j < 26 else str(j + 1)
                    lines.append(f"   {letter}) {o}")
    except Exception as e:
        Logger.warn(f"Failed to format stored questions: {e}")
    return lines
def _mcp_tool_names() -> list:
    """Names of the currently exposed MCP tools (empty when none are running)."""
    try:
        from app.agent.mcp_client import get_mcp_manager
        manager = get_mcp_manager()
        return sorted(manager.list_tools()) if manager.started else []
    except Exception:  # noqa: BLE001
        return []
