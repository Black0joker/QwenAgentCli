"""`@file` mention expansion for prompt input.

When the user references workspace files with ``@`` (e.g.
``@main.py what do you see here``), each mention is read through the
agent's ``read_file`` tool (``app.agent.module.execute_tool``) and the
full tool results are collected into an array. The array is embedded as
JSON, followed by the user prompt::

    Read files :

    [{"status": "success", "tool": "read_file", "result": {...}}, ...]

    the user prompt :

    main.py what do you see here

``build_augmented_prompt`` is sync (local tool calls only) so it can run
on the Textual UI thread from ``MainApp.on_input_box_message_sent``.
"""

import json
import os
import re

# Optional `"quoted path"` form so `@ "dir/my file.py"` works for paths
# containing spaces. Checked before the bare-token pattern.
_QUOTED_MENTION_RE = re.compile(r'@\"([^\"\n]+)\"')
# Bare `@path`: must start the text or follow whitespace (so emails like
# `foo@bar.com` never match), ends at whitespace or another `@`.
_BARE_MENTION_RE = re.compile(r"(?<!\S)@([^\s@]+)")
# Trailing punctuation the user didn't mean as part of the path.
_TRAILING_PUNCT = ".,;:!?)]}>"

# Total cap across all attached files in one prompt (the `read_file` tool
# already caps each file at ~100 KB internally).
MAX_TOTAL_CHARS = 300 * 1024


def extract_mentioned_paths(text: str) -> list[str]:
    """Return `@`-mentioned paths in order of appearance (deduped).

    Supports both `@"quoted path"` and bare `@rel/path` forms. Returns
    the raw path strings without the leading `@`/quotes.
    """
    found: list[str] = []
    seen: set[str] = set()
    # Quoted mentions first (they may contain spaces, so the bare
    # pattern would only catch a fragment of them).
    spans: list[tuple[int, int, str]] = []
    for match in _QUOTED_MENTION_RE.finditer(text or ""):
        raw = match.group(1).strip()
        if raw:
            spans.append((match.start(), match.end(), raw))
    bare_marks = [(m.start(), m.end()) for m in _BARE_MENTION_RE.finditer(text or "")]
    for start, end in bare_marks:
        # Skip bare matches nested inside an already-claimed quoted span.
        if any(qstart <= start < qend for qstart, qend, _ in spans):
            continue
        raw = (text or "")[start + 1 : end].rstrip(_TRAILING_PUNCT).strip().strip("\"'")
        if raw:
            spans.append((start, end, raw))
    spans.sort(key=lambda s: s[0])
    for _, _, raw in spans:
        if raw not in seen:
            seen.add(raw)
            found.append(raw)
    return found


def _is_within(workspace_abs: str, target_abs: str) -> bool:
    try:
        return os.path.commonpath([workspace_abs, target_abs]) == workspace_abs
    except (ValueError, OSError):
        return False


def _tool_error_message(outcome: dict) -> str:
    """Extract a human-readable message from a tool outcome.

    `read_file` errors use ``{"error": {"code", "message"}}`` while other
    tools use ``{"result": {"error_msg": ...}}`` — handle both.
    """
    if not isinstance(outcome, dict):
        return "unknown error"
    err = outcome.get("error")
    if isinstance(err, dict) and err.get("message"):
        return str(err["message"])
    result = outcome.get("result")
    if isinstance(result, dict) and result.get("error_msg"):
        return str(result["error_msg"])
    return "unknown error"


def read_mentioned_files(mentions: list[str], workspace: str) -> tuple[list[dict], list[str]]:
    """Read each `@` mention through the agent tools.

    Files go through ``execute_tool("read_file", ...)`` and directories
    through ``execute_tool("list_directory", ...)``. Returns
    ``(files_array, warnings)`` where each array item is the full tool
    result envelope (``{"status", "tool", "result"}``) — the same shape
    the agent loop feeds back as tool output.
    """
    # Lazy import: keeps this UI helper light and avoids any import cycle
    # (module.py only depends on configData/logger/edit_file).
    from app.agent.module import CURRENT_PATH, execute_tool

    workspace_abs = os.path.abspath(workspace or os.getcwd())
    tool_root = os.path.abspath(CURRENT_PATH)
    files_array: list[dict] = []
    warnings: list[str] = []
    used_chars = 0
    for raw in mentions:
        norm = os.path.normpath(raw)
        target_abs = os.path.abspath(os.path.join(workspace_abs, norm))
        if not _is_within(workspace_abs, target_abs):
            warnings.append(f"@{raw}: outside workspace — skipped")
            continue
        # Rebase onto the tool jail root if it ever diverges from the UI
        # workspace so the tool's own guard never misfires.
        if tool_root != workspace_abs:
            tool_rel = os.path.relpath(target_abs, tool_root)
        else:
            tool_rel = os.path.relpath(target_abs, workspace_abs)
        display_rel = os.path.relpath(target_abs, workspace_abs)
        try:
            if os.path.isdir(target_abs):
                outcome = execute_tool("list_directory", {"path": tool_rel})
                result = outcome.get("result") if isinstance(outcome, dict) else None
                if (
                    isinstance(outcome, dict)
                    and outcome.get("status") == "success"
                    and isinstance(result, dict)
                    and isinstance(result.get("entries"), list)
                ):
                    lines = []
                    for name in sorted(result["entries"], key=str.lower):
                        if str(name).startswith(".") or name == "__pycache__":
                            continue
                        full = os.path.join(target_abs, str(name))
                        rel = os.path.relpath(full, workspace_abs)
                        lines.append(f"[dir] {rel}" if os.path.isdir(full) else rel)
                    listing = "\n".join(lines) if lines else "<empty directory>"
                    files_array.append({
                        "status": "success",
                        "tool": "list_directory",
                        "result": {"path": display_rel + "/", "entries": lines or [listing]},
                    })
                else:
                    warnings.append(f"@{raw}: could not list ({_tool_error_message(outcome)})")
                continue
            outcome = execute_tool("read_file", {"path": tool_rel})
            result = outcome.get("result") if isinstance(outcome, dict) else None
            if (
                not isinstance(outcome, dict)
                or outcome.get("status") != "success"
                or not isinstance(result, dict)
                or "content" not in result
            ):
                warnings.append(f"@{raw}: could not read ({_tool_error_message(outcome)})")
                continue
            content = result.get("content", "")
            if used_chars + len(content) > MAX_TOTAL_CHARS:
                warnings.append(f"@{raw}: skipped (total size limit reached)")
                continue
            used_chars += len(content)
            files_array.append(outcome)
        except Exception as e:
            warnings.append(f"@{raw}: could not read ({e})")
    return files_array, warnings


def _attached_paths(files_array: list[dict]) -> list[str]:
    """Extract display paths from the tool-result envelopes."""
    attached: list[str] = []
    for item in files_array:
        result = item.get("result") if isinstance(item, dict) else None
        if isinstance(result, dict) and result.get("path"):
            attached.append(str(result["path"]))
    return attached


def build_augmented_prompt(text: str, workspace: str) -> dict:
    """Expand `@` mentions in *text* into a model-ready prompt.

    Each mention is read via the `read_file` tool and the full tool
    results are put in an array, embedded as JSON ahead of the user
    prompt. Returns a dict with:
    - ``prompt``: augmented string (or the original text when no
      resolvable mention exists),
    - ``attached``: list of rel paths whose content/listing was embedded,
    - ``warnings``: human-readable notes for skipped mentions (shown in
      the conversation view),
    - ``cleaned``: user prompt with the `@` sigil stripped (path kept),
    - ``files``: the raw tool-results array.
    """
    mentions = extract_mentioned_paths(text)
    cleaned = text or ""
    for raw in mentions:
        # Strip the sigil in the user prompt but keep the path so the
        # sentence stays readable.
        cleaned = cleaned.replace(f'@"{raw}"', raw).replace(f"@{raw}", raw)
    if not mentions:
        return {"prompt": text, "attached": [], "warnings": [], "cleaned": cleaned, "files": []}
    files_array, warnings = read_mentioned_files(mentions, workspace)
    if not files_array:
        return {"prompt": text, "attached": [], "warnings": warnings, "cleaned": cleaned, "files": []}
    attached = _attached_paths(files_array)
    files_json = json.dumps(files_array, ensure_ascii=False)
    prompt = f"Read files :\n\n{files_json}\n\nthe user prompt :\n\n{cleaned.strip()}"
    return {"prompt": prompt, "attached": attached, "warnings": warnings, "cleaned": cleaned, "files": files_array}
