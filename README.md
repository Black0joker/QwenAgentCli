# QwenAgent

> **it's useless but i made it**

QwenAgent is a terminal-based UI application for interacting with the Qwen AI chat API. Built with [Textual](https://github.com/Textualize/textual), it provides an autonomous software engineering agent interface directly in your terminal, supporting streaming responses, tool execution, chat management, permission controls, and dual operating modes.

![QwenAgent Screenshot](images/Screenshot%202026-09-20%20221552.png)

## Features

- **Terminal UI**: Rich terminal interface powered by Textual with custom widgets (header, footer, conversation view, input box, status bar, suggestions, tool permission dialog, gradient logo).
- **Qwen Chat API Integration**: Communicates with `chat.qwen.ai` API v2 for chat completions, session management, user settings, and personalization.
- **Dual Operating Modes**: Toggle between `normal` (fast) and `thinking` (deep reasoning with summaries, default) modes via `/mode` or `Ctrl+T`.
- **Streaming Responses**: Real-time streaming of AI responses with thinking summaries, reasoning indicators, token usage tracking, and incremental JSON parsing.
- **Live Reasoning**: The model's top-level `reasoning` string is streamed into the conversation character-by-character as a dim, italic `▸ Reasoning` block before the action cards, so you can see why it is about to call a tool. Toggle it with `/reasoning on|off` (session-scoped, on by default). Stored reasoning is replayed the same way when you switch chats with `/chats` or `/change_chat`.
- **Tool Execution**: Built-in tool system supporting file operations, safe layered file editing, file upload (OSS/STS), shell commands, Python code interpretation, web search (DuckDuckGo fallback), glob/grep search, background processes, plan mode, and more.
- **Live Tool Activity**: The moment the model names a tool — before its arguments have even finished streaming — a transient line appears in the conversation ("Reading file app/app.py…", "Calling stitch…"). It is removed as soon as the tool returns, leaving only the result.
- **Safety-First Replace Engine**: The `replace` tool is backed by a 7-layer matching engine (`edit_file.py`) that tries exact match first, then progressively normalized matches (line endings, indentation, whitespace, operator spacing), with fuzzy matches returned only as candidates for inspection — never auto-applied. Edits are written atomically via temp-file + rename, preserve original line endings, re-indent replacement code to match the target location, and return structured results with match type, confidence, diff preview, and line numbers.
- **Permission System**: Toggle between auto and read-only permission modes for tool execution with interactive approval prompts (allow once / allow session / deny).
- **Chat Management**: Create, list, switch, delete individual chats, and bulk-remove all chats via `/remove_chats` (resets to a fresh chat).
- **In-App Account Registration**: Create fresh Qwen accounts without leaving the app via `/register_account`. The pipeline (`app/agent/qwen_account_creator.py`) generates a temporary mail.tm inbox, registers the account (solving the WAF slider captcha through a local HTTP server and your browser), polls the inbox for the activation email, activates the account, and automatically appends the new token to `cookies.json`.
- **Token Management**: Inspect and grow the token rotation pool at runtime — `/tokens` shows each token's expiry and whether it is renewable, `/add_token <access> [refresh]` appends a pair, and `/refresh_token` renews the active access token from its refresh token.
- **Tokenless Startup**: The app boots even with no cookies configured. Commands that call the Qwen API are guarded, and a warning suggests `/register_account` or `/add_token` to get started.
- **Command System**: Slash commands for quick actions (`/help`, `/model`, `/chats`, `/permission`, `/mode`, `/me`, etc.).
- **System Prompt Customization**: Update the agent's system prompt via `/update_system_prompt 1|2` (`1=software_engineer → system_software_engineer.md`, `2=cyber_security → system_cyber_security.md`). The choice is remembered and reused on token rotation / new accounts.
- **Background Process Support**: Run long-running shell commands in the background with streaming output — partial results are available via `read_background_output` while the process is still running. Background processes run without a timeout and can be terminated via `kill_process`. A separate watchdog timer ensures processes are killed even if they produce no output. Completed processes are automatically cleaned up after their output is read, and threads are properly released.
- **Image Attachments**: Upload images via `/attach` and queue them for inclusion with the next prompt, enabling vision-based interactions with the agent (uploaded through the Qwen OSS file pipeline).
- **File Mentions**: Use `@` followed by a filename in the input box to quickly reference and select files from your workspace, with directory-style browsing (selecting a folder appends `/` to navigate into it; hidden entries and `__pycache__` are skipped). The agent can then read and work with these files directly (e.g., `read @module.py @config.json`).
- **Agent Cancellation**: Press `ESC` during a running completion to immediately stop the server-side stream, cancel the agent task, and reset the UI. A cancellation notice is written to the conversation and a transient "Canceling....." status is shown while the request is being stopped.
- **Manual Browser Captcha Solving**: When the Qwen API responds with a security challenge instead of a stream, the agent detects it and opens a **visible** Microsoft Edge window (Chrome as fallback) logged into `chat.qwen.ai` (session cookies injected), so you can solve the AWSC captcha inline — the standalone punish URL rejects even correct manual solves, so the challenge is always solved on the real app page. It captures the resulting `x5sec` token, applies it to the session, and transparently retries the prompt. Friendly step-by-step progress is shown in the conversation while it works.
- **Resilient Streaming**: Automatic detection and recovery from stream timeouts (`keep_alive` watchdog: warning after 5 signals, timeout recovery after 10), quota limits, and transient server errors — the wrapper stops the server-side completion, rolls back to the previous parent message, and retries. Daily model limits trigger an automatic step-down to the next lower model (notice shown, footer updated) so the run keeps going without user action.
- **Dynamic Terminal Title**: The terminal window/tab title updates live with the current status (e.g., `QwenAgent - Thinking...`) on Windows.
- **Path Traversal Protection**: Security validation prevents tool operations outside the workspace directory using a fast prefix check backed by `os.path.commonpath`.
- **Syntax Highlighting**: VSCode Dark+ themed code display using Pygments and Rich.
- **Async Architecture**: Agent runs as asyncio tasks with threaded stream workers to keep the UI responsive. Network-bound operations (chat creation, chat switching, completion cancellation, history download, etc.) are offloaded to background threads to keep the UI responsive.
- **Status Bar**: Live status indicator with animated spinner, elapsed-seconds timer, and a comma-formatted token counter (e.g., `· 179,882 tokens`).
- **Rich Tool Feedback**: The conversation view shows per-tool execution indicators (✓/✗), file read ranges with truncation notes, and inline diff previews for `replace` edits (color-coded additions/removals).
- **PyInstaller Bundling**: Build standalone executables via `builder.py` (auto-installs deps, selects the right spec per OS, and builds with `--noconfirm --clean`). The system prompt files (`system_software_engineer.md`, `system_cyber_security.md`) must be placed in the same directory as the executable.

## Project Structure

```
QwenAgentCli/
├── main.py                 # Application entry point
├── README.md               # Project documentation
├── system_software_engineer.md  # System prompt: software engineer persona
├── system_cyber_security.md     # System prompt: cyber security persona
├── QwenAgent.spec          # PyInstaller spec for Windows builds
├── QwenAgent_linux.spec    # PyInstaller spec for Linux builds
├── builder.py              # Automated build script (installs deps + builds)
├── requirements.txt        # Python dependencies
├── file.py                 # Scratch/development artifact (agent action log)
├── cert.pem                # SSL certificate (optional, e.g. Charles Proxy; gitignored)
├── images/                 # Image assets (app icon, screenshots)
├── .gitignore              # Git ignore rules
├── .github/
│   └── workflows/          # GitHub Actions workflows (currently empty)
├── build/                  # PyInstaller build output (gitignored)
├── dist/                   # PyInstaller distribution output (gitignored)
├── config/
│   ├── cookies.json        # Authentication tokens (gitignored)
│   ├── cookies.example.json # Template for cookies.json (committed)
│   ├── mcp.json            # MCP server definitions (gitignored; may hold API keys)
│   └── mcp.example.json    # Template for mcp.json (committed)
├── logs/                   # Stream and tool call logs (gitignored)
│   ├── agent.log           # General agent log
│   ├── tool_calls.log      # Structured tool invocation log (JSON lines)
│   └── {chat_id}/          # Per-chat stream logs (grouped by chat_id)
└── app/
    ├── __init__.py
    ├── app.py              # MainApp shell (lifecycle, input, command dispatch)
    ├── agent_callbacks.py  # Agent→UI callbacks (streaming, tool cards, questions)
    ├── agent_wrapper.py    # Agent wrapper bridging UI and client (async)
    ├── command_defs.py     # Slash command definitions and available models
    ├── agent/
    │   ├── module.py       # Backward-compat facade re-exporting the agent core below
    │   ├── _base.py        # Filesystem base paths (source vs frozen executable)
    │   ├── workspace.py    # Workspace root, cached path resolution, path jail
    │   ├── plan_mode.py    # User-owned plan-mode flag
    │   ├── processes.py    # Shell execution + background-process lifecycle
    │   ├── code_interpreter.py  # code_interpreter tool
    │   ├── qwen_client.py  # QwenClient (API v2 client)
    │   ├── system_prompt.py # System prompt resolution + MCP catalog composition
    │   ├── tool_catalog.py # EXPECTED_TOOLS and shared tool constants
    │   ├── tools/
    │   │   ├── dispatch.py    # execute_tool: path jail + routing
    │   │   ├── filesystem.py  # read/write/list/glob/grep/current_path handlers
    │   │   ├── edit.py        # replace handler (delegates to edit_file.py)
    │   │   ├── web.py         # google_web_search / web_fetch handlers
    │   │   └── upload.py      # OSS/STS file upload pipeline
    │   ├── configData.py   # Headers, cookie load/save, multi-token rotation
    │   ├── edit_file.py    # 7-layer safety-first replace/edit engine
    │   ├── logger.py       # Logging utilities (console + file + structured)
    │   ├── parser.py       # Incremental JSON stream parser
    │   ├── mcp_client.py   # MCP server manager (stdio/http/sse)
    │   ├── captcha_solver.py  # Manual browser captcha solving (visible Edge window, Chrome fallback)
    │   └── qwen_account_creator.py  # End-to-end Qwen account creation (temp email + signup + activation)
    ├── widgets/
    │   ├── __init__.py
    │   ├── conversation.py # Conversation display view
    │   ├── footer.py       # Footer bar (workspace, branch, model, mode, permission)
    │   ├── header.py       # Header widget
    │   ├── input_box.py    # Input box with @ mentions and suggestions
    │   ├── logo.py         # Gradient ASCII logo display
    │   ├── questions.py    # Interactive multi-question widget
    │   ├── status.py       # Status bar with timer and token count
    │   ├── suggestions.py  # Command/file suggestion list
    │   └── tool_permission.py # Tool permission dialog widget
    ├── screens/
    │   ├── __init__.py
    │   └── chats.py        # Chat selector modal screen (/chats)
    ├── commands/
    │   ├── __init__.py
    │   ├── chat.py         # Chat management command handlers (mixin)
    │   ├── tokens.py       # Token/account command handlers (mixin)
    │   └── misc.py         # me/mode/plan/attach/mcp/prompt handlers (mixin)
    ├── state/
    │   ├── __init__.py
    │   └── app_state.py    # Application state management (model, workspace, branch)
    └── utils/
        ├── chat_history.py # Stored-history replay/format helpers
        ├── markup.py       # Rich markup allowlist for model answers
        ├── mentions.py     # @-mention file reading + prompt augmentation
        └── syntax_highlighter.py  # VSCode-themed syntax highlighting
```

## Requirements

- Python 3.10+
- [Textual](https://github.com/Textualize/textual)
- [Requests](https://github.com/psf/requests)
- [Rich](https://github.com/Textualize/rich) (installed with Textual; used for rendering and markup)
- [Pygments](https://pygments.org/) (for syntax highlighting)
- [Selenium](https://www.selenium.dev/) (needed for manual captcha solving in a visible browser, requires Microsoft Edge or Chrome/Chromedriver)

Install dependencies:

```bash
pip install -r requirements.txt
```

## Getting Started

This section walks you through running QwenAgent from source, compiling it into a standalone executable, and setting up the correct file layout after compilation.

### Running from Source

1. **Clone or download** the project.
2. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
3. **Configure authentication** (optional for first launch — the app boots without tokens):
   - Copy the template: `cp config/cookies.example.json config/cookies.json` (or create the `config/` directory if it doesn't exist).
   - Add your token(s) to `config/cookies.json` (see [Configuration](#configuration)), or use `/register_account` / `/add_token` inside the app.
   - `config/cookies.json` and `config/mcp.json` are gitignored; only the `*.example.json` templates are committed.
4. **Run the application:**
   ```bash
   python main.py
   ```
   The terminal UI will launch. Type a message or use slash commands (`/help` for a list) to interact with the agent.

### Building the Executable (Recommended: `builder.py`)

The easiest way to build a standalone executable is with the included `builder.py` script. It handles everything automatically:

```bash
python builder.py
```

The script will:
1. Detect your OS and select the correct spec file (`QwenAgent.spec` for Windows, `QwenAgent_linux.spec` for Linux).
2. Install all dependencies from `requirements.txt`.
3. Install PyInstaller if it's not already present.
4. Check for an existing build in `dist/` and ask before overwriting.
5. Build the executable with `--noconfirm --clean`.

**Output:** The compiled executable is placed in the `dist/` directory:
- **Windows:** `dist/QwenAgent/QwenAgent.exe`
- **Linux:** `dist/QwenAgent`

> **Important:** `system_software_engineer.md` and `system_cyber_security.md` are **not** embedded in the executable. You **must** place them in the same directory as the executable for the agent to load the system prompt.

#### Manual Build (Alternative)

If you prefer to build manually:

```bash
pip install pyinstaller
pyinstaller QwenAgent.spec --noconfirm --clean        # Windows
pyinstaller QwenAgent_linux.spec --noconfirm --clean  # Linux
```

### Post-Compilation: Where to Put the Files

After compilation, the executable resolves its config and log paths **relative to its own location**. Set up the following directory structure next to the executable:

```
<installation-folder>/
├── QwenAgent.exe          # (or QwenAgent on Linux/macOS) — from dist/
├── system_software_engineer.md  # System prompt — MUST be in the same directory as the executable
├── system_cyber_security.md     # System prompt — MUST be in the same directory as the executable
├── config/
│   ├── cookies.json       # Authentication tokens (created automatically on first run if missing)
│   └── mcp.json           # Optional: MCP servers (see config/mcp.example.json)
└── logs/                  # Created automatically at runtime
    ├── agent.log
    ├── tool_calls.log
    └── <chat_id>/         # Per-chat stream logs
```

**Steps:**

1. Copy `dist/QwenAgent.exe` (or `dist/QwenAgent`) **and** `system_software_engineer.md` + `system_cyber_security.md` to your desired installation folder. The system prompt files must reside in the same directory as the executable.
2. Create a `config/` subfolder next to the executable.
3. Place your `cookies.json` inside `config/`. If you skip this step, the app will create an empty one on first launch and prompt you to register or add a token.
4. Run the executable. The `logs/` directory is created automatically.

> **Note:** You do **not** need to copy `app/`, `main.py`, or any Python source files — everything is embedded in the single executable. However, you **must** place the system prompt files in the same directory as the executable. Additionally, `config/cookies.json` needs to be placed manually (or created via in-app commands).

> **Workspace:** When you run the executable, the agent's workspace (the directory it can read/write files in) defaults to the current working directory. `cd` into your project folder before launching, or the agent will operate on the folder containing the executable.

## Configuration

### Authentication

The application authenticates with Qwen chat cookies stored in `config/cookies.json`. If the file is missing or empty, the app still boots and suggests creating an account with `/register_account` or adding a token with `/add_token`. Start from the committed template:

```bash
cp config/cookies.example.json config/cookies.json
```

`config/cookies.json` is gitignored, so your real tokens are never committed. It is a JSON **array of accounts**: the first entry is active, and the rest are rotation fallbacks for **multi-account rotation** (automatic failover on rate limits). Each account carries its own access token, refresh token, and captcha cookie:

```json
[
  {
    "access_token": "your-first-access-token",
    "refresh_token": "your-first-refresh-token",
    "x5sec": ""
  },
  {
    "access_token": "your-second-access-token",
    "refresh_token": "your-second-refresh-token",
    "x5sec": ""
  }
]
```

- The **first entry** is the active account. `access_token` is sent as `Authorization: Bearer`, `refresh_token` renews it, and `x5sec` is the solved slider-captcha cookie for that account (filled in automatically; leave it empty).
- Because `x5sec` is stored per account, a captcha solved once is reused on the next launch instead of being re-solved, and it stays with the account when rotation promotes the next one.
- When the access token expires (checked locally against the JWT `exp` claim, with a 60-second safety margin), the client calls `GET https://auth.qwen.ai/api/v2/auths/refresh` with the account's refresh token, stores the returned access **and** refresh tokens in place, and retries the request. A `401` from any endpoint triggers the same renewal and one retry, so an expired token never surfaces as a hard failure mid-task. Concurrent callers serialize on a lock, so a burst of requests causes exactly one refresh.
- When a `RateLimited` response is received, the application automatically:
  1. Downloads all chats from the rate-limited account via `/api/v2/chats/all`.
  2. Removes the rate-limited account from `cookies.json` (the next entry becomes active).
  3. Recreates the client with the new active account.
  4. Uploads the downloaded chats to the new account (in-memory, no filesystem I/O).
  5. Re-applies the remembered system prompt choice (`system_software_engineer.md` / `system_cyber_security.md`) and user settings on the new account.
  6. Fetches chats on the new account, selects the migrated chat corresponding to the previous session, and resumes with its parent message ID.
  7. Retries the last prompt on the new account.

Older layouts are still read and migrated automatically on the next save: the flat `{"tokens": [...], "refresh_tokens": [...], "x5sec": ...}` object and the scalar `{"token": "...", "refresh_token": "..."}` pair.

You can manage tokens at runtime:

- `/change_token <access_token> [refresh_token]` — replace the active token (and optionally its refresh token) and recreate the client.
- `/add_token <access_token> [refresh_token]` — append a token pair to the rotation list. Without a refresh token the entry cannot be renewed once it expires.
- `/refresh_token` — renew the active access token from its stored refresh token right now.
- `/tokens` — show the token count plus each slot's expiry and whether it is renewable.

### System Prompt

Edit `system_software_engineer.md` or `system_cyber_security.md` to customize the agent's behavior, then apply it with `/update_system_prompt 1|2`. The files must be located in the same directory as the executable (or the project root when running from source). This updates both the personalization instruction and disables built-in server-side tools to avoid conflicts.

### Image Attachments

Image attachments are uploaded through the Qwen OSS file pipeline (`QwenClient.upload_image`, filetype=`image`) and queued for the next prompt as vision attachments.

### Model Selection

The default model is `qwen4-max`. Change it at runtime with:

```
/model qwen4-max
/model qwen3.8-max
/model qwen3.7-max
/model qwen3.7-plus
```

Calling `/model` without arguments cycles through the available models in order (`qwen4-max` -> `qwen3.8-max` -> `qwen3.7-max` -> `qwen3.7-plus`).

If the active model hits its **daily limit**, the app does not stop: it automatically falls back to the next lower model in the list, posts a notice in the conversation (with that model's reset time), updates the footer, and resends the same prompt so the run continues uninterrupted. The fallback stays active for the rest of the session; when `qwen3.7-plus` is also spent there is no lower model left, so the run stops with the server's message and a reset hint.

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
| `Enter`    | Send message (or select suggestion when list is visible)    |
| `Tab`      | Toggle plan mode (Plan ↔ Build), unless suggestions are visible (then selects) |
| `Ctrl+J`   | Insert a new line in the input box                          |
| `Ctrl+A`   | Select all text in the input box                            |

### Slash Commands

| Command | Description |
|---------|-------------|
| `/clear` | Clear the conversation |
| `/help` | Show available commands |
| `/new` | Start a new chat session on the server |
| `/settings` | Display current settings |
| `/model` | Cycle active model (qwen4-max -> qwen3.8-max -> qwen3.7-max -> qwen3.7-plus) or set with `/model <name>` |
| `/quit` | Exit the application |
| `/chats` | Open interactive chat selector (↑/↓ navigate, Enter/click select, Ctrl+D delete, ESC close) |
| `/change_chat <id\|number>` | Change to a different chat (use number or ID) |
| `/permission` | Toggle permission mode between auto and read-only |
| `/change_token <access> [refresh]` | Update the active token (and optionally its refresh token) and recreate client |
| `/me` | Display current user info (id, name, email) |
| `/update_system_prompt 1\|2` | Update system prompt (`1=software_engineer`, `2=cyber_security`) |
| `/remove_chat <id\|number>` | Remove a specific chat by ID or index |
| `/remove_chats` | Remove all chats (including the current one; a fresh chat starts on next message) |
| `/init` | Analyze workspace and create/refresh QWEN.md project reference |
| `/mcp` | List MCP servers and their tools; `/mcp reload\|start\|stop` manages them |
| `/mode` | Toggle mode between normal and thinking |
| `/reasoning [on\|off]` | Show or hide live model reasoning in the conversation (no argument toggles) |
| `/plan` | Toggle plan mode (read-only research and planning) — same as TAB |
| `/download_history` | Download current chat messages to `[chat_id]_messages.json` |
| `/download_all_chats` | Download all chats with full history to `all_chats.json` |
| `/current_chat` | Display current chat ID, parent message ID, and title |
| `/upload_chat <path>` | Upload a chat from a JSON file (e.g., `/upload_chat path/to/file.json`) |
| `/attach <path>` | Attach an image to the next message (e.g., `/attach path/to/image.png`) — or drag-and-drop / paste a quoted image path into the input box |
| `/attachments` | List currently pending image attachments |
| `/clear_attachments` | Remove all pending image attachments |
| `/tokens` | Show the token count, each token's expiry, and whether it is renewable |
| `/add_token <access> [refresh]` | Append an access token (and optional refresh token) to the tokens list |
| `/refresh_token` | Renew the active access token from its stored refresh token |
| `/register_account` | Create a new Qwen account (temp email + signup + activation) |

### Available Tools

The agent can invoke the following tools during conversations:

- `current_path` – Get current workspace path
- `list_directory` – List directory contents
- `glob` – Find files matching patterns (also aliased as `search_file`)
- `grep_search` – Search file contents with regex (supports searching a single file directly)
- `read_file` / `write_file` / `replace` – File operations (`replace` uses the layered edit engine)
- `run_shell_command` – Execute shell commands (foreground or background with streaming output)
- `code_interpreter` – Execute Python code directly via `python -c` (default 60s timeout)
- `list_background_processes` / `read_background_output` / `kill_process` – Background process management (streaming partial output while running, kill long-running processes)
- `google_web_search` / `web_fetch` – Web search (DuckDuckGo fallback) and content fetching
- `todos` – Wrapper-managed sequential task list (statuses pending/in_progress/completed, verification evidence required per completed item)
- `ask_questions` / `user_response` – Interactive user prompts (`ask_questions` is a last-resort channel used only when the agent is genuinely blocked — it carries 1+ questions with preset options plus free-text answers, rendered as an arrow-key navigable list)

Tool limits:
- `run_shell_command` defaults to a 1800-second timeout when none is specified (supports `background: true` for async execution; timeout is ignored for background processes).
- `web_fetch` returns the response body untruncated (30s timeout); prefer specific doc pages and keep queries narrow.
- `grep_search` returns at most 500 matches.
- `read_file` results are capped at ~100 KB single-pass; when exceeded, content stops early with `truncated: true` (request the next range from `end_line+1`).
- Tool results are sent back inline (no automatic file-upload trimming); keep queries narrow.

### MCP Servers

The agent can also use tools exposed by [Model Context Protocol](https://modelcontextprotocol.io) servers. Copy `config/mcp.example.json` to `config/mcp.json` (gitignored) and declare your servers. Both this project's shape (`"servers"`) and the OpenCode/Claude shape (`"mcp"` with `"type": "remote"|"local"`) are accepted:

When an MCP tool runs, its card shows the identifying arguments inline and offers two click-to-expand sections underneath: **arguments** (exactly what was sent to the server) and **response** (what came back). Both are collapsed by default and capped for display only — the values the model receives are never truncated.

```json
{
  "servers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "."],
      "read_only_tools": ["read_file", "list_directory"]
    },
    "remote": {
      "transport": "http",
      "url": "https://example.com/mcp",
      "headers": {"Authorization": "Bearer ..."}
    }
  }
}
```

- **Transports**: `stdio` (any `command`; `npx`/`uvx` batch shims are resolved automatically on Windows), `http` (streamable HTTP), and `sse` (legacy). Set `transport` explicitly only when a `url` should not default to `http`.
- **Namespacing**: tools appear as `mcp__<server>__<tool>` and are dispatched without touching the built-in workspace path jail — each server enforces its own scope, so keep filesystem roots pointed at your workspace.
- **Prompt injection**: connected tools are baked into the **system prompt** (`compose_system_prompt`), not sent with every message. Each tool line lists every argument as `name: type (hint | allowed|values)`, because types alone lose the format rules that servers enforce (e.g. Stitch's `projectId` must omit the `projects/` prefix). The prompt is re-uploaded only when the tool set actually changes, and a change requested mid-run is deferred until the run finishes so the catalog never shifts under the model.
- **Permissions**: MCP tools are never pre-allowed. Read-only mode runs only tools listed in `read_only_tools` or flagged `readOnlyHint` by the server; everything else prompts. "Allow for session" remembers the whole server.
- **Logs**: server stderr is drained to `logs/mcp/<server>.log` (an undrained pipe would deadlock the server).
- Manage at runtime with `/mcp` (status), `/mcp reload`, `/mcp stop`.

### Permission Modes

- **Auto** (default): All tools execute without confirmation.
- **Read-only**: Only read-only tools (`current_path`, `list_directory`, `read_file`) run automatically. Write/execute tools prompt for permission with three options:
  - **Allow once**: Execute this single invocation.
  - **Allow for session**: Add the tool to the session allow-list.
  - **Deny**: Block execution and report denial to the agent.

Toggle with `Ctrl+Q` or `/permission`.

## Building

Use the included `builder.py` script for a fully automated build:

```bash
python builder.py
```

The script installs dependencies from `requirements.txt`, ensures PyInstaller is available, selects the correct `.spec` file for your OS (`QwenAgent.spec` on Windows, `QwenAgent_linux.spec` on Linux), prompts before overwriting an existing build, and runs PyInstaller with `--noconfirm --clean`.

The resulting executable will be named `QwenAgent`. Config and logs are stored relative to the executable location when running as a bundle. **The system prompt files (`system_software_engineer.md`, `system_cyber_security.md`) must be placed in the same directory as the executable** — they are loaded from disk at runtime, not embedded in the binary.

## Security

- All file and shell tool operations are validated against the workspace root using `os.path.commonpath` to prevent path traversal attacks.
- Sensitive files (`config/cookies.json`, `config/mcp.json`, `cert.pem`, logs) are excluded from version control via `.gitignore`; only the `*.example.json` templates are committed. Note that ignoring a file does nothing while git still tracks it, so `cookies.json` was removed from the index with `git rm --cached` — the local file is untouched.
- Tool permission system allows users to approve, deny, or auto-approve tool executions per-session.
- Shell commands fall back to PowerShell on Windows when the command is not found as a direct executable.
- The replace/edit engine never auto-applies fuzzy matches; ambiguous matches are rejected with structured errors, and all writes are atomic.

## Architecture Notes

- **Async Agent Loop**: The agent runs as an `asyncio.Task` with a threaded stream worker to keep the Textual event loop unblocked.
- **Incremental JSON Parsing**: Streamed agent responses are parsed incrementally to emit status, actions, and final results as soon as they are complete, without waiting for the full response. The parser tracks brace depth, string state, and escape sequences character-by-character. Individual action objects are yielded as soon as each one is fully received.
- **Layered Edit Engine**: `edit_file.py` implements a 7-layer safety-first matching strategy for the `replace` tool: exact match (1.0) → line-ending normalized (0.98) → indentation normalized (0.95) → whitespace normalized (0.92) → operator-spacing normalized (0.90) → structural/language-aware (0.88, extension point) → fuzzy candidate discovery (never auto-edits). All layers reject ambiguous matches. Edits use atomic writes (temp file + rename), preserve original line endings, re-indent replacement code to the target location, and support dry-run mode and pluggable validation.
- **Structured Logging**: Tool invocations are logged to both console and `logs/tool_calls.log` in JSON-lines format for post-hoc analysis. Per-chat stream logs are stored in `logs/{chat_id}/` directories.
- **State Management**: `AppState` tracks model, workspace, branch, and settings independently from the agent lifecycle. Git branch detection supports both `git` CLI and direct `.git/HEAD` parsing with detached HEAD resolution.
- **Multi-Token Rotation**: `configData.py` exposes helper functions (`get_active_token`, `get_active_refresh_token`, `remove_first_token`, `get_token_count`, `add_token`, `build_cookies_with_active_token`, `ensure_valid_access_token`, `refresh_access_token`) to manage a rotating list of JWT tokens plus their paired refresh tokens. The `QwenClient` selects the first token on instantiation and renews it from the refresh token when it expires (or on `401`), persisting both new tokens in place. Cookies are never cached at module level to ensure rotation is always reflected.
- **Automatic Rate-Limit Recovery**: On `RateLimited` errors, the agent wrapper automatically migrates chat history to the next token, re-applies the system prompt and settings, and resumes the session — no user intervention required.
- **Stream Resilience**: The parser implements a `keep_alive` watchdog (warning after 5 consecutive signals, timeout recovery after 10), handles `quota_limit` with automatic retry after 5 seconds, and recovers from `Timeout`, `internal_error`, and `invalid_input` by rolling back to the previous parent message and retrying.
- **Automatic Daily-Limit Model Fallback**: A daily-limit notice (normally a `finished` answer carrying `extra.update_member`) is surfaced by the parser as `limit_reached`. The wrapper then stops the completion, rolls back to the previous parent message, steps down to the next model in `AVAILABLE_MODELS` (`next_fallback_model`), recreates the client, emits `on_model_fallback` (conversation notice + `AppState.model` + footer repaint), and resends the same prompt. Only when the lowest model is also spent does it stop with the server message and reset hint.
- **Live Reasoning Rendering**: The model's reply JSON carries a top-level `reasoning` string before `actions`. The parser streams it as `reasoning_start` / `reasoning_chunk` / `reasoning_end` (escapes decoded) while keeping the complete `reasoning` event as a fallback; the wrapper forwards both and suppresses the duplicate complete value when chunks streamed. The UI mounts a dim, italic `▸ Reasoning` block whose body is a `markup=False` Static (model text is never treated as markup) and finalizes it on end/finish/error/cancel. `/reasoning on|off` is a UI-side session toggle (`AppState.show_reasoning`).
- **Manual Captcha Recovery**: `QwenClient.send_prompt` detects a non-stream JSON response containing a `ret` field and surfaces a captcha error with the punish URL. The wrapper then runs `captcha_solver.solve_captcha` in a background thread: it launches a **visible** Microsoft Edge window (Chrome as fallback), injects the session cookies (JWT `token` cookie included) so the browser is logged into `chat.qwen.ai`, and you solve the captcha **inline on the app page** — the server rejects synthetic/CDP-drawn trajectories on many accounts, and the standalone punish URL rejects even correct manual solves (validation is bound to the browser session that triggered the challenge), so automated solving is not attempted and the app page is the only path. The `x5sec` cookie is extracted by polling CDP `getAllCookies` with page-cookie fallbacks. The token is set on the session and the original prompt is retried, with progress surfaced through a thread-safe `on_captcha_progress` callback. The `x5sec` value is also **persisted to `config/cookies.json`** and re-applied on client construction, so a new process starts pre-verified instead of solving the slider again. Staleness is handled reactively: an expired cookie simply triggers another challenge, which is solved and overwrites the stored value. A blank solve never overwrites a working cookie.
- **Background Process Management**: Shell commands can run in background threads with thread-safe state tracking (`threading.Lock`). Output is streamed line-by-line into a shared buffer as it is produced, allowing `read_background_output` to return partial results while the process is still running. A separate `threading.Timer` watchdog ensures processes are killed on timeout even if they produce no output. Completed processes are automatically cleaned up after their output is read, and their threads are joined with all resources (pipes, process handles) properly released.
- **File Upload Pipeline**: Generated content can be uploaded to Alibaba Cloud OSS via STS tokens (`app/agent/tools/upload.py` / `upload_file_content`) with OSS V4 HMAC-SHA256 signature computation. Uploaded files can trigger server-side parsing with status polling (`_trigger_file_parse` / `_wait_for_file_parse_status`).
- **Performance Optimizations**: Cached workspace path resolution, compiled regex patterns for grep (LRU-style cache with 32-entry cap), cached `shutil.which` lookups, and module-level HTML parser class to avoid repeated allocations.
- **Plan Mode**: Toggled by you with `TAB` or `/plan` (the model has no tool for it and must never change it). While on, a reminder prefix is prepended to all prompts: the agent researches read-only and presents the plan without writing. `ask_questions` is available in every mode but is a last-resort channel — the agent asks only when genuinely blocked (missing offensive scope/authorization, destructive-command approval, or information tools cannot discover); otherwise it proceeds on the safest assumption and records it in `user_response`. Footer shows `Plan: on/off`.
- **Account Creation Pipeline**: `qwen_account_creator.py` orchestrates account creation in five stages: (1) create and log into a temporary mail.tm inbox (with exponential-backoff retry on HTTP 429), (2) register the Qwen account — if a WAF challenge is detected, its tokens are extracted, the challenge page is served on a local HTTP server (default port 8765) for the user to solve the slider captcha in the browser, and signup is resubmitted with the solved tokens, (3) poll the inbox for the activation email from `qwenlm@service.qwenlm.ai` and extract the activation link, (4) visit the link to activate the account, (5) configure account settings and apply the system prompt via `QwenClient`. Run standalone (`python app/agent/qwen_account_creator.py`), credentials are appended to `created_accounts.json`; run via `/register_account`, the session token is appended to `config/cookies.json` (and the client is recreated automatically if it is the first token).

## License

This project is provided as-is. See individual dependency licenses for terms.
