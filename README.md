# QwenAgent

QwenAgent is a terminal-based UI application for interacting with the Qwen AI chat API. Built with [Textual](https://github.com/Textualize/textual), it provides an autonomous software engineering agent interface directly in your terminal, supporting streaming responses, tool execution, chat management, permission controls, and dual operating modes.

## Features

- **Terminal UI**: Rich terminal interface powered by Textual with custom widgets (header, footer, conversation view, input box, status bar, suggestions, tool permission dialog, gradient logo).
- **Qwen Chat API Integration**: Communicates with `chat.qwen.ai` API v2 for chat completions, session management, user settings, and personalization.
- **Dual Operating Modes**: Toggle between `normal` (fast) and `thinking` (deep reasoning with summaries, default) modes via `/mode` or `Ctrl+T`.
- **Streaming Responses**: Real-time streaming of AI responses with thinking summaries, reasoning indicators, token usage tracking, and incremental JSON parsing.
- **Tool Execution**: Built-in tool system supporting file operations, file upload (OSS/STS), shell commands, web search (DuckDuckGo fallback), glob/grep search, background processes, plan mode, and more.
- **Permission System**: Toggle between auto and read-only permission modes for tool execution with interactive approval prompts (allow once / allow session / deny).
- **Chat Management**: Create, list, switch, delete individual chats, and bulk-remove all chats except the current one.
- **Command System**: Slash commands for quick actions (`/help`, `/model`, `/chats`, `/permission`, `/mode`, `/me`, etc.).
- **System Prompt Customization**: Update the agent's system prompt from `system_qwen.md` via `/update_system_prompt`.
- **Background Process Support**: Run long-running shell commands in the background with streaming output — partial results are available via `read_background_output` while the process is still running. Background processes run without a timeout and can be terminated via `kill_process`. Completed processes are automatically cleaned up after their output is read, and threads are properly released.
- **Image Attachments**: Upload images via `/attach` and queue them for inclusion with the next prompt, enabling vision-based interactions with the agent.
- **File Mentions**: Use `@` followed by a filename in the input box to quickly reference and select files from your workspace, with directory-style browsing (selecting a folder appends `/` to navigate into it; hidden entries and `__pycache__` are skipped). The agent can then read and work with these files directly (e.g., `read @module.py @config.json`).
- **Agent Cancellation**: Press `ESC` during a running completion to immediately stop the server-side stream, cancel the agent task, and reset the UI. A cancellation notice is written to the conversation and a transient "Canceling....." status is shown while the request is being stopped.
- **Resilient Streaming**: Automatic detection and recovery from stream timeouts (`keep_alive` watchdog), quota limits, and transient server errors — the wrapper stops the server-side completion, rolls back to the previous parent message, and retries.
- **Dynamic Terminal Title**: The terminal window/tab title updates live with the current status (e.g., `QwenAgent - Thinking...`) on Windows.
- **Path Traversal Protection**: Security validation prevents tool operations outside the workspace directory using a fast prefix check backed by `os.path.commonpath`.
- **Syntax Highlighting**: VSCode Dark+ themed code display using Pygments and Rich.
- **Async Architecture**: Agent runs as asyncio tasks with threaded stream workers to keep the UI responsive. Network-bound operations (chat creation, chat switching, completion cancellation, history download, etc.) are offloaded to background threads to keep the UI responsive.
- **Status Bar**: Live status indicator with animated spinner, elapsed-seconds timer, and a comma-formatted token counter (e.g., `· 179,882 tokens`).
- **PyInstaller Bundling**: Build standalone executables with bundled system prompt.

## Project Structure

```
QwenAgentCli/
├── main.py                 # Application entry point
├── README.md               # Project documentation
├── task.md                 # Development task notes
├── system_qwen.md          # System prompt for the agent
├── QwenAgent.spec          # PyInstaller spec for building executable
├── cert.pem                # SSL certificate (optional, e.g. Charles Proxy)
├── .gitignore              # Git ignore rules
├── .github/                # GitHub configuration (workflows placeholder)
├── build/                  # PyInstaller build output (gitignored)
├── dist/                   # PyInstaller distribution output (gitignored)
├── config/
│   └── cookies.json        # Authentication cookies (gitignored)
├── logs/                   # Stream and tool call logs
│   ├── agent.log           # General agent log
│   ├── error.log           # Error log for chat loading failures
│   ├── tool_calls.log      # Structured tool invocation log (JSON lines)
│   └── {chat_id}/          # Per-chat stream logs (grouped by chat_id)
└── app/
    ├── __init__.py
    ├── app.py              # MainApp Textual application class
    ├── agent_wrapper.py    # Agent wrapper bridging UI and client (async)
    ├── command_defs.py     # Slash command definitions and available models
    ├── agent/
    │   ├── module.py       # QwenClient, tool execution, stream parsing
    │   ├── configData.py   # Headers, cookie load/save, multi-token rotation
    │   ├── image_upload.py # Remote image upload client
    │   ├── logger.py       # Logging utilities (console + file + structured)
    │   └── parser.py       # Incremental JSON stream parser
    ├── widgets/
    │   ├── __init__.py
    │   ├── conversation.py # Conversation display view
    │   ├── footer.py       # Footer bar (workspace, branch, model, mode, permission)
    │   ├── header.py       # Header widget
    │   ├── input_box.py    # Input box with @ mentions and suggestions
    │   ├── logo.py         # Gradient ASCII logo display
    │   ├── status.py       # Status bar with timer and token count
    │   ├── suggestions.py  # Command/file suggestion list
    │   └── tool_permission.py # Tool permission dialog widget
    ├── screens/
    │   └── __init__.py     # Placeholder for future screens
    ├── layouts/
    │   └── __init__.py     # Placeholder for future layouts
    ├── state/
    │   ├── __init__.py
    │   └── app_state.py    # Application state management (model, workspace, branch)
    ├── theme/
    │   └── __init__.py     # Placeholder for future theme config
    ├── animations/
    │   └── __init__.py     # Placeholder for future animations
    ├── commands/
    │   └── __init__.py     # Placeholder (commands defined in command_defs.py)
    └── utils/
        └── syntax_highlighter.py  # VSCode-themed syntax highlighting
```

## Requirements

- Python 3.10+
- [Textual](https://github.com/Textualize/textual)
- [Requests](https://github.com/psf/requests)
- [Rich](https://github.com/Textualize/rich) (installed with Textual; used for rendering and markup)
- [Pygments](https://pygments.org/) (for syntax highlighting)

Install dependencies:

```bash
pip install textual requests pygments
```

## Configuration

### Authentication

The application requires valid Qwen chat cookies stored in `config/cookies.json`. The recommended format uses a `tokens` list to support **multi-token rotation** (automatic failover on rate limits):

```json
{
  "qwen-theme": "dark",
  "tokens": [
    "your-first-jwt-token",
    "your-second-jwt-token",
    "your-third-jwt-token"
  ]
}
```

- The **first token** in the list is always the active one used by the client.
- When a `RateLimited` response is received, the application automatically:
  1. Downloads all chats from the rate-limited account via `/api/v2/chats/all`.
  2. Removes the rate-limited token from `cookies.json`.
  3. Recreates the client with the next token in the list.
  4. Uploads the downloaded chats to the new account (in-memory, no filesystem I/O).
  5. Fetches chats on the new account, selects the migrated chat corresponding to the previous session, and resumes with its parent message ID.
  6. Retries the last prompt on the new account.

The legacy single-token format (`"token": "..."`) is still supported as a fallback and will be transparently migrated to the `tokens` list when you run `/change_token <token>`.

You can update the token at runtime using the `/change_token <token>` command.

### System Prompt

Edit `system_qwen.md` to customize the agent's behavior, then apply it with `/update_system_prompt`. This updates both the personalization instruction and disables built-in server-side tools to avoid conflicts.

### Model Selection

The default model is `qwen3.8-max`. Change it at runtime with:

```
/model qwen3.8-max
/model qwen3.7-max
/model qwen3.7-plus
```

Calling `/model` without arguments cycles through the available models in order (`qwen3.8-max` -> `qwen3.7-max` -> `qwen3.7-plus`).

## Usage

Run the application:

```bash
python main.py
```

### File Selection with @ Mentions

You can quickly reference files in your workspace using the `@` symbol followed by the filename:

```
read @module.py @config.json
```

The input box provides autocomplete suggestions as you type `@` followed by characters, making it easy to select files without typing full paths. Directory-style browsing is supported: selecting a folder appends `/` and shows its contents. The agent will automatically read the referenced files and can work with their contents.

### Keyboard Shortcuts

| Shortcut   | Action                                                      |
|------------|-------------------------------------------------------------|
| `ESC`      | Cancel the currently running agent completion (if one is in progress) |
| `Ctrl+Q`   | Toggle permission mode (auto / read-only)                   |
| `Ctrl+T`   | Toggle mode (normal / thinking)                             |
| `Ctrl+E`   | Exit application                                            |

### Slash Commands

| Command | Description |
|---------|-------------|
| `/clear` | Clear the conversation |
| `/help` | Show available commands |
| `/new` | Start a new chat session on the server |
| `/settings` | Display current settings |
| `/model` | Cycle active model (qwen3.8-max -> qwen3.7-max -> qwen3.7-plus) or set with `/model <name>` |
| `/quit` | Exit the application |
| `/chats` | List all chats |
| `/change_chat <id\|number>` | Change to a different chat (use number or ID) |
| `/permission` | Toggle permission mode between auto and read-only |
| `/change_token <token>` | Update authentication token and recreate client |
| `/me` | Display current user info (id, name, email) |
| `/update_system_prompt` | Update system prompt from `system_qwen.md` |
| `/remove_chat <id\|number>` | Remove a specific chat by ID or index |
| `/remove_chats` | Remove all chats except the current one |
| `/mode` | Toggle mode between normal and thinking |
| `/download_history` | Download current chat messages to `[chat_id]_messages.json` |
| `/download_all_chats` | Download all chats with full history to `all_chats.json` |
| `/current_chat` | Display current chat ID, parent message ID, and title |
| `/upload_chat <path>` | Upload a chat from a JSON file (e.g., `/upload_chat path/to/file.json`) |
| `/attach <path>` | Attach an image to the next message (e.g., `/attach path/to/image.png`) |
| `/attachments` | List currently pending image attachments |
| `/clear_attachments` | Remove all pending image attachments |

### Available Tools

The agent can invoke the following tools during conversations:

- `current_path` – Get current workspace path
- `list_directory` – List directory contents
- `glob` – Find files matching patterns
- `grep_search` – Search file contents with regex
- `read_file` / `write_file` / `replace` – File operations
- `run_shell_command` – Execute shell commands (foreground or background with streaming output)
- `list_background_processes` / `read_background_output` / `kill_process` – Background process management (streaming partial output while running, kill long-running processes)
- `file_upload` – Upload generated content as a file via OSS/STS and return a file object
- `google_web_search` / `web_fetch` – Web search and content fetching
- `enter_plan_mode` – Switch to read-only planning mode
- `ask_user` / `user_response` – Interactive user prompts
- `file_upload` – Upload content as a file to OSS via STS tokens
- Image upload via OSS/STS pipeline for vision attachments

Tool limits: `run_shell_command` defaults to a 1800-second timeout when none is specified (supports `background: true` for async execution; timeout is ignored for background processes), `web_fetch` truncates responses to 10,000 characters, and `grep_search` returns at most 500 matches.

### Permission Modes

- **Auto** (default): All tools execute without confirmation.
- **Read-only**: Only read-only tools (`current_path`, `list_directory`, `read_file`, `enter_plan_mode`) run automatically. Write/execute tools prompt for permission with three options:
  - **Allow once**: Execute this single invocation.
  - **Allow for session**: Add the tool to the session allow-list.
  - **Deny**: Block execution and report denial to the agent.

Toggle with `Ctrl+Q` or `/permission`.

## Building

A PyInstaller spec file (`QwenAgent.spec`) is included for building a standalone executable:

```bash
pyinstaller QwenAgent.spec
```

The resulting executable will be named `QwenAgent` and includes `system_qwen.md` as bundled data. Config and logs are stored relative to the executable location when running as a bundle.

## Security

- All file and shell tool operations are validated against the workspace root using `os.path.commonpath` to prevent path traversal attacks.
- Sensitive files (`cookies.json`, `cert.pem`, logs) are excluded from version control via `.gitignore`.
- Tool permission system allows users to approve, deny, or auto-approve tool executions per-session.
- Shell commands fall back to PowerShell on Windows when the command is not found as a direct executable.

## Architecture Notes

- **Async Agent Loop**: The agent runs as an `asyncio.Task` with a threaded stream worker to keep the Textual event loop unblocked.
- **Incremental JSON Parsing**: Streamed agent responses are parsed incrementally to emit status, actions, and final results as soon as they are complete, without waiting for the full response. The parser tracks brace depth, string state, and escape sequences character-by-character.
- **Structured Logging**: Tool invocations are logged to both console and `logs/tool_calls.log` in JSON-lines format for post-hoc analysis. Per-chat stream logs are stored in `logs/{chat_id}/` directories.
- **State Management**: `AppState` tracks model, workspace, branch, and settings independently from the agent lifecycle. Git branch detection supports both `git` CLI and direct `.git/HEAD` parsing with detached HEAD resolution.
- **Multi-Token Rotation**: `configData.py` exposes helper functions (`get_active_token`, `remove_first_token`, `get_token_count`, `build_cookies_with_active_token`) to manage a rotating list of JWT tokens. The `QwenClient` selects the first token on instantiation.
- **Automatic Rate-Limit Recovery**: On `RateLimited` errors, the agent wrapper automatically migrates chat history to the next token and resumes the session — no user intervention required.
- **Stream Resilience**: The parser implements a `keep_alive` watchdog (5 consecutive signals triggers timeout recovery), handles `quota_limit` with automatic retry after 5 seconds, and recovers from `internal_error` and `invalid_input` by rolling back to the previous parent message.
- **Background Process Management**: Shell commands can run in background threads with thread-safe state tracking (`threading.Lock`). Output is streamed line-by-line into a shared buffer as it is produced, allowing `read_background_output` to return partial results while the process is still running. Completed processes are automatically cleaned up after their output is read, and their threads are joined with all resources (pipes, process handles) properly released.
- **Performance Optimizations**: Cached workspace path resolution, compiled regex patterns for grep (LRU-style cache with 32-entry cap), cached `shutil.which` lookups, and module-level HTML parser class to avoid repeated allocations.
- **Plan Mode**: When plan mode is enabled via `enter_plan_mode`, a reminder prefix is prepended to all prompts instructing the agent to focus on research and analysis without write operations until plan mode is exited.

## License

This project is provided as-is. See individual dependency licenses for terms.
