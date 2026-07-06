# QuenAgentCli

A terminal-based AI assistant built with the Textual framework that provides an interactive chat interface with Qwen AI. The application features a rich terminal UI with command autocompletion, tool execution permissions, and real-time status updates.

## Features

- 🖥️ **Rich Terminal UI**: Built with Textual framework featuring animated status indicators, gradient logo, and responsive layout
- 💬 **Interactive Chat**: Real-time conversation with Qwen AI with streaming responses
- 🛠️ **Tool Execution**: Agent can read files, list directories, edit files, write files, and run commands
- 🔐 **Permission System**: Interactive permission widget allowing granular control over tool execution (allow once, allow session, deny)
- ⚡ **Command Autocomplete**: Slash commands with intelligent suggestions and keyboard navigation
- 📊 **Status Tracking**: Animated spinner with elapsed time counter for long-running operations
- 🔄 **Session Management**: List, switch, and manage chat sessions
- 🎨 **Customizable Models**: Support for different AI models with runtime switching

## Project Structure

```
QuenAgentCli/
├── main.py                    # Application entry point
├── appApi.py                  # FastAPI server for log streaming
├── changePref.py              # Script to update Qwen personalization
├── removeChat.py              # Utility to delete old chats
├── test.py                    # Stream parsing utilities
├── requirements.txt           # Python dependencies
├── pyproject.toml            # Project metadata
├── PROJECT_DESCRIPTION.md    # Detailed project documentation
├── tasks.md                  # Bug analysis and task list
├── README.md                 # This file
│
├── app/                      # Main application package
│   ├── __init__.py
│   ├── app.py                # MainApp class - core UI and logic
│   ├── agent_wrapper.py      # Agent integration layer with threading
│   ├── command_defs.py       # Command definitions (/clear, /help, etc.)
│   ├── commands.py           # Legacy command definitions
│   │
│   ├── agent/                # Agent module
│   │   ├── __init__.py
│   │   ├── module.py         # QuenClient, tool execution, stream parsing
│   │   ├── configData.py     # API credentials (cookies, headers)
│   │   ├── logger.py         # Custom logging with colored output
│   │   ├── system_quen.md    # System prompt for agent
│   │   └── requirements.txt  # Agent-specific dependencies
│   │
│   ├── state/                # State management
│   │   ├── __init__.py
│   │   └── app_state.py      # AppState dataclass
│   │
│   ├── widgets/              # Custom Textual widgets
│   │   ├── __init__.py
│   │   ├── conversation.py   # Chat message display
│   │   ├── input_box.py      # User input with command detection
│   │   ├── header.py         # Status header
│   │   ├── footer.py         # Metadata footer
│   │   ├── status.py         # Animated status bar with timer
│   │   ├── suggestions.py    # Command autocomplete dropdown
│   │   ├── tool_permission.py # Interactive permission selector
│   │   └── logo.py           # Gradient logo widget
│   │
│   ├── commands/             # Future command modules (placeholder)
│   ├── events/               # Custom event handlers (placeholder)
│   ├── layouts/              # Layout definitions (placeholder)
│   ├── screens/              # Full-screen views (placeholder)
│   ├── theme/                # Theming (placeholder)
│   ├── animations/           # Animation utilities (placeholder)
│   └── utils/                # Utility functions
│       └── syntax_highlighter.py
│
├── config/                   # Configuration files (placeholder)
├── assets/                   # Static assets (placeholder)
├── logs/                     # Application logs
│   └── agent.log
└── __pycache__/              # Python cache
```

## Installation

### Prerequisites

- Python 3.8 or higher
- pip package manager

### Setup

1. Clone the repository:
```bash
git clone <repository-url>
cd QuenAgentCli
```

2. Install dependencies:
```bash
pip install -r requirements.txt
```

Or using poetry (if configured):
```bash
poetry install
```

3. Configure API credentials:
   - Edit `app/agent/configData.py` with your Qwen API cookies and headers
   - **Note**: For security, consider moving credentials to environment variables

## Usage

### Running the Application

```bash
python main.py
```

### Available Commands

| Command | Description |
|---------|-------------|
| `/clear` | Clear the conversation history |
| `/help` | Show available commands |
| `/new` | Start a new conversation |
| `/settings` | Display current settings |
| `/model <name>` | Set the active AI model |
| `/quit` | Exit the application |
| `/chats` | List all chat sessions |
| `/change_chat <id>` | Switch to a different chat (use number or ID) |
| `/permission` | Toggle permission mode (auto/read-only) |

### Keyboard Shortcuts

- **Enter**: Send message or select suggestion
- **Tab**: Complete suggestion
- **Up/Down**: Navigate suggestions
- **Escape**: Close suggestions
- **Ctrl+Q**: Toggle permission mode

### Permission Modes

The application supports two permission modes:

1. **Auto Mode**: All tools execute without permission prompts
2. **Read-Only Mode**: Only read operations (read_file, list_directory, current_path) are allowed automatically; write/edit/command operations require explicit permission

When a tool requires permission, you'll see three options:
- **Allow once**: Execute this tool once
- **Allow for this session**: Always allow this tool type during current session
- **Deny**: Block this tool execution

## Architecture

### Core Components

#### MainApp (`app/app.py`)
The central application class that:
- Manages the Textual UI layout and styling
- Handles user input and command parsing
- Coordinates with the AgentWrapper for AI interactions
- Manages application state via AppState

#### AgentWrapper (`app/agent_wrapper.py`)
Bridges the UI and agent logic:
- Runs agent in background thread to prevent UI blocking
- Manages callbacks for UI updates
- Handles tool permission decisions
- Implements thread-safe communication patterns

#### QuenClient (`app/agent/module.py`)
API client for Qwen:
- Creates and manages chat sessions
- Sends prompts and receives streaming responses
- Fetches chat history and manages sessions
- Executes tools (file operations, commands)

#### Stream Parser (`app/agent/module.py`)
Sophisticated state machine that:
- Parses streaming JSON responses incrementally
- Extracts actions, status updates, and thinking titles
- Yields structured events for UI consumption

### State Management

AppState (`app/state/app_state.py`) maintains:
- Current AI model
- Workspace directory
- Git branch
- Custom settings dictionary

### Widget System

Custom Textual widgets provide:
- **ConversationView**: Scrollable chat display with styled messages
- **InputBox**: Smart input with command detection and suggestions
- **StatusBar**: Animated status with elapsed time counter
- **SuggestionsList**: Autocomplete dropdown for commands
- **ToolPermissionWidget**: Interactive permission selector with keyboard navigation
- **Logo**: Gradient branding element

## Development

### Code Organization

The project follows a modular architecture:
- **UI Layer**: Textual widgets and CSS styling
- **Business Logic**: Agent wrapper and command handling
- **Integration Layer**: API client and tool execution
- **State Layer**: Application state management

### Adding New Commands

1. Define command in `app/command_defs.py`:
```python
Command("/mycommand", "Description", requires_arguments=False)
```

2. Add handler in `MainApp.handle_command()` method

### Adding New Tools

1. Define tool schema in `EXPECTED_TOOLS` list in `app/agent/module.py`
2. Implement tool execution in `execute_tool()` function
3. Add display name in `display_names` dictionaries
4. Update permission lists if needed

### Testing

Currently, the project lacks formal tests. To add tests:
1. Create test files in a `tests/` directory
2. Use pytest or unittest framework
3. Test core components: stream parser, tool execution, state management

## Known Issues

See `tasks.md` for comprehensive issue tracking. Key areas needing attention:

### Critical
- Hardcoded API credentials in source code
- Thread safety gaps in shared state access
- Missing error handling in tool execution
- Path traversal protection needs strengthening

### High Priority
- Working directory management is static
- Chat pagination not implemented
- Response timeout handling incomplete
- Model name hardcoded in multiple places

### Security Concerns
- Credentials stored in plaintext
- No command injection protection
- Path traversal validation partial
- No rate limiting on API calls

## Dependencies

- **textual**: Terminal UI framework
- **rich**: Rich text formatting and progress bars
- **pygments**: Syntax highlighting
- **markdown-it-py**: Markdown parsing
- **python-dotenv**: Environment variable loading
- **requests**: HTTP client for API calls
- **fastapi**: Web framework for log streaming (optional)

## License

This project is licensed under the terms specified in `pyproject.toml`.

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Add tests if applicable
5. Submit a pull request

Please address critical security issues before contributing new features.

## Acknowledgments

- Built with [Textual](https://textual.textualize.io/) framework
- Integrates with Qwen AI API
- Inspired by modern CLI design patterns
