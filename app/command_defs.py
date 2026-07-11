from dataclasses import dataclass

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
    Command("/new", "Start a new conversation"),
    Command("/settings", "Display current settings"),
    Command("/model", "Set the active model", requires_arguments=True),
    Command("/quit", "Exit the application"),
    Command("/chats", "List all chats"),
    Command("/change_chat", "Change to a different chat (use number or ID)", requires_arguments=True),
    Command("/permission", "Toggle permission mode between auto and read-only"),
    Command("/change_cookies", "Update cookies from a cookie string and recreate client", requires_arguments=True),
    Command("/me", "Display current user info (id, name, email)"),
]
