from dataclasses import dataclass
from typing import Optional

# Available models that can be cycled through via /model toggle
AVAILABLE_MODELS = ["qwen4-max", "qwen3.8-max","qwen3.7-max","qwen3.7-plus" ]


def next_fallback_model(current: str) -> Optional[str]:
    """Return the next lower model in ``AVAILABLE_MODELS``, or None when spent.

    The list is ordered strongest -> weakest, so hitting a model's daily limit
    continues with the entry that follows it. An unknown current model (only
    possible from legacy state; ``/model`` validates names) starts at the top
    of the list.
    """
    try:
        index = AVAILABLE_MODELS.index(current)
    except ValueError:
        index = -1
    if index >= len(AVAILABLE_MODELS) - 1:
        return None
    return AVAILABLE_MODELS[index + 1]

@dataclass
class Command:
    name: str
    description: str
    requires_arguments: bool = False
    
    def __post_init__(self):
        """Validate that command name starts with '/'."""
        if not self.name.startswith('/'):
            raise ValueError(f"Command name must start with '/': {self.name}")

COMMANDS = [
    Command("/clear", "Clear the conversation"),
    Command("/help", "Show available commands"),
    Command("/new", "Start a new chat session on the server"),
    Command("/settings", "Display current settings"),
    Command("/model", "Toggle active model (qwen4-max -> qwen3.8-max -> qwen3.7-max -> qwen3.7-plus) or set with /model <name>"),
    Command("/quit", "Exit the application"),
    Command("/chats", "Open interactive chat selector (arrows/click select, Ctrl+D delete)"),
    Command("/change_chat", "Change to a different chat (use number or ID)", requires_arguments=True),
    Command("/permission", "Toggle permission mode between auto and read-only"),
    Command("/change_token", "Update authentication token and recreate client", requires_arguments=True),
    Command("/me", "Display current user info (id, name, email)"),
    Command("/update_system_prompt", "Update system prompt (1=software_engineer, 2=cyber_security)", requires_arguments=True),
    Command("/remove_chat", "Remove a specific chat by ID or index", requires_arguments=True),
    Command("/remove_chats", "Remove all chats"),
    Command("/mode", "Toggle mode between normal and thinking"),
    Command("/reasoning", "Show/hide model reasoning in the conversation (/reasoning on|off)"),
    Command("/download_history", "Download current chat messages to [chat_id]_messages.json"),
    Command("/download_all_chats", "Download all chats with full history to all_chats.json"),
    Command("/current_chat", "Display current chat ID, parent message ID, and title"),
    Command("/upload_chat", "Upload a chat from a JSON file (e.g., /upload_chat path/to/file.json)", requires_arguments=True),
    Command("/attach", "Attach an image to the next message (/attach path/to/image.png, or drag-and-drop / paste a quoted image path)", requires_arguments=True),
    Command("/attachments", "List currently pending image attachments"),
    Command("/clear_attachments", "Remove all pending image attachments"),
    Command("/tokens", "Display the number of available tokens"),
    Command("/add_token", "Append an access token (and optional refresh token) to the tokens list", requires_arguments=True),
    Command("/refresh_token", "Renew the access token from the stored refresh token"),
    Command("/register_account", "Create a new Qwen account (temp email + signup + activation)"),
    Command("/init", "Analyze workspace and create/refresh QWEN.md project reference"),
    Command("/mcp", "List MCP servers/tools, or /mcp reload|start|stop to manage them", requires_arguments=False),
    Command("/plan", "Toggle plan mode (research-first, questions before work) — same as TAB"),
]
