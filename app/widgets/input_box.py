import os
from textual.widgets import Input
from textual import events
from textual.message import Message
from typing import Any, cast

from app.widgets.suggestions import SuggestionsList

def _collect_files_recursive(root_dir: str, workspace: str) -> list[dict]:
    """Recursively collect all files and directories under root_dir.
    
    Returns a list of dicts with 'name' (relative path) and 'is_dir' keys.
    Skips hidden directories/files (starting with '.') and __pycache__.
    """
    entries = []
    try:
        for dirpath, dirnames, filenames in os.walk(root_dir):
            # Filter out hidden dirs and __pycache__ in-place to prevent os.walk from descending
            dirnames[:] = [
                d for d in dirnames
                if not d.startswith('.') and d != '__pycache__'
            ]
            for dirname in sorted(dirnames):
                full_path = os.path.join(dirpath, dirname)
                rel_path = os.path.relpath(full_path, workspace)
                entries.append({'name': rel_path, 'is_dir': True})
            for filename in sorted(filenames):
                if filename.startswith('.'):
                    continue
                full_path = os.path.join(dirpath, filename)
                rel_path = os.path.relpath(full_path, workspace)
                entries.append({'name': rel_path, 'is_dir': False})
    except (OSError, PermissionError):
        pass
    return entries

class InputBox(Input):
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

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.placeholder = "Type your message or @path/to/file"

    @property
    def text(self) -> str:
        return self.value

    @text.setter
    def text(self, val: str) -> None:
        self.value = val

    def watch_value(self, old_value: str, new_value: str) -> None:
        """Textual reactive watcher - called whenever self.value changes."""
        if "@" in new_value:
            self._check_at_mention(new_value)
        else:
            suggestions = self.app.suggestions if hasattr(self.app, "suggestions") else None
            if suggestions:
                suggestions.hide()
        self._emit_text_changed()

    def on_key(self, event: events.Key) -> None:
        suggestions = self.app.suggestions if hasattr(self.app, "suggestions") else None
        suggestions = cast(SuggestionsList, suggestions)

        if suggestions and suggestions.is_visible:
            if event.key == "up":
                suggestions.move_up()
                event.prevent_default()
                return
            elif event.key == "down":
                suggestions.move_down()
                event.prevent_default()
                return
            elif event.key in ("enter", "tab"):
                value = suggestions.get_selected_value()
                if value:
                    self.apply_suggestion(value)
                    # If it's a directory suggestion (ends with /), keep suggestions open for navigation
                    current_text = self.text
                    if current_text.endswith("/") and "@" in current_text:
                        # Trigger re-evaluation of suggestions for the new path
                        self._check_at_mention(current_text)
                        event.prevent_default()
                        return
                suggestions.close()
                event.prevent_default()
                text = self.text
                if text.startswith("/"):
                    parts = text.split()
                    cmd_name = parts[0] if parts else ""
                    requires_args = self.app.command_requires_arguments(cmd_name) if hasattr(self.app, "command_requires_arguments") else False
                    if requires_args:
                        self.cursor_position = len(self.text)
                        self.refresh()
                        self.focus()
                    else:
                        self.text = ""
                        self.post_message(self.MessageSent(text.strip()))
                elif "@" in text and not text.endswith(" "):
                    # File mention selected but not yet terminated - don't send message
                    self.cursor_position = len(self.text)
                    self.refresh()
                    self.focus()
                else:
                    self.text = ""
                    self.post_message(self.MessageSent(text.strip()))
                return
            elif event.key == "escape":
                suggestions.close()
                event.prevent_default()
                return

        if event.key == "enter":
            text = self.text
            if text.strip():
                self.text = ""
                self.post_message(self.MessageSent(text.strip()))
            event.prevent_default()
            return
        elif event.key == "shift+enter":
            event.prevent_default()
            return

        # watch_value handles @ detection reactively when value changes.
        # No additional action needed here for normal keystrokes.

    def _emit_text_changed(self):
        text = self.text
        self.post_message(self.TextChanged(text))

    def _check_at_mention(self, text: str) -> None:
        """Check if text contains an @ mention and show file suggestions.
        
        When just '@' is typed (no partial path), recursively lists all files
        in the workspace and sub-folders. When a partial path is provided,
        filters the recursive list to matching entries.
        """
        suggestions = self.app.suggestions if hasattr(self.app, "suggestions") else None
        if not suggestions:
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
        workspace = getattr(self.app.state, 'workspace', '.') if hasattr(self.app, 'state') else '.'
        
        try:
            if partial == "":
                # Just @ typed: recursively collect all files in workspace
                entries = _collect_files_recursive(workspace, workspace)
            else:
                # Partial path provided: filter recursive results by prefix match
                all_entries = _collect_files_recursive(workspace, workspace)
                partial_lower = partial.lower()
                entries = [
                    e for e in all_entries
                    if e['name'].lower().startswith(partial_lower)
                ]
            
            if entries:
                suggestions.update_items(entries)
            else:
                suggestions.hide()
        except (OSError, PermissionError):
            suggestions.hide()

    def apply_suggestion(self, suggestion: str) -> None:
        current = self.text
        if current.startswith("/"):
            space_idx = current.find(" ")
            if space_idx == -1:
                self.text = suggestion
            else:
                args = current[space_idx:]
                self.text = suggestion + args
        elif "@" in current:
            # Replace the @partial with the selected path
            at_pos = current.rfind("@")
            if at_pos != -1:
                before_at = current[:at_pos]
                workspace = getattr(self.app.state, 'workspace', '.') if hasattr(self.app, 'state') else '.'
                full_path = os.path.join(workspace, suggestion)
                # Add trailing slash for directories to allow further navigation
                if os.path.isdir(full_path):
                    suffix = "/"
                else:
                    suffix = " "
                self.text = before_at + "@" + suggestion + suffix
            else:
                self.text = suggestion
        else:
            self.text = suggestion
        self.cursor_position = len(self.text)
        self.refresh()
