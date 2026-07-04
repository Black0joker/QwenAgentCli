from dataclasses import dataclass

@dataclass
class Command:
    name: str
    description: str
    requires_arguments: bool = False

COMMANDS = [
    Command("/clear", "Clear the conversation"),
    Command("/help", "Show available commands"),
    Command("/new", "Start a new conversation"),
    Command("/settings", "Display current settings"),
    Command("/model", "Set the active model", requires_arguments=True),
    Command("/quit", "Exit the application"),
    Command("/chats", "List all chats"),
    Command("/change_chat", "Change to a different chat (use number or ID)", requires_arguments=True),
    Command("/change_mode", "Toggle mode between thinking and normal"),
]
