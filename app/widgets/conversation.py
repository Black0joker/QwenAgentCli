import re
from textual.widgets import Static, LoadingIndicator, Collapsible
from textual.containers import Container, Horizontal
from rich.text import Text
from rich.markup import render as rich_markup_render
from rich.errors import MarkupError
from textual.markup import MarkupError as TextualMarkupError
from app.utils.markup import safe_escape, render_model_markup

# Finished-answer styling (single source of truth — streaming, finalized,
# and non-streamed paths must all match). Neutral body with a soft accent
# marker: large areas of saturated color strain the eyes on dark themes.
FINISH_BODY_STYLE = "#c9d1d9"
FINISH_MARKER_STYLE = "#6a9955"

# Display-only cap for the expandable tool detail payload. The tool result
# itself is never truncated; this only bounds what is rendered in the card so
# a multi-megabyte response cannot freeze the layout when expanded.
MAX_DETAIL_CHARS = 8000
MAX_DETAIL_LINES = 200


def format_detail(value, label: str = "") -> str:
    """Pretty-print a tool payload for display, capped for the UI.

    Returns plain text (no Rich markup) so callers can escape it. The cap is
    display-only: the value the model receives is untouched.
    """
    import json

    try:
        if isinstance(value, str):
            text = value
        else:
            text = json.dumps(value, indent=2, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        text = str(value)

    if not text:
        return ""

    lines = text.splitlines()
    truncated = False
    if len(lines) > MAX_DETAIL_LINES:
        lines = lines[:MAX_DETAIL_LINES]
        truncated = True
    text = "\n".join(lines)
    if len(text) > MAX_DETAIL_CHARS:
        text = text[:MAX_DETAIL_CHARS]
        truncated = True
    if truncated:
        text += "\n… truncated for display (full value was sent to the model)"
    return text


class ConversationView(Container):
    """Conversation area that displays messages. It is meant to be placed inside a scrollable container."""
    DEFAULT_CSS = """
    .user-message {
    height:auto;
        background: #161b22;
        border-left: solid #58a6ff;
        padding: 1 1;
        margin: 2 0;
        color: #c9d1d9;
        
    }

    .user-message Static {
        color: #c9d1d9;
    }
    .user-message .command-message {
        color: #bc8cff;
    }
    .assistant-message {
        margin: 1 0;
        border-left: solid #bc8cff;
        color: #c9d1d9;
        background: #0d1117;
        text-style: bold;
    }
    .system-message {
        margin: 1 0;
        background: #0d1117;
        color: #8b949e;
    }
    .tool-message {
        height: auto;
        margin: 1 0;
        padding: 0 1;
        background: #0d1117;
        border-left: solid #d29922;
    }
    .tool-message.tool-success { border-left: solid #3fb950; }
    .tool-message.tool-error { border-left: solid #f85149; }
    .tool-message.tool-denied { border-left: solid #f85149; }
    .tool-message .tool-row { height: auto; }
    .tool-message LoadingIndicator {
        width: 3;
        height: 1;
        color: #d29922;
        background: #0d1117;
    }
    .tool-message .tool-label {
        color: #c9d1d9;
        height: auto;
    }
    .tool-message Collapsible {
        height: auto;
        background: #0d1117;
        border: none;
        padding: 0 0 0 1;
        margin: 0;
    }
    .tool-message Collapsible > CollapsibleTitle {
        background: #0d1117;
        color: #8b949e;
        padding: 0;
    }
    .tool-message Collapsible > CollapsibleTitle:hover {
        color: #58a6ff;
        background: #161b22;
    }
    .tool-message Collapsible Contents {
        background: #0d1117;
        padding: 0 0 0 1;
    }
    .tool-message .tool-detail {
        color: #8b949e;
        background: #0d1117;
        height: auto;
    }
    .reasoning-message {
        height: auto;
        margin: 1 0;
        padding: 0 1;
        background: #0d1117;
        border-left: solid #6e7681;
    }
    .reasoning-message .reasoning-title {
        height: 1;
        color: #6e7681;
    }
    .reasoning-message .reasoning-body {
        height: auto;
        color: #8b949e;
        text-style: italic;
    }
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.stylize = True
    
    def write(self, text: str) -> None:
        """Add a message to the conversation."""
        # Determine if it's a user message (starts with "> ")
        if text.startswith("> "):
            content = text[2:]
            if content.startswith("/"):
                # Command message: apply command-message class for purple color
                container = Container(
                    Static(text, classes="command-message"),
                    classes="user-message"
                )
            
            else:
                # Normal message: gray ">" prefix, white content
                styled_text = Text("> ", style="#C792EA") + Text(content, style="white")
                container = Container(
                    Static(styled_text),
                    classes="user-message"
                )
            self.mount(container)
        

        else:
            # Other messages (system, agent asks, tool info)
            # Detect Rich markup tags anywhere in the text (not just at the start).
            # Matches patterns like [dim], [bold cyan], [#c9d1d9], [/dim], [bold #ff9966], etc.
            if re.search(r'\[/?\s*(?:bold|dim|italic|underline|strike|blink|blink2|reverse|conceal|overline|red|green|blue|cyan|magenta|yellow|white|black|bright_\w+|#[0-9a-fA-F]{3,8}|on\s+\S+|link\s*=)(?:\s+(?:\w+|#[0-9a-fA-F]{3,8}))*\s*\]', text):
                # Contains intentional Rich markup from our own code - validate and render it
                try:
                    rich_markup_render(text)
                    self.mount(Static(text, classes="system-message", markup=True))
                except MarkupError:
                    # Markup is malformed (e.g. unbalanced tags from external content)
                    self.mount(Static(text, classes="system-message", markup=False))
            else:
                # No markup detected - display as plain text to prevent injection
                self.mount(Static(text, classes="system-message", markup=False))
        # Schedule scroll after layout is complete
        parent = self.parent
        if parent and hasattr(parent, 'scroll_end'):
            self.call_after_refresh(lambda p=parent: p.scroll_end(animate=False) if p else None)

    def _scroll_to_end(self) -> None:
        parent = self.parent
        if parent and hasattr(parent, 'scroll_end'):
            self.call_after_refresh(lambda p=parent: p.scroll_end(animate=False) if p else None)

    # ------------------------------------------------------------------
    # Transient tool activity line
    # ------------------------------------------------------------------
    # Shown from the moment the parser sees the tool name until the tool
    # finishes, then removed so only the result card remains.

    def write_tool_activity(self, text: str) -> "Static":
        """Mount a transient 'Reading file...' line and return its widget."""
        widget = Static(text, classes="tool-activity", markup=True)
        self.mount(widget)
        self._scroll_to_end()
        return widget

    def set_tool_activity(self, text: str, widget=None) -> "Static":
        """Show the transient activity line, reusing ``widget`` when possible.

        Reusing in place (instead of remove + mount) avoids a frame where both
        the old and the new line are in the DOM: ``remove()`` is deferred to the
        next pump cycle while ``mount()`` applies immediately.
        """
        if widget is not None and getattr(widget, "is_attached", False):
            widget.update(text)
            self._scroll_to_end()
            return widget
        return self.write_tool_activity(text)

    def remove_tool_activity(self, widget) -> None:
        """Remove a transient activity line, tolerating an already-gone widget."""
        if widget is None:
            return
        try:
            widget.remove()
        except Exception:
            pass

    @staticmethod
    def _build_detail(detail, collapsed_map=None) -> "Collapsible | None":
        """Build the expandable payload block, or None when there is nothing to show.

        ``detail`` is a list of ``(title, text)`` pairs. Each becomes its own
        collapsible section so arguments and response stay separable.

        ``collapsed_map`` restores per-section state by position, applied at
        construction so the widgets are correct before they are ever mounted.

        The body is rendered with ``markup=False``, so the JSON is passed
        through verbatim: escaping it would show backslashes around quotes.
        """
        if not detail:
            return None
        collapsed_map = collapsed_map or {}
        sections = []
        for title, text in detail:
            if not text:
                continue
            index = len(sections)
            sections.append(
                Collapsible(
                    Static(text, markup=False, classes="tool-detail"),
                    title=title,
                    collapsed=collapsed_map.get(index, True),
                )
            )
        if not sections:
            return None
        return Container(*sections, classes="tool-detail-block")

    def write_tool_running(self, label, detail=None) -> "Container":
        """Mount a tool-call card in its running (in-progress) state.

        ``detail`` is an optional list of ``(title, text)`` pairs rendered as
        collapsed, click-to-expand sections under the label row.

        Returns the container so the caller can finalize it once the tool finishes.
        """
        spinner = LoadingIndicator()
        label_static = Static(label, classes="tool-label")
        row = Horizontal(spinner, label_static, classes="tool-row")
        children = [row]
        detail_block = self._build_detail(detail)
        if detail_block is not None:
            children.append(detail_block)
        container = Container(*children, classes="tool-message tool-running")
        self.mount(container)
        self._scroll_to_end()
        return container

    @staticmethod
    def _collapsed_states(container) -> dict:
        """Record the expanded/collapsed state of each detail section."""
        states = {}
        try:
            for index, collapsible in enumerate(container.query(Collapsible)):
                states[index] = collapsible.collapsed
        except Exception:
            pass
        return states

    def finalize_tool(self, container, markup_lines, state: str, detail=None) -> None:
        """Replace a running tool card's content with the final result.

        state: 'success' | 'error' | 'denied'

        ``detail`` (optional) is rebuilt after the label; previously expanded
        sections stay expanded so the card does not collapse while being read.
        """
        if container is None:
            return
        previous = self._collapsed_states(container)
        try:
            container.remove_class("tool-running")
            container.add_class(f"tool-{state}")
            container.remove_children()
            text = "\n".join(markup_lines)
            children = [Static(text, markup=True, classes="tool-label")]
            detail_block = self._build_detail(detail, collapsed_map=previous)
            if detail_block is not None:
                children.append(detail_block)
            container.mount(*children)
            # (collapsed state is applied at construction via _build_detail)
        except Exception:
            for line in markup_lines:
                self.write(line)
        self._scroll_to_end()

    def write_stream_start(self) -> "Static":
        """Create and mount a widget for streaming text output."""
        widget = Static("", classes="system-message", markup=True)
        self.mount(widget)
        self._scroll_to_end()
        return widget

    @staticmethod
    def _safe_escape(text: str) -> str:
        """Escape text for safe embedding in Rich markup (delegates to shared util)."""
        return safe_escape(text)

    def write_stream_update(self, widget, text: str) -> None:
        """Update the streaming widget with accumulated text."""
        if widget is not None:
            try:
                widget.update(f"[{FINISH_MARKER_STYLE}]✦[/{FINISH_MARKER_STYLE}] [{FINISH_BODY_STYLE}]{render_model_markup(text)}[/{FINISH_BODY_STYLE}]")
            except (MarkupError, TextualMarkupError):
                # Fallback: render as plain escaped text without color tags.
                # Both error classes are caught because Static(markup=True)
                # parses with textual.markup, whose MarkupError is distinct
                # from rich.errors.MarkupError.
                widget.update(f"✦ {self._safe_escape(text)}")

    def write_stream_end(self, widget, text: str) -> None:
        """Finalize the streaming widget."""
        if widget is not None:
            try:
                widget.update(f"[{FINISH_MARKER_STYLE}]✦[/{FINISH_MARKER_STYLE}] [{FINISH_BODY_STYLE}]{render_model_markup(text)}[/{FINISH_BODY_STYLE}]")
            except (MarkupError, TextualMarkupError):
                widget.update(f"✦ {self._safe_escape(text)}")
        self._scroll_to_end()

    def write_reasoning_start(self) -> "Static":
        """Mount a dim reasoning block and return its body widget.

        The body is a plain-text Static (``markup=False``) so model text is
        rendered verbatim — no escaping or markup-injection concerns.
        """
        header = Static("\u25b8 Reasoning", classes="reasoning-title")
        body = Static("", classes="reasoning-body", markup=False)
        container = Container(header, body, classes="reasoning-message")
        self.mount(container)
        self._scroll_to_end()
        return body

    def write_reasoning_update(self, widget, text: str) -> None:
        """Update a live reasoning body with the accumulated text."""
        if widget is not None:
            try:
                widget.update(text)
            except Exception:  # noqa: BLE001 - a failed repaint must not break the stream
                pass

    def write_reasoning_end(self, widget) -> None:
        """Finalize a reasoning block (it stays in scrollback)."""
        self._scroll_to_end()

    def clear(self) -> None:
        """Clear all messages."""
        self.remove_children()
