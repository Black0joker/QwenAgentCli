from textual.widgets import Static
from textual.containers import Container
from rich.text import Text

class ConversationView(Container):
    """Conversation area that displays messages. It is meant to be placed inside a scrollable container."""
    DEFAULT_CSS = """
    .user-message {
        height:3;
        background: #292929;
        padding: 1 1;
        margin: 2 0;
        color: #FFFFFF;
        
    }

    .user-message Static {
        color: #FFFFFF;
    }
    .user-message .command-message {
        color: #C792EA;
    }
    .assistant-message {
        margin: 1 0;
        color: #FFFFFF;
        background: black;
        text-style: bold;
    }
    .system-message {
        margin: 1 0;
        background: black;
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
        elif text.startswith("✦"):
            # User messages: gray "✦" prefix, white content
            styled_text = Text("✦", style="#C792EA") + Text(text[1:], style="white")
            container = Container(
                Static(styled_text),
                classes="assistant-message"
            )
            self.mount(container)

        else:
            # Other messages (system, agent asks, tool info) - use markup directly
            self.mount(Static(text, classes="system-message", markup=True))
        # Schedule scroll after layout is complete
        parent = self.parent
        if parent and hasattr(parent, 'scroll_end'):
            self.call_after_refresh(lambda p=parent: p.scroll_end(animate=False) if p else None)

    def clear(self) -> None:
        """Clear all messages."""
        self.remove_children()
