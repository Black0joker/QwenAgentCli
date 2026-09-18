# AGENTS.md — QwenAgentCli

Textual terminal client for `chat.qwen.ai` API v2. Entry: `main.py` → `app/app.py:MainApp`. No test runner, linter, typechecker, CI, or dependency manifest in repo.

## Run / build / verify

- Deps (no manifest — install manually): `pip install textual requests pygments` (Python 3.10+). `selenium` + Chrome only for captcha solving; `pyinstaller` only for bundling.
- Run: `python main.py`
- Build: `pyinstaller QwenAgent.spec` (`QwenAgent_linux.spec` on Linux) → `dist/`. Ship `system_software_engineer.md` + `system_cyber_security.md` next to the exe — they load from disk, not embedded (`datas=[]` in both specs).
- Verify (no suite; `test.py` is a gitignored live-API scratch script, not a test): `python -m py_compile <touched files>`, plus small mocked `python -c` checks. Never hit the live API in checks. Widget changes: headless Textual Pilot test (`run_test()`) from a scratch script — must set `PYTHONPATH` to the repo root (Python puts the script dir, not CWD, on `sys.path`).

## Architecture (where things live)

- `app/app.py` — `MainApp`, all `/command` handlers (`handle_*`, async `*_async` workers, `_display_*` UI callbacks).
- `app/command_defs.py` — slash-command registry (`COMMANDS`, `AVAILABLE_MODELS`).
- `app/agent_wrapper.py` — `AgentWrapper`: asyncio agent loop bridging client ↔ UI via registered callbacks. Defaults: mode=`thinking`, model=`qwen3.8-max`.
- `app/agent/module.py` — `QwenClient` (API), `execute_tool` (tool dispatch), `SYSTEM_PROMPT_FILES` + `load_system_prompt_by_choice` (single source of truth for prompt resolution).
- `app/agent/configData.py` — cookie/token helpers only. `app/agent/parser.py` — incremental stream parser (array-depth tracked, see below). `app/agent/edit_file.py` — replace engine (fuzzy matches are candidates only, never auto-applied).
- `app/widgets/questions.py` — `QuestionsWidget`: interactive multi-question list (numbered rows, arrows/Enter/digit keys, custom-text row, ESC cancels). Pattern for all interactive widgets.

## Gotchas agents miss

- **Tokens**: `config/cookies.json` holds a `tokens` list; first entry is active. `QwenClient` snapshots the active token at construction via `build_cookies_with_active_token()` — never cache cookies at module level; re-read fresh and recreate the client after any token change. Rate-limit recovery **discards** the first token via `remove_first_token()` (`rotate_first_token` is a deprecated alias for it). `config/cookies.json` is gitignored — never commit it, and mock `load_cookies`/`save_cookies` in verification scripts instead of touching the real file.
- **UI threading**: never block the Textual loop. Network/API calls go through `asyncio.create_task` + `asyncio.to_thread(...)`; agent→UI callbacks via `app.call_later` (from async) / `call_from_thread` (from worker threads). Input box is disabled unless status is `Ready` — use `set_status_with_input` / `_reset_loading_status`.
- **API calls**: new `QwenClient` methods must use `self._request(...)` (it refreshes `X-Request-Id`/`Timezone` per request). Reference: `delete_all_chats()` = `DELETE https://chat.qwen.ai/api/v2/chats/`, returns `{"success":…, "request_id":…, "data": {"status":…}}`.
- **Slash commands**: adding one needs all three — entry in `command_defs.COMMANDS`, branch in `MainApp.handle_command`, `handle_*` method — plus adding to `TOKEN_REQUIRED_COMMANDS` if it touches the API. `/remove_chats` deletes **all** chats (including active) and resets `agent.session_id / parent_message_id / previous_message_id / total_tokens` + `last_chats`; next prompt creates a fresh chat.
- **ask_questions (terminal Q&A)**: model emits `ask_questions`; wrapper accumulates same-turn payloads (`accumulate_ask_questions`, cap 20) and flushes once at stream end via `on_questions`; widget posts `Answered` only with a complete set and answers resubmit as one new run. Parser streams `user_response` text only — never question text. `/init` launches an agent run with `INIT_BOOTSTRAP_PROMPT` to (re)build workspace `QWEN.md`.
- **todos (wrapper-driven)**: `validate_todos_payload` + evidence gate (`completed` needs `verification` text or it bounces) + `_next_todo_subprompt` sending one todo per turn; state resets per run, pre-allowed in read-only mode. Non-terminal.
- **Plan mode is user-owned**: toggled only via local-only `/plan` (`set_plan_mode`/`is_plan_mode`); the model has no toggle tool and the flag is read per loop turn. Footer shows live `Plan: on/off`. Plan mode is also the ONLY mode where the model may emit `ask_questions` (both system prompts gate it via a Question Policy section; normal mode = safest assumption + proceed, blockers reported in `user_response`).
- **Parser gotchas**: array nesting is depth-tracked — nested arrays in tool args (`questions[]`, `todos[]`) must not disturb action parsing; actions with missing/duplicate `id`s are dropped (now logged); `function` (hallucinated server-side) events `continue`, never `break`, the turn. `TEMP-DIAG(ask-debug)` log lines are slated for removal after live repro — don't build on them.
- **System prompts**: resolve only through `get_system_prompt_path` / `load_system_prompt_by_choice`; persist choice on `agent.system_prompt_choice` so startup, rotation, and `/register_account` reuse it. `initialize()` auto-applies choice `"1"` (+ `update_settings()`) when tokens exist — skips tokenless, warns-and-continues on failure. Paths differ dev vs frozen: repo root vs exe directory (`sys.frozen` branches in `configData._BASE_DIR` and `module._BASE`) — same for `config/` and `logs/`.
- **Tools**: all file/shell tools are jailed to `CURRENT_PATH` via `os.path.commonpath` guard; background procs use `threading.Lock` + watchdog `Timer` and must be killed on cancel (`kill_all_background_processes()` + `kill_active_foreground_process()`).
- **Interactive widgets**: mirror `ToolPermissionWidget` — `Container` + `BINDINGS` + `on_key` (prevent_default/stop) + `Message` subclasses, handled as `on_<widget>_<message>`; while open, disable + unfocus the input box and focus the widget. `mount()` applies synchronously; `remove_children()` prunes synchronously (returns `AwaitRemove` only for waiting). `ChatsScreen` (`app/screens/chats.py`, a `ModalScreen` like the Ctrl+P palette) hosts a `ListView` for `/chats` — arrows/Enter/click select come free, `ctrl+d` posts `DeleteRequested` (handled in place); deleting the active chat resets the local session (fresh chat on next prompt). Select dismisses with the chat id via `push_screen(..., callback)`; `None` means cancelled.
- **Commit hygiene**: stage only intended source files; `config/cookies.json`, `logs/`, `build/`, `dist/`, `*.pem`, `test.py` output are gitignored — never `git add -A`.
