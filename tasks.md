# QuenAgentCli - Bug Analysis and Task List

## Critical Issues

### 1. Thread Safety Issues
- **File**: `app/agent_wrapper.py`
- **Issue**: Shared state (`self.running`, `self.pending_response`, `self.pending_tool_permission`) accessed from multiple threads without proper synchronization
- **Solution**: Use thread-safe queues or locks for all shared state. Replace `threading.Event()` with proper synchronization primitives.

### 2. Exception Handling in Agent Initialization
- **File**: `app/agent_wrapper.py`, line 51-65
- **Issue**: If `create_chat()` or `send_prompt()` fails during initialization, the code continues and returns `True` even though agent is not properly initialized
- **Solution**: Add proper exception handling and return `False` if any initialization step fails. Log the specific error.

### 3. Hardcoded Model Names
- **File**: `app/agent/module.py`, lines 39, 125
- **Issue**: Model name 'qwen3.7-plus' is hardcoded in multiple places, ignoring `AppState.model`
- **Solution**: Pass model name from `AppState` to `QuenClient` and use it in all API calls.

### 4. Working Directory Issues
- **File**: `app/agent/module.py`, line 22
- **Issue**: `CURRENT_PATH = os.getcwd()` is set at import time and never updated
- **Solution**: Make `CURRENT_PATH` dynamic or pass it as parameter to `execute_tool()`. Update when workspace changes.

### 5. Missing Error Handling in Tool Execution
- **File**: `app/agent/module.py`, `execute_tool()` function
- **Issues**:
  - `read_file`: No handling for FileNotFoundError
  - `write_file`: No handling for PermissionError or encoding errors
  - `list_directory`: No handling for PermissionError
  - `run_command`: Uses `shlex.split(command, posix=False)` which may not work correctly on Windows
  - `run_command`: Falls back to PowerShell without checking if it exists
- **Solution**: Add comprehensive exception handling for each tool. Return structured error messages.

## High Priority Issues

### 6. UI State Synchronization
- **File**: `app/app.py`
- **Issue**: When `/model` command is used, it updates `AppState` but doesn't update the agent's model
- **Solution**: Add method in `AgentWrapper` to update model and call it from command handler.

### 7. Session ID Handling
- **File**: `app/app.py`, line 127
- **Issue**: Displays session_id even if initialization failed and session_id is None
- **Solution**: Check if session_id is valid before displaying. Show appropriate error message.

### 8. Tool Permission Logic
- **File**: `app/agent_wrapper.py`, lines 154-170
- **Issue**: Invalid permission values are treated as 'deny' without logging
- **Solution**: Add validation for permission values. Log warnings for invalid values.

### 9. Chat History Pagination
- **File**: `app/agent/module.py`, line 71
- **Issue**: `fetch_chats()` only fetches page 1, no pagination support
- **Solution**: Implement pagination or fetch all pages. Add parameter for page size.

### 10. Response Timeout Handling
- **File**: `app/agent_wrapper.py`, line 184
- **Issue**: When timeout occurs waiting for user response, agent continues running
- **Solution**: Cancel the agent or return to ready state on timeout. Notify user.

## Medium Priority Issues

### 11. Duplicate Header Display
- **File**: `app/app.py`, line 330
- **Issue**: `_on_tool_permission` displays header twice for non-edit/write tools
- **Solution**: Remove duplicate header display in the else branch.

### 12. Missing Tools in Display Names
- **File**: `app/app.py`, line 277 and `app/agent/logger.py`, line 51
- **Issue**: `display_names` dictionaries don't include all tools (search, ask_user, user_response)
- **Solution**: Add all supported tools to display_names dictionaries.

### 13. Error Log File Handling
- **File**: `app/app.py`, line 463
- **Issue**: Writing to error.log without error handling
- **Solution**: Add try-except block. Use logger instead of direct file write.

### 14. Mode Change Validation
- **File**: `app/app.py`, line 483
- **Issue**: `handle_change_mode_command` doesn't validate if agent is properly initialized
- **Solution**: Add check for `self.agent.client` before toggling mode.

### 15. Default Model Mismatch
- **File**: `app/state/app_state.py`, line 8
- **Issue**: Default model is "gemini-3.1" but app uses "Qwen3.7-Plus"
- **Solution**: Change default to "Qwen3.7-Plus" or make it configurable.

### 16. Logger Path Issues
- **File**: `app/agent/logger.py`, line 10
- **Issue**: `LOG_FILE = Path("logs") / "agent.log"` uses relative path
- **Solution**: Use absolute path or make it configurable. Handle path creation errors.

### 17. Command Validation
- **File**: `app/command_defs.py`
- **Issue**: No validation that command names start with '/'
- **Solution**: Add validation in Command dataclass or when registering commands.

## Low Priority Issues

### 18. Missing Input Validation
- **File**: `app/app.py`
- **Issue**: No validation for user input length or content
- **Solution**: Add input validation before processing. Limit input length.

### 19. No Graceful Shutdown
- **File**: `app/agent_wrapper.py`
- **Issue**: `cancel()` method doesn't properly signal the thread to stop
- **Solution**: Use a cancellation token or event. Wait for thread to finish.

### 20. API Retry Logic
- **File**: `app/agent/module.py`
- **Issue**: No retry logic for failed API calls
- **Solution**: Implement exponential backoff retry for transient failures.

### 21. Rate Limiting
- **File**: `app/agent_wrapper.py`
- **Issue**: No rate limiting for API calls
- **Solution**: Add rate limiter to prevent API abuse.

### 22. Configuration Management
- **File**: `app/agent/configData.py`
- **Issue**: Hardcoded cookies and headers
- **Solution**: Move to environment variables or config file. Add validation.

### 23. Missing Tests
- **Issue**: No test files in the project
- **Solution**: Add unit tests for core functionality. Add integration tests for agent workflow.

### 24. Documentation
- **Issue**: No README or API documentation
- **Solution**: Add README.md with setup instructions. Add docstrings to all public methods.

### 25. Code Organization
- **File**: `app/agent/module.py`
- **Issue**: Single file contains client, parsing, and tool execution
- **Solution**: Split into separate modules: client.py, parser.py, tools.py

## Verification Tasks

### 26. Add Type Hints
- **Files**: All Python files
- **Issue**: Missing type hints in many functions
- **Solution**: Add type hints to all function signatures. Use mypy for validation.

### 27. Add Linting
- **Issue**: No linting configuration
- **Solution**: Add .flake8 or pyproject.toml with linting rules. Fix all linting errors.

### 28. Add Formatting
- **Issue**: Inconsistent code formatting
- **Solution**: Add black or yapf configuration. Format all code.

## Performance Issues

### 29. Blocking Operations in UI Thread
- **File**: `app/app.py`
- **Issue**: Some operations might block UI thread
- **Solution**: Move all blocking operations to background threads. Use async/await where possible.

### 30. Memory Leaks
- **File**: `app/app.py`
- **Issue**: Conversation history grows indefinitely
- **Solution**: Implement conversation history limit. Archive old messages.

## Security Issues

### 31. Credential Exposure
- **File**: `app/agent/configData.py`, `.env`
- **Issue**: Credentials stored in code and .env file
- **Solution**: Use secure credential storage. Add .env to .gitignore. Rotate credentials regularly.

### 32. Command Injection
- **File**: `app/agent/module.py`, `execute_tool()` for run_command
- **Issue**: User commands executed without sanitization
- **Solution**: Validate and sanitize commands. Add whitelist of allowed commands.

### 33. Path Traversal
- **File**: `app/agent/module.py`, file operations
- **Issue**: File paths not validated for path traversal attacks
- **Solution**: Validate all file paths. Ensure they're within workspace directory.

## Completed Analysis
- ✅ Read all project files
- ✅ Identified critical bugs
- ✅ Identified high priority issues
- ✅ Identified medium priority issues
- ✅ Identified low priority issues
- ✅ Identified security concerns
- ✅ Identified performance issues
- ✅ Created comprehensive task list

## Next Steps
1. Start with critical issues (1-5)
2. Move to high priority issues (6-10)
3. Address medium priority issues (11-17)
4. Complete low priority issues (18-25)
5. Add verification tasks (26-28)
6. Address performance issues (29-30)
7. Fix security issues (31-33)
