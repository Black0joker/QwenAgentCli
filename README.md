# QuenAgent

QuenAgent is a terminal-based UI application for interacting with the Qwen AI chat API. Built with [Textual](https://github.com/Textualize/textual), it provides an autonomous software engineering agent interface directly in your terminal, supporting streaming responses, tool execution, chat management, and permission controls.

## Features

- **Terminal UI**: Rich terminal interface powered by Textual with custom widgets (header, footer, conversation view, input box, status bar, suggestions).
- **Qwen Chat API Integration**: Communicates with `chat.qwen.ai` API v2 for chat completions, session management, and user settings.
- **Streaming Responses**: Real-time streaming of AI responses with thinking summaries, reasoning indicators, and token usage tracking.
- **Tool Execution**: Built-in tool system supporting file operations, shell commands, web search, glob/grep search, background processes, and more.
- **Permission System**: Toggle between auto and read-only permission modes for tool execution with interactive approval prompts.
- **Chat Management**: Create, list, switch, and delete chat sessions.
- **Command System**: Slash commands for quick actions (`/help`, `/model`, `/chats`, `/permission`, etc.).
- **System Prompt Customization**: Update the agent's system prompt from `system_quen.md` via `/update_system_prompt`.
- **Background Process Support**: Run long-running shell commands in the background and retrieve their output.
- **Path Traversal Protection**: Security validation prevents tool operations outside the workspace directory.

## Project Structure

```
NewQwen/
├── main.py                 # Application entry point
├── test.py                 # Test/example script for QuenClient
├── plan.md                 # Tool reference documentation
├── system_quen.md          # System prompt for the agent
├── cert.pem                # SSL certificate (gitignored)
├── config/
│   └── cookies.json        # Authentication cookies (gitignored)
├── logs/                   # Stream logs per chat session
└── app/
    ├── app.py              # MainApp Textual application class
    ├── agent_wrapper.py    # Agent wrapper bridging UI and client
    ├── command_defs.py     # Slash command definitions
    ├── commands.py         # Command implementations
    ├── agent/
    │   ├── module.py       # QuenClient, tool execution, stream parsing
    │   ├── configData.py   # Headers, cookie load/save utilities
    │   ├── jsonrepair.py   # JSON repair utility for malformed streams
    │   └── logger.py       # Logging utilities
    ├── widgets/            # Custom Textual widgets
    ├── screens/            # Textual screens
    ├── layouts/            # Layout components
    ├── state/              # Application state management
    ├── theme/              # Theme configuration
    ├── animations/         # UI animations
    └── utils/              # Utility modules
```

## Requirements

- Python 3.8+
- [Textual](https://github.com/Textualize/textual)
- [Requests](https://github.com/psf/requests)

Install dependencies:

```bash
pip install textual requests
```

## Configuration

### Authentication

The application requires valid Qwen chat cookies stored in `config/cookies.json`. At minimum, a `token` field is required:

```json
{
  "qwen-theme": "dark",
  "token": "your-jwt-token-here"
}
```

You can update the token at runtime using the `/change_token <token>` command.

### System Prompt

Edit `system_quen.md` to customize the agent's behavior, then apply it with `/update_system_prompt`.

### Model Selection

The default model is `qwen3.7-max`. Change it at runtime with:

```
/model qwen3.7-max
```

## Usage

Run the application:

```bash
python main.py
```

### Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Ctrl+Q` | Toggle permission mode (auto / read-only) |
| `Ctrl+E` | Exit application |

### Slash Commands

| Command | Description |
|---------|-------------|
| `/clear` | Clear the conversation |
| `/help` | Show available commands |
| `/new` | Start a new conversation |
| `/settings` | Display current settings |
| `/model <name>` | Set the active model |
| `/quit` | Exit the application |
| `/chats` | List all chat sessions |
| `/change_chat <id\|number>` | Switch to a different chat |
| `/permission` | Toggle permission mode |
| `/change_token <token>` | Update authentication token |
| `/me` | Display current user info |
| `/update_system_prompt` | Reload system prompt from `system_quen.md` |
| `/remove_chat <id\|number>` | Remove a specific chat (by ID or index from `/chats`) |
| `/remove_chats` | Remove all chats except the current one |

### Available Tools

The agent can invoke the following tools during conversations:

- `current_path` – Get current workspace path
- `list_directory` – List directory contents
- `glob` – Find files matching patterns
- `grep_search` – Search file contents with regex
- `read_file` / `write_file` / `replace` – File operations
- `run_shell_command` – Execute shell commands (foreground or background)
- `list_background_processes` / `read_background_output` – Background process management
- `google_web_search` / `web_fetch` – Web search and content fetching
- `enter_plan_mode` – Switch to read-only planning mode
- `ask_user` / `user_response` – Interactive user prompts

## Security

- All file and shell tool operations are validated against the workspace root to prevent path traversal attacks.
- Sensitive files (`cookies.json`, `cert.pem`, logs) are excluded from version control via `.gitignore`.
- Tool permission system allows users to approve, deny, or auto-approve tool executions.

## License

This project is provided as-is. See individual dependency licenses for terms.
