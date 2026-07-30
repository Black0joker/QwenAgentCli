import os
from textual.widgets import Input
from textual import events
from textual.message import Message
from typing import Any, cast

from app.widgets.suggestions import SuggestionsList
from app.agent.logger import Logger

def _list_directory(dir_path: str, workspace: str) -> list[dict]:
    """List direct children (files and subdirectories) of dir_path.
    
    Returns a list of dicts with 'name' (relative path from workspace) and 'is_dir' keys.
    Directories are listed first (sorted), then files (sorted).
    Skips hidden entries (starting with '.') and __pycache__.
    """
    try:
        if not os.path.isdir(dir_path):
            Logger.error(f"_list_directory: dir_path does not exist or is not a directory: {dir_path}")
            return []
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
    except (OSError, PermissionError) as e:
        Logger.error(f"_list_directory error: {e}")
        return []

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
        Logger.info(f"InputBox.watch_value: old='{old_value}' new='{new_value}'")
        if "@" in new_value:
            Logger.info("InputBox.watch_value: @ detected, calling _check_at_mention")
            self._check_at_mention(new_value)
        else:
            try:
                suggestions = self.app.query_one("#suggestions", SuggestionsList)
                Logger.info(f"InputBox.watch_value: found suggestions, hiding")
                suggestions.hide()
            except Exception as e:
                Logger.info(f"InputBox.watch_value: query_one failed: {e}")
        self._emit_text_changed()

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
                # After selecting a file/folder via @ mention, always just focus
                # and let the user continue typing their prompt. Never auto-send.
                if "@" in self.text:
                    self.cursor_position = len(self.text)
                    self.refresh()
                    self.focus()
                    return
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
        
        When just '@' is typed (no partial path), lists the direct children
        of the workspace (current path). When a partial path ending with '/'
        is provided, lists the direct children of that subdirectory. When a
        partial path without trailing '/' is provided, lists siblings of the
        partial's parent directory filtered by the partial's basename prefix.
        This enables directory-style browsing via successive selections.
        """
        Logger.info(f"InputBox._check_at_mention called with text='{text}'")
        suggestions = None
        try:
            suggestions = self.app.query_one("#suggestions", SuggestionsList)
            Logger.info(f"InputBox._check_at_mention: query_one succeeded, suggestions={suggestions}, type={type(suggestions)}, bool={bool(suggestions)}")
        except Exception as e:
            Logger.info(f"InputBox._check_at_mention: query_one failed: {e}")
        if suggestions is None:
            Logger.info("InputBox._check_at_mention: suggestions is None after lookup")
            return
        Logger.info(f"InputBox._check_at_mention: suggestions widget found, is_visible={suggestions.is_visible}")
        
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
                Logger.info(f"_check_at_mention: workspace={workspace}, found {len(entries)} entries")
            elif partial.endswith("/"):
                # e.g., @folder/ - list direct children of that subdirectory
                target = os.path.normpath(os.path.join(workspace, partial))
                if os.path.isdir(target):
                    entries = _list_directory(target, workspace)
                else:
                    entries = []
            else:
                # Partial path with a basename prefix to filter by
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
                self.text = before_at + "@" + suggestion + suffix
            else:
                self.text = suggestion
        else:
            self.text = suggestion
        self.cursor_position = len(self.text)
        self.refresh()
