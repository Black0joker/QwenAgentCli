# AGENTS.md — QwenAgentCli

Textual terminal client for `chat.qwen.ai` API v2. Entry: `main.py` → `app/app.py:MainApp`. No test runner, linter, typechecker, CI, or dependency manifest in repo.

## Run / build / verify

- Deps (no manifest — install manually): `pip install textual requests pygments` (Python 3.10+). `selenium` + Chrome only for captcha solving; `pyinstaller` only for bundling.
- Run: `python main.py`
- Build: `pyinstaller QwenAgent.spec` → `dist/`. Ship `system_software_engineer.md` + `system_cyber_security.md` next to the exe — they load from disk, not embedded.
- Verify (no suite; `test.py` is a gitignored live-API scratch script, not a test): `python -m py_compile <touched files>`, plus small mocked `python -c` checks. Never hit the live API in checks.

## Architecture (where things live)

- `app/app.py` — `MainApp`, all `/command` handlers (`handle_*`, async `*_async` workers, `_display_*` UI callbacks).
- `app/command_defs.py` — slash-command registry (`COMMANDS`, `AVAILABLE_MODELS`).
- `app/agent_wrapper.py` — `AgentWrapper`: asyncio agent loop bridging client ↔ UI via registered callbacks.
- `app/agent/module.py` — `QwenClient` (API), `execute_tool` (tool dispatch), `SYSTEM_PROMPT_FILES` + `load_system_prompt_by_choice` (single source of truth for prompt resolution).
- `app/agent/configData.py` — cookie/token helpers only. `app/agent/parser.py` — incremental stream parser. `app/agent/edit_file.py` — replace engine (fuzzy matches are candidates only, never auto-applied).

## Gotchas agents miss

- **Tokens**: `config/cookies.json` holds a `tokens` list; first entry is active. `QwenClient` snapshots the active token at construction via `build_cookies_with_active_token()` — never cache cookies at module level; re-read fresh and recreate the client after any token change. Rate-limit recovery **discards** the first token via `remove_first_token()` (`rotate_first_token` is a deprecated alias for it). `config/cookies.json` is gitignored — never commit it, and mock `load_cookies`/`save_cookies` in verification scripts instead of touching the real file.
- **UI threading**: never block the Textual loop. Network/API calls go through `asyncio.create_task` + `asyncio.to_thread(...)`; agent→UI callbacks via `app.call_later` (from async) / `call_from_thread` (from worker threads). Input box is disabled unless status is `Ready` — use `set_status_with_input` / `_reset_loading_status`.
- **API calls**: new `QwenClient` methods must use `self._request(...)` (it refreshes `X-Request-Id`/`Timezone` per request). Reference: `delete_all_chats()` = `DELETE https://chat.qwen.ai/api/v2/chats/`, returns `{"success":…, "request_id":…, "data": {"status":…}}`.
- **Slash commands**: adding one needs all three — entry in `command_defs.COMMANDS`, branch in `MainApp.handle_command`, `handle_*` method — plus adding to `TOKEN_REQUIRED_COMMANDS` if it touches the API. `/remove_chats` deletes **all** chats (including active) and resets `agent.session_id / parent_message_id / previous_message_id / total_tokens` + `last_chats`; next prompt creates a fresh chat.
- **System prompts**: resolve only through `get_system_prompt_path` / `load_system_prompt_by_choice`; persist choice on `agent.system_prompt_choice` so rotation and `/register_account` reuse it. Paths differ dev vs frozen: repo root vs exe directory (`sys.frozen` branches in `configData._BASE_DIR` and `module._BASE`) — same for `config/` and `logs/`.
- **Tools**: all file/shell tools are jailed to `CURRENT_PATH` via `os.path.commonpath` guard; background procs use `threading.Lock` + watchdog `Timer` and must be killed on cancel (`kill_all_background_processes()` + `kill_active_foreground_process()`).
- **Commit hygiene**: stage only intended source files; `config/cookies.json`, `logs/`, `build/`, `dist/`, `*.pem`, `test.py` output are gitignored — never `git add -A`.
