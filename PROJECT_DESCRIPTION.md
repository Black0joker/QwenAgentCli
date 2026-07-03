# Terminal UI Project

## Overview

This project is a terminal-based user interface built with the [Textual](https://textual.textualize.io/) framework. It provides an interactive command-line environment with a chat-like interface, supporting custom commands and state management. The application is designed to be extensible and serves as a foundation for building more complex terminal applications.

## Project Structure

The repository is organized as follows:

```
.
├── app/                    # Main application package
│   ├── animations/         # Animation utilities (empty placeholder)
│   ├── commands/           # Command modules (currently empty, future expansion)
│   ├── events/             # Custom event handlers
│   ├── layouts/            # Layout definitions
│   ├── screens/            # Full-screen views (empty placeholder)
│   ├── state/              # Application state management
│   │   └── app_state.py    # Defines AppState class for persistent settings
│   ├── theme/              # Theming and styling (empty placeholder)
│   ├── widgets/            # Custom Textual widgets
│   │   ├── conversation.py # Chat conversation display
│   │   ├── footer.py       # Footer bar with help text
│   │   ├── header.py       # Header bar with title
│   │   ├── input_box.py    # Input field with command detection and suggestion support
│   │   ├── status.py       # Status bar showing current state
│   │   └── suggestions.py  # Dropdown suggestion list for autocompletion
│   ├── app.py              # Main App class extending Textual's App
│   └── __init__.py
├── assets/                 # Static assets (empty placeholder)
├── config/                 # Configuration files (empty placeholder)
├── main.py                 # Entry point of the application
├── pyproject.toml          # Project metadata and build configuration
├── requirements.txt        # Python dependencies
└── test.py                 # Test utilities and placeholders
```

## Core Components

### MainApp (app/app.py)

The `MainApp` class is the heart of the application. It:
- Defines the overall layout using a CSS-like syntax.
- Manages application state via an `AppState` instance.
- Handles user input, command parsing, and suggestion updates.
- Delegates to widgets for rendering and interaction.

### State Management (app/state/app_state.py)

The `AppState` class holds configurable settings such as the current model. It provides methods to get and set these values, enabling persistent preferences across sessions.

### Widgets

- **ConversationView**: Displays the message history in a scrollable area.
- **InputBox**: Accepts user input, detects slash commands, and emits events for text changes, message submission, and suggestion selection.
- **SuggestionsList**: Shows autocomplete suggestions for commands as the user types.
- **StatusBar**: Shows a brief status message (e.g., "Ready", "Thinking...").
- **CustomHeader**: Displays a static header.
- **CustomFooter**: Shows a help footer with key bindings.

### Command System

Commands are prefixed with `/` and are handled in `MainApp.handle_command`. Currently supported commands:

- `/clear` – Clear the conversation history.
- `/help` – Show available commands.
- `/new` – Start a new conversation (clears history).
- `/settings` – Display current settings.
- `/model <model_name>` – Set the active model (e.g., `/model gpt-4`).

The command list is defined in `test.py` and imported where needed.

### Interaction Flow

1. User enters text in the `InputBox`.
2. If the text starts with `/`, suggestions for matching commands appear.
3. On submission, if a command is recognized, it is executed.
4. Otherwise, the message is added to the conversation and a simulated response is generated after a delay.
5. The status bar updates to reflect the current operation.

## Dependencies

The project relies on the following Python packages (from `pyproject.toml` and `requirements.txt`):

- **textual** – The primary framework for building terminal user interfaces.
- **rich** – Provides rich text formatting and progress bars (used internally by Textual).
- **pygments** – Syntax highlighting for code blocks (used for rendering).
- **markdown-it-py** – Markdown parsing and rendering.

## Getting Started

1. Ensure Python 3.8+ is installed.
2. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
   or using poetry (if configured):
   ```bash
   poetry install
   ```
3. Run the application:
   ```bash
   python main.py
   ```

## Development

The project uses setuptools as the build backend. The entry point is `main.py`. For development, you can modify the widgets and state classes as needed. The `test.py` file contains some utility definitions and can be expanded for unit testing.

## Notes

- The `config/` and `assets/` directories are currently placeholders for future configuration files and static resources.
- The `app/commands/` directory is intended for future command modules, allowing commands to be organized into separate files.
- The application currently simulates responses; integration with an actual language model or API would require extending the `simulate_response` method.

## License

This project is licensed under the terms specified in the project metadata (see `pyproject.toml`).
