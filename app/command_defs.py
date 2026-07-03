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
]
