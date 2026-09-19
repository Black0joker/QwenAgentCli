import os
import re
from textual.widgets import TextArea
from textual import events
from textual.message import Message
from textual.binding import Binding
from typing import Any, cast
from app.widgets.suggestions import SuggestionsList

try:
    from app.agent.module import IMAGE_EXTENSIONS
except Exception:
    IMAGE_EXTENSIONS = frozenset(
        {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp', '.svg', '.ico', '.tiff', '.tif'}
    )

# Quoted path token (how terminals insert drag-dropped / pasted file paths).
_QUOTED_PATH_RE = re.compile(r'"([^"\n]+)"')


def _list_directory(dir_path: str, workspace: str) -> list[dict]:
    """List direct children (files and subdirectories) of dir_path.

    Returns a list of dicts with 'name' (relative path from workspace) and 'is_dir' keys.
    Directories are listed first (sorted), then files (sorted).
    Skips hidden entries (starting with '.') and __pycache__.
    """
    try:
        subdirs = []
        files = []
        with os.scandir(dir_path) as it:
            for entry in it:
                if entry.name.startswith('.') or entry.name == '__pycache__':
                    continue
                rel = os.path.relpath(entry.path, workspace)
                if entry.is_dir(follow_symlinks=False):
                    subdirs.append({'name': rel, 'is_dir': True})
                else:
                    files.append({'name': rel, 'is_dir': False})
        subdirs.sort(key=lambda x: x['name'].lower())
        files.sort(key=lambda x: x['name'].lower())
        return subdirs + files
    except (OSError, PermissionError):
        return []


def _search_workspace_recursive(
    workspace: str, query: str, exclude: set[str] | None = None, limit: int = 50
) -> list[dict]:
    """Recursively find files/dirs under workspace whose basename contains query.

    Case-insensitive substring match so `@mod` finds `app/agent/module.py`.
    Skips hidden entries (starting with '.') and `__pycache__`, mirroring
    `_list_directory`. Returns at most `limit` dicts with 'name'/'is_dir',
    sorted by relative path (case-insensitive). Entries in `exclude` are skipped
    so direct prefix matches shown first are not duplicated.
    """
    excluded = exclude or set()
    needle = (query or "").lower()
    if not needle:
        return []
    hits: list[dict] = []
    try:
        for root, dirs, files in os.walk(workspace, topdown=True, followlinks=False):
            # Prune noise dirs in-place so os.walk does not descend into them.
            dirs[:] = [d for d in dirs if not d.startswith('.') and d != '__pycache__']
            # Check dirs first so matching folders stay navigable.
            for name in dirs:
                if needle in name.lower():
                    rel = os.path.relpath(os.path.join(root, name), workspace)
                    if rel not in excluded:
                        hits.append({'name': rel, 'is_dir': True})
                        if len(hits) >= limit:
                            break
            if len(hits) >= limit:
                break
            for name in files:
                if name.startswith('.'):
                    continue
                if needle in name.lower():
                    rel = os.path.relpath(os.path.join(root, name), workspace)
                    if rel not in excluded:
                        hits.append({'name': rel, 'is_dir': False})
                        if len(hits) >= limit:
                            break
            if len(hits) >= limit:
                break
    except (OSError, PermissionError):
        return sorted(hits, key=lambda x: x['name'].lower())[:limit]
    hits.sort(key=lambda x: x['name'].lower())
    return hits[:limit]


class InputBox(TextArea):

    BINDINGS = [
        Binding("enter", "send_or_select", "Send", show=False, priority=True),
        Binding("ctrl+j", "newline", "New Line", show=False),
        Binding("ctrl+a", "select_all", "Select All", show=False),
    ]

    class MessageSent(Message):
        def __init__(self, text: str):
            self.text = text
            super().__init__()

    class TextChanged(Message):
        def __init__(self, text: str):
            self.text = text
            super().__init__()

    class SuggestionSelected(Message):
        def __init__(self, text: str):
            self.text = text
            super().__init__()

    class TogglePlanRequested(Message):
        """Posted when TAB is pressed with no suggestions visible."""
        def __init__(self):
            super().__init__()

    class AttachRequested(Message):
        """Posted when a dropped/pasted quoted image path is detected."""
        def __init__(self, path: str):
            self.path = path
            super().__init__()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.show_line_numbers = False
        self.language = None
        self._extracting_drops = False

    def on_mount(self) -> None:
        self.placeholder = "Type your message or @path/to/file (Ctrl+J new line, TAB plan mode)"

    def on_text_area_changed(self, event: TextArea.Changed) -> None:
        """Called whenever the TextArea content changes."""
        self._extract_dropped_images()
        text = self.text
        if "@" in text:
            self._check_at_mention(text)
        else:
            try:
                suggestions = self.app.query_one("#suggestions", SuggestionsList)
                suggestions.hide()
            except Exception:
                pass
        self._emit_text_changed()

    def _workspace_root(self) -> str:
        """Workspace root for resolving relative dropped paths."""
        try:
            workspace = getattr(self.app.state, 'workspace', os.getcwd()) if hasattr(self.app, 'state') else os.getcwd()
        except Exception:
            workspace = os.getcwd()
        return os.path.abspath(workspace)

    def _extract_dropped_images(self) -> None:
        """Detect quoted image paths (drag-drop / paste) and convert to attaches.

        Terminals insert a dropped file as quoted path text. For each quoted
        token that resolves to an existing image file: strip it from the
        input (right-to-left so offsets stay valid) and post AttachRequested.
        Anything else is left untouched.
        """
        if self._extracting_drops:
            return
        text = self.text
        matches = list(_QUOTED_PATH_RE.finditer(text))
        if not matches:
            return
        workspace = self._workspace_root()
        hits = []  # (start, end, resolved_path)
        for match in matches:
            raw = match.group(1)
            if os.path.splitext(raw)[1].lower() not in IMAGE_EXTENSIONS:
                continue
            candidate = raw if os.path.isabs(raw) else os.path.join(workspace, raw)
            if os.path.isfile(candidate):
                hits.append((match.start(), match.end(), candidate))
        if not hits:
            return
        self._extracting_drops = True
        try:
            for start, end, _path in reversed(hits):
                try:
                    self.delete(self._offset_to_location(text, start), self._offset_to_location(text, end))
                except Exception:
                    return
                # Recompute against the mutated document for the next (earlier) hit.
                text = self.text
        finally:
            self._extracting_drops = False
        for _start, _end, path in hits:
            self.post_message(self.AttachRequested(path))

    @staticmethod
    def _offset_to_location(text: str, offset: int) -> tuple:
        """Convert an absolute string offset to a TextArea (row, col) location."""
        offset = max(0, min(offset, len(text)))
        row = text.count("\n", 0, offset)
        line_start = text.rfind("\n", 0, offset) + 1
        return (row, offset - line_start)

    def action_send_or_select(self) -> None:
        """Handle Enter key: select suggestion if visible, otherwise send message."""
        try:
            suggestions = self.app.query_one("#suggestions", SuggestionsList)
        except Exception:
            suggestions = None

        if suggestions and suggestions.is_visible:
            value = suggestions.get_selected_value()
            if value:
                self.apply_suggestion(value)
                current_text = self.text
                if current_text.endswith("/") and "@" in current_text:
                    self._check_at_mention(current_text)
                    return
                suggestions.close()
                if "@" in self.text:
                    self.cursor_location = self.document.end
                    self.refresh()
                    self.focus()
                    return
                # Command suggestion was applied: check if it requires args before sending
                text = self.text
                if text.strip():
                    parts = text.split()
                    cmd_name = parts[0] if parts else ""
                    requires_args = self.app.command_requires_arguments(cmd_name) if hasattr(self.app, "command_requires_arguments") else False
                    if requires_args and len(parts) == 1:
                        # Command needs arguments - add a space and let user type them
                        self.insert(" ")
                        self.cursor_location = self.document.end
                        self.refresh()
                        self.focus()
                    else:
                        self.clear()
                        self.post_message(self.MessageSent(text.strip()))
                return

        # Send the message
        text = self.text
        if text.startswith("/"):
            parts = text.split()
            cmd_name = parts[0] if parts else ""
            requires_args = self.app.command_requires_arguments(cmd_name) if hasattr(self.app, "command_requires_arguments") else False
            if requires_args and len(parts) == 1:
                # Command needs arguments - add a space and let user type them
                self.insert(" ")
                self.cursor_location = self.document.end
                self.refresh()
                self.focus()
            else:
                self.clear()
                self.post_message(self.MessageSent(text.strip()))
        else:
            if text.strip():
                self.clear()
                self.post_message(self.MessageSent(text.strip()))

    def action_newline(self) -> None:
        """Insert a newline for multi-line input (Ctrl+J)."""
        self.insert("\n")

    def on_key(self, event: events.Key) -> None:
        try:
            suggestions = self.app.query_one("#suggestions", SuggestionsList)
        except Exception:
            suggestions = None

        suggestions = cast(SuggestionsList, suggestions)
        if suggestions and suggestions.is_visible:
            if event.key == "up":
                suggestions.move_up()
                event.prevent_default()
                event.stop()
                return
            elif event.key == "down":
                suggestions.move_down()
                event.prevent_default()
                event.stop()
                return
            elif event.key == "tab":
                value = suggestions.get_selected_value()
                if value:
                    self.apply_suggestion(value)
                    current_text = self.text
                    if current_text.endswith("/") and "@" in current_text:
                        self._check_at_mention(current_text)
                    event.prevent_default()
                    event.stop()
                    return
        elif event.key == "tab":
            # No suggestions: TAB toggles plan mode. Claim the key so it
            # doesn't fall through to default focus-chaining.
            event.prevent_default()
            event.stop()
            self.post_message(self.TogglePlanRequested())
            return

        if event.key == "escape":
            if suggestions:
                suggestions.close()
            event.prevent_default()
            event.stop()
            return

    def _emit_text_changed(self):
        text = self.text
        self.post_message(self.TextChanged(text))

    def _check_at_mention(self, text: str) -> None:
        """Check if text contains an @ mention and show file suggestions.

        When just '@' is typed (no partial path), lists the direct children
        of the workspace (current path). When a partial path ending with '/'
        is provided, lists the direct children of that subdirectory. When a
        partial path without trailing '/' is provided, lists siblings of the
        partial's parent directory filtered by the partial's basename prefix,
        followed by workspace-wide recursive substring matches so nested files
        (e.g. `@module.py` -> `app/agent/module.py`) are also selectable.
        This enables directory-style browsing via successive selections.
        """
        suggestions = None
        try:
            suggestions = self.app.query_one("#suggestions", SuggestionsList)
        except Exception:
            pass
        if suggestions is None:
            return

        # Find the last @ symbol position
        at_pos = text.rfind("@")
        if at_pos == -1:
            suggestions.hide()
            return

        # Get the partial path after @
        partial = text[at_pos + 1:]

        # If there's a space after @, it means the mention is complete or invalid
        if " " in partial:
            suggestions.hide()
            return

        # Determine workspace root
        workspace = getattr(self.app.state, 'workspace', os.getcwd()) if hasattr(self.app, 'state') else os.getcwd()
        workspace = os.path.abspath(workspace)

        try:
            if partial == "":
                # Just @ typed: list direct children of the workspace (current path)
                entries = _list_directory(workspace, workspace)
            elif partial.endswith("/"):
                # e.g., @folder/ - list direct children of that subdirectory
                target = os.path.normpath(os.path.join(workspace, partial))
                if os.path.isdir(target):
                    entries = _list_directory(target, workspace)
                else:
                    entries = []
            else:
                # Partial path with a basename prefix to filter by. Direct
                # prefix matches come first, then recursive substring matches
                # from anywhere under the workspace (deduped).
                parent_rel = os.path.dirname(partial)
                prefix = os.path.basename(partial).lower()
                parent_abs = os.path.join(workspace, parent_rel) if parent_rel else workspace
                parent_abs = os.path.normpath(parent_abs)
                if os.path.isdir(parent_abs):
                    all_entries = _list_directory(parent_abs, workspace)
                    entries = [
                        e for e in all_entries
                        if os.path.basename(e['name']).lower().startswith(prefix)
                    ]
                else:
                    entries = []
                if prefix:
                    excluded = {e['name'] for e in entries}
                    entries = entries + _search_workspace_recursive(
                        workspace, prefix, exclude=excluded, limit=50
                    )

            if entries:
                suggestions.update_items(entries)
            else:
                suggestions.hide()
        except (OSError, PermissionError):
            suggestions.hide()

    def apply_suggestion(self, suggestion: str) -> None:
        current = self.text
        if "@" in current:
            # Replace the @partial with the selected path
            at_pos = current.rfind("@")
            if at_pos != -1:
                before_at = current[:at_pos]
                try:
                    workspace = self.app.state.workspace
                except Exception:
                    workspace = '.'
                full_path = os.path.join(workspace, suggestion)
                # Add trailing slash for directories to allow further navigation
                if os.path.isdir(full_path):
                    suffix = "/"
                else:
                    suffix = " "
                self.clear()
                self.insert(before_at + "@" + suggestion + suffix)
            else:
                self.clear()
                self.insert(suggestion)
        else:
            self.clear()
            self.insert(suggestion)
        self.cursor_location = self.document.end
        self.refresh()
