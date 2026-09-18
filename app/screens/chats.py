from textual.screen import ModalScreen
from textual.widgets import Label, ListItem, ListView
from textual.containers import Vertical
from textual.binding import Binding
from textual.message import Message
from app.utils.markup import safe_escape as escape


class ChatsScreen(ModalScreen):
    """Quick-open style chat selector (Ctrl+P-like overlay window).

    Dismiss result: the selected chat id, or None when cancelled.
    Arrows/Enter/click come free from ListView; ctrl+d deletes the
    highlighted chat in place; escape closes without selecting.
    """

    BINDINGS = [
        Binding("ctrl+d", "delete_chat", "Delete chat"),
        Binding("escape", "cancel", "Close"),
    ]

    DEFAULT_CSS = """
    ChatsScreen {
        align: center middle;
    }
    ChatsScreen #chats-dialog {
        width: 70;
        height: auto;
        max-height: 18;
        background: #161b22;
        border: solid #30363d;
        padding: 0;
    }
    ChatsScreen #chats-title {
        height: auto;
        padding: 0 1;
        background: #1c2128;
        color: #c9d1d9;
    }
    ChatsScreen #chats-list {
        height: auto;
        max-height: 14;
    }
    """

    class DeleteRequested(Message):
        """Posted when ctrl+d is pressed on the highlighted chat."""
        def __init__(self, chat_id: str):
            self.chat_id = chat_id
            super().__init__()

    def __init__(self, chats: list, active_id=None) -> None:
        super().__init__()
        self._chats = list(chats or [])
        self._active_id = active_id
        self._title = None

    def _row_label(self, number: int, chat: dict) -> str:
        title = escape(str(chat.get("title", "Untitled")))
        label = f"{number}) {title}"
        if self._active_id and chat.get("id") == self._active_id:
            label += " [bold #3fb950]\u25cf[/bold #3fb950]"
        return label

    def _header_text(self) -> str:
        total = len(self._chats)
        return (
            f"[bold #58a6ff]{total} chat(s)[/bold #58a6ff] "
            "[dim]\u2191/\u2193 navigate \u00b7 Enter/click select "
            "\u00b7 Ctrl+D delete \u00b7 ESC close[/dim]"
        )

    def compose(self):
        with Vertical(id="chats-dialog"):
            self._title = Label(self._header_text(), id="chats-title")
            yield self._title
            items = []
            for n, chat in enumerate(self._chats, 1):
                item = ListItem(Label(self._row_label(n, chat)))
                item.chat_id = chat.get("id", "")
                items.append(item)
            yield ListView(*items, id="chats-list")

    def on_mount(self) -> None:
        self.query_one("#chats-list", ListView).focus()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        """Enter or click: close the window with the chosen chat id."""
        event.stop()
        chat_id = getattr(event.item, "chat_id", "")
        self.dismiss(chat_id or None)

    def action_delete_chat(self) -> None:
        """Ctrl+D: ask the app to delete the highlighted chat (stays open)."""
        try:
            highlighted = self.query_one("#chats-list", ListView).highlighted_child
        except Exception:
            highlighted = None
        chat_id = getattr(highlighted, "chat_id", "") if highlighted is not None else ""
        if chat_id:
            self.post_message(self.DeleteRequested(chat_id))

    def action_cancel(self) -> None:
        self.dismiss(None)

    async def remove_chat_row(self, chat_id: str) -> bool:
        """Drop a deleted chat and renumber rows; False when none remain."""
        index = next((i for i, c in enumerate(self._chats) if c.get("id") == chat_id), None)
        if index is None:
            return bool(self._chats)
        self._chats.pop(index)
        try:
            await self.query_one("#chats-list", ListView).pop(index)
        except Exception:
            pass
        # Renumber the remaining rows.
        try:
            for n, item in enumerate(self.query(ListItem), 1):
                chat = self._chats[n - 1]
                label = item.query_one(Label)
                label.update(self._row_label(n, chat))
        except Exception:
            pass
        if self._title is not None:
            try:
                self._title.update(self._header_text())
            except Exception:
                pass
        return bool(self._chats)
