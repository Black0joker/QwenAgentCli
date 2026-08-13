import re
from textual.widgets import Static
from textual.containers import Container
from rich.text import Text
from rich.markup import render as rich_markup_render
from rich.errors import MarkupError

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
            # Matches patterns like [dim], [bold cyan], [#88d8b0], [/dim], [bold #ff9966], etc.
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

    def clear(self) -> None:
        """Clear all messages."""
        self.remove_children()
