# Test file for future unit tests

from app.command_defs import COMMANDS

# Commands that require additional arguments (e.g., /model gpt-4)
ARG_COMMANDS = {cmd.name for cmd in COMMANDS if cmd.requires_arguments}

def _is_complete_command(text: str) -> bool:
    parts = text.split()
    if not parts:
        return False
    cmd = parts[0]
    return cmd in [c.name for c in COMMANDS]

text="/cle"
print(text.startswith("/") and not _is_complete_command(text))