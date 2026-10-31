"""Model Context Protocol (MCP) client for QwenAgent.

Design notes (see AGENTS.md for the surrounding conventions):

* ``execute_tool`` is invoked from a worker thread (``asyncio.to_thread``), so
  the MCP sessions cannot live on the Textual event loop. This module owns a
  single dedicated event-loop thread and exposes a *synchronous* facade built
  on ``run_coroutine_threadsafe``.
* Every server connection is owned by one long-lived supervisor task. The
  ``AsyncExitStack`` that opened the transport is closed by that same task,
  which is required for correct anyio cancel-scope behaviour.
* Tools are namespaced ``mcp__<server>__<tool>`` so they can never collide
  with the built-in tool names and are easy to spot in logs and the UI.
* Results are normalised into the same envelope the built-in tools return:
  ``{"status": "success"|"error", "tool": <name>, "result": {...}}``.

Configuration lives in ``config/mcp.json`` (gitignored). See
``config/mcp.example.json`` for the supported shapes.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.agent.configData import _BASE_DIR
from app.agent.logger import Logger

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MCP_TOOL_PREFIX = "mcp__"
MCP_SEPARATOR = "__"
MCP_CONFIG_PATH = _BASE_DIR / "config" / "mcp.json"
MCP_LOG_DIR = _BASE_DIR / "logs" / "mcp"

DEFAULT_CALL_TIMEOUT = 120.0
DEFAULT_CONNECT_TIMEOUT = 30.0
# Keep the injected catalog small: it is re-sent with every prompt.
DEFAULT_CATALOG_CHAR_BUDGET = 16000
# Per-parameter hint length. Long enough to keep "without the `projects/`
# prefix" and similar format rules, short enough to stay cheap.
DEFAULT_PARAM_HINT_CHARS = 150

# "Required. Identifier. The ..." boilerplate carries no information.
_PARAM_BOILERPLATE = re.compile(
    r"^(?:(?:Required|Optional|Output only|Input only|Identifier)\.\s*)+",
    re.IGNORECASE,
)
# A format rule that must survive truncation, wherever it sits in the text.
_PARAM_IMPORTANT_CLAUSE = re.compile(
    r"(?:without the\s+`?[\w/{}.-]+`?\s+prefix"
    r"|Format:\s*`[^`]+`"
    r"|Example:\s*`[^`]+`)",
    re.IGNORECASE,
)
# MCP results are passed through untruncated. A text block that merely
# restates structuredContent is dropped (see result_to_envelope); nothing else
# is trimmed or pruned.

# Windows batch shims (npx, uvx, ...) are not directly executable.
_WINDOWS_SHIM_EXTENSIONS = (".cmd", ".bat", ".ps1")


# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

@dataclass
class MCPServerConfig:
    """One MCP server entry from ``config/mcp.json``."""

    name: str
    transport: str  # "stdio" | "http" | "sse"
    command: Optional[str] = None
    args: List[str] = field(default_factory=list)
    env: Dict[str, str] = field(default_factory=dict)
    cwd: Optional[str] = None
    url: Optional[str] = None
    headers: Dict[str, str] = field(default_factory=dict)
    enabled: bool = True
    # Tool names this server may run without a permission prompt.
    read_only_tools: List[str] = field(default_factory=list)
    # Servers that touch the filesystem must opt in to escaping the workspace
    # jail; the default keeps roots inside the current workspace.
    allow_outside_workspace: bool = False
    timeout: float = DEFAULT_CALL_TIMEOUT


@dataclass
class MCPToolInfo:
    """Cached description of one tool exposed by a server."""

    server: str
    tool: str
    qualified_name: str
    description: str = ""
    input_schema: Dict[str, Any] = field(default_factory=dict)
    read_only: bool = False


class MCPConfigError(ValueError):
    """Raised when ``config/mcp.json`` is structurally invalid."""


def _detect_transport(entry: Dict[str, Any]) -> str:
    declared = str(entry.get("transport") or entry.get("type") or "").lower().strip()
    # "remote"/"local" are the OpenCode-style aliases.
    if declared in ("remote", "http", "streamable_http", "streamable-http"):
        return "http"
    if declared in ("sse",):
        return "sse"
    if declared in ("stdio", "local"):
        return "stdio"
    if entry.get("command"):
        return "stdio"
    if entry.get("url"):
        return "http"
    raise MCPConfigError("entry declares neither 'command' (stdio) nor 'url' (http/sse)")


def parse_config(raw: Dict[str, Any], base_dir: Optional[Path] = None) -> List[MCPServerConfig]:
    """Turn the raw JSON document into validated server configs.

    Accepts either ``{"servers": {...}}`` or a bare ``{name: {...}}`` mapping.
    Invalid entries raise :class:`MCPConfigError` rather than being skipped so
    a typo is never silently ignored.
    """
    if not isinstance(raw, dict):
        raise MCPConfigError("top level must be a JSON object")

    servers = raw.get("servers")
    if servers is None:
        # OpenCode / Claude-compatible shape: {"mcp": {"<name>": {...}}}
        servers = raw.get("mcp")
    if servers is None:
        servers = raw
    if not isinstance(servers, dict):
        raise MCPConfigError("'servers' (or 'mcp') must be a JSON object")

    base = Path(base_dir or _BASE_DIR)
    configs: List[MCPServerConfig] = []
    seen = set()

    for name, entry in servers.items():
        if not isinstance(entry, dict):
            raise MCPConfigError(f"server '{name}' must be a JSON object")
        if not name or not isinstance(name, str):
            raise MCPConfigError("server names must be non-empty strings")
        if MCP_SEPARATOR in name:
            raise MCPConfigError(
                f"server name '{name}' may not contain '{MCP_SEPARATOR}' (reserved separator)"
            )
        if name in seen:
            raise MCPConfigError(f"duplicate server name '{name}'")
        seen.add(name)

        transport = _detect_transport(entry)

        args = entry.get("args") or []
        if not isinstance(args, list):
            raise MCPConfigError(f"server '{name}': 'args' must be a list")

        env = entry.get("env") or {}
        headers = entry.get("headers") or {}
        if not isinstance(env, dict) or not isinstance(headers, dict):
            raise MCPConfigError(f"server '{name}': 'env' and 'headers' must be objects")

        cwd = entry.get("cwd")
        if cwd:
            # Relative working directories resolve against the config base.
            cwd = str((base / cwd).resolve()) if not os.path.isabs(str(cwd)) else str(cwd)

        read_only = entry.get("read_only_tools") or []
        if not isinstance(read_only, list):
            raise MCPConfigError(f"server '{name}': 'read_only_tools' must be a list")

        timeout = entry.get("timeout", DEFAULT_CALL_TIMEOUT)
        try:
            timeout = float(timeout)
        except (TypeError, ValueError):
            raise MCPConfigError(f"server '{name}': 'timeout' must be a number")
        if timeout <= 0:
            raise MCPConfigError(f"server '{name}': 'timeout' must be positive")

        configs.append(
            MCPServerConfig(
                name=str(name),
                transport=transport,
                command=entry.get("command"),
                args=[str(a) for a in args],
                env={str(k): str(v) for k, v in env.items()},
                cwd=cwd,
                url=entry.get("url"),
                headers={str(k): str(v) for k, v in headers.items()},
                enabled=bool(entry.get("enabled", True)),
                read_only_tools=[str(t) for t in read_only],
                allow_outside_workspace=bool(entry.get("allow_outside_workspace", False)),
                timeout=timeout,
            )
        )
    return configs


def load_config(path: Optional[Path] = None) -> List[MCPServerConfig]:
    """Load ``config/mcp.json``. A missing file means "no MCP servers"."""
    config_path = Path(path) if path else MCP_CONFIG_PATH
    if not config_path.is_file():
        return []
    try:
        with open(config_path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
    except json.JSONDecodeError as exc:
        raise MCPConfigError(f"{config_path} is not valid JSON: {exc}") from exc
    return parse_config(raw)


# ---------------------------------------------------------------------------
# Naming + result normalisation (pure helpers, unit-tested directly)
# ---------------------------------------------------------------------------

def qualify_tool(server: str, tool: str) -> str:
    """Return the namespaced tool name exposed to the model."""
    return f"{MCP_TOOL_PREFIX}{server}{MCP_SEPARATOR}{tool}"


def split_qualified(name: str) -> Optional[Tuple[str, str]]:
    """Split ``mcp__server__tool``; ``None`` when the name is not ours."""
    if not isinstance(name, str) or not name.startswith(MCP_TOOL_PREFIX):
        return None
    remainder = name[len(MCP_TOOL_PREFIX):]
    server, sep, tool = remainder.partition(MCP_SEPARATOR)
    if not sep or not server or not tool:
        return None
    return server, tool


def is_mcp_tool(name: str) -> bool:
    return split_qualified(name) is not None


def _flatten_content(content: Any) -> str:
    """Render MCP content blocks as plain text."""
    chunks: List[str] = []
    for block in content or []:
        block_type = getattr(block, "type", None)
        if block_type == "text":
            chunks.append(getattr(block, "text", "") or "")
        elif block_type == "image":
            mime = getattr(block, "mimeType", "image/unknown")
            size = len(getattr(block, "data", "") or "")
            chunks.append(f"[image {mime}, {size} base64 chars omitted]")
        elif block_type == "resource":
            resource = getattr(block, "resource", None)
            uri = getattr(resource, "uri", "") if resource else ""
            text = getattr(resource, "text", None) if resource else None
            chunks.append(text if text is not None else f"[resource {uri}]")
        else:
            chunks.append(str(block))
    return "\n".join(chunk for chunk in chunks if chunk)


def _is_redundant_copy(text: str, structured: Any) -> bool:
    """True when ``text`` is just a serialisation of ``structured``.

    MCP servers commonly return ``structuredContent`` *and* a text block that
    is the same JSON in the server's own key order and whitespace. Comparing
    the strings never matches (different separators and ordering), so the text
    is parsed and compared structurally.
    """
    if not text or structured is None:
        return False
    candidate = text.strip()
    if not candidate:
        return False
    try:
        parsed = json.loads(candidate)
    except (ValueError, TypeError):
        return False
    return parsed == structured


def result_to_envelope(qualified_name: str, result: Any) -> Dict[str, Any]:
    """Normalise an MCP ``CallToolResult`` into the built-in tool envelope.

    The payload is passed through verbatim: no truncation, no field pruning.
    The only transformation is dropping a text block that merely restates
    ``structuredContent``, which would otherwise double the token cost.
    """
    is_error = bool(getattr(result, "isError", False))
    payload: Dict[str, Any] = {}

    text = _flatten_content(getattr(result, "content", None))
    structured = getattr(result, "structuredContent", None)

    if structured is not None:
        payload["structured"] = structured
        # Keep the text only when it carries information the structured copy
        # does not (some servers put a human summary next to the JSON).
        if text and not _is_redundant_copy(text, structured):
            payload["content"] = text
    elif text:
        payload["content"] = text

    if not payload:
        payload["content"] = ""

    envelope: Dict[str, Any] = {
        "status": "error" if is_error else "success",
        "tool": qualified_name,
        "result": payload,
    }
    if is_error:
        envelope["result"].setdefault("error_msg", payload.get("content") or "MCP server reported an error")
    elif not payload or payload == {"structured": {}} or payload == {"content": ""}:
        # Some servers answer an empty result with an empty object. Reporting a
        # bare success made the model treat "nothing exists yet" as "it worked,
        # the list is just empty" and retry the same call.
        envelope["result"]["note"] = (
            "empty result: the server returned no data (nothing found, or the "
            "requested entity does not exist yet)"
        )
    return envelope


def error_envelope(qualified_name: str, message: str, code: str = "MCP_ERROR") -> Dict[str, Any]:
    return {
        "status": "error",
        "tool": qualified_name,
        "result": {"error_msg": message, "error_code": code},
    }


def resolve_read_only(
    config: Optional[MCPServerConfig],
    tool_name: str,
    annotations: Any = None,
) -> bool:
    """Decide whether an MCP tool may run without a permission prompt.

    Explicit ``read_only_tools`` config wins; otherwise trust the server's
    ``readOnlyHint`` annotation. Unannotated tools are treated as unsafe so
    read-only mode keeps prompting for them.
    """
    if config is not None and tool_name in config.read_only_tools:
        return True
    hint = getattr(annotations, "readOnlyHint", None)
    return bool(hint)


def _param_hint(description: Any, limit: int = DEFAULT_PARAM_HINT_CHARS) -> str:
    """Condense a parameter description into a single usable hint.

    Schemas carry the information that prevents wrong argument values (e.g.
    "the project ID, without the `projects/` prefix"). A catalog of bare types
    loses it, so each parameter keeps a bounded hint. Boilerplate prefixes
    ("Required.", "Optional.") are stripped, and a trailing Format/Example/
    "without the X prefix" clause is preserved even when it would otherwise be
    truncated away.
    """
    text = " ".join(str(description or "").split())
    text = _PARAM_BOILERPLATE.sub("", text).strip().rstrip(".")
    if not text:
        return ""
    if len(text) <= limit:
        return text

    match = _PARAM_IMPORTANT_CLAUSE.search(text)
    if match:
        clause = match.group(0).strip()
        head_room = max(0, limit - len(clause) - 4)
        head = text[:head_room].rstrip()
        return f"{head} ... {clause}" if head else clause
    return text[:limit].rstrip() + "..."


def build_catalog(
    tools: List[MCPToolInfo],
    budget: int = DEFAULT_CATALOG_CHAR_BUDGET,
) -> str:
    """Render the tool catalog injected into the prompt.

    One line per tool: ``name {arg: type (hint|enum), ...} - description``.
    Parameter hints and enum values are included because they carry the
    argument-format rules that types alone do not (a bare ``projectId: string``
    invites a value the server rejects). Stops adding lines once the character
    budget is exhausted and appends a note so the model knows the list is
    partial.
    """
    if not tools:
        return ""

    lines: List[str] = []
    used = 0
    omitted = 0

    for info in tools:
        schema = info.input_schema or {}
        properties = schema.get("properties") or {}
        required = set(schema.get("required") or [])

        arg_bits = []
        for arg_name, arg_spec in properties.items():
            spec = arg_spec if isinstance(arg_spec, dict) else {}
            arg_type = str(spec.get("type") or "string")
            marker = "" if arg_name in required else "?"
            bit = f"{arg_name}{marker}: {arg_type}"

            enum_values = spec.get("enum")
            if isinstance(enum_values, list) and enum_values:
                bit += " (" + "|".join(str(v) for v in enum_values) + ")"
            else:
                hint = _param_hint(spec.get("description"))
                if hint:
                    bit += f" ({hint})"
            arg_bits.append(bit)

        description = " ".join((info.description or "").split())
        if len(description) > 160:
            description = description[:157] + "..."

        line = f"- {info.qualified_name}"
        if arg_bits:
            line += " {" + ", ".join(arg_bits) + "}"
        if description:
            line += f" - {description}"
        if info.read_only:
            line += " [read-only]"

        if used + len(line) + 1 > budget:
            omitted += 1
            continue
        lines.append(line)
        used += len(line) + 1

    if omitted:
        lines.append(f"- ... {omitted} more tool(s) omitted for brevity")
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Process resolution
# ---------------------------------------------------------------------------

def resolve_command(command: str) -> List[str]:
    """Resolve a stdio command to an executable argv prefix.

    ``npx``/``uvx`` and friends are batch shims on Windows and cannot be
    spawned directly, so they are wrapped with ``cmd /c``.
    """
    if not command:
        raise MCPConfigError("stdio server requires a 'command'")

    found = shutil.which(command)
    if not found:
        # Let the OS produce its own error later, but keep argv shaped.
        return [command]

    if sys.platform == "win32" and found.lower().endswith(_WINDOWS_SHIM_EXTENSIONS):
        return ["cmd", "/c", found]
    return [found]


# ---------------------------------------------------------------------------
# Manager
# ---------------------------------------------------------------------------

class MCPManager:
    """Owns the MCP event loop, server connections, and the tool catalog."""

    def __init__(self, config_path: Optional[Path] = None):
        self.config_path = Path(config_path) if config_path else MCP_CONFIG_PATH
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready = threading.Event()

        self._configs: Dict[str, MCPServerConfig] = {}
        self._sessions: Dict[str, Any] = {}
        self._supervisors: Dict[str, asyncio.Task] = {}
        self._stop_events: Dict[str, asyncio.Event] = {}
        self._tools: Dict[str, MCPToolInfo] = {}
        self._errors: Dict[str, str] = {}
        self._stderr_handles: List[Any] = []
        self._lock = threading.Lock()
        self._lifecycle_lock = threading.RLock()
        self._started = False

    # -- lifecycle ---------------------------------------------------------

    @property
    def started(self) -> bool:
        return self._started

    def start(self, timeout: float = DEFAULT_CONNECT_TIMEOUT) -> bool:
        """Load config, spin the loop thread, and connect every enabled server.

        Returns ``True`` when at least one server connected. Never raises:
        startup problems are logged and surfaced through :meth:`status`.
        """
        with self._lifecycle_lock:
            if self._started:
                return bool(self._sessions)
            try:
                configs = load_config(self.config_path)
            except (MCPConfigError, OSError) as exc:
                Logger.error(f"MCP config error: {exc}")
                self._errors["<config>"] = str(exc)
                return False

            enabled = [c for c in configs if c.enabled]
            if not enabled:
                Logger.info("MCP: no enabled servers configured")
                return False

            self._configs = {c.name: c for c in enabled}
            self._started = True
            self._ready.clear()

            # The loop is created and owned by the thread itself; storing one
            # here as well would leak a second loop and race on self._loop.
            self._thread = threading.Thread(
                target=self._run_loop, name="mcp-event-loop", daemon=True
            )
            self._thread.start()
            if not self._ready.wait(timeout=5):
                Logger.error("MCP: event loop thread did not start")
                self._started = False
                return False

        for config in enabled:
            self._connect(config, timeout)

        connected = sorted(self._sessions)
        if connected:
            Logger.success(
                f"MCP: connected to {len(connected)} server(s) "
                f"({', '.join(connected)}), {len(self._tools)} tool(s) available"
            )
        else:
            Logger.warn("MCP: no servers connected")
        return bool(self._sessions)

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        self._loop = loop
        asyncio.set_event_loop(loop)
        self._ready.set()
        try:
            loop.run_forever()
        finally:
            loop.close()

    def _connect(self, config: MCPServerConfig, timeout: float) -> None:
        if self._loop is None:
            return
        stop_event = asyncio.Event()
        self._stop_events[config.name] = stop_event

        ready = threading.Event()
        future = asyncio.run_coroutine_threadsafe(
            self._supervise(config, stop_event, ready), self._loop
        )
        self._supervisors[config.name] = future  # type: ignore[assignment]
        ready.wait(timeout=timeout)

        if config.name in self._errors:
            Logger.error(f"MCP server '{config.name}' failed: {self._errors[config.name]}")
        elif config.name in self._sessions:
            count = len([t for t in self._tools.values() if t.server == config.name])
            Logger.info(f"MCP server '{config.name}' ready ({count} tool(s))")

    async def _supervise(
        self,
        config: MCPServerConfig,
        stop_event: asyncio.Event,
        ready: threading.Event,
    ) -> None:
        """Open one server, publish its tools, and hold it until shutdown."""
        stderr_handle = None
        try:
            async with AsyncExitStack() as stack:
                if config.transport == "stdio":
                    from mcp import StdioServerParameters
                    from mcp.client.stdio import stdio_client

                    stderr_handle = self._open_stderr_log(config.name)
                    argv = resolve_command(config.command or "")
                    params = StdioServerParameters(
                        command=argv[0],
                        args=argv[1:] + list(config.args),
                        env={**os.environ, **config.env} if config.env else None,
                        cwd=config.cwd,
                    )
                    read_stream, write_stream = await stack.enter_async_context(
                        stdio_client(params, errlog=stderr_handle or sys.stderr)
                    )
                elif config.transport == "http":
                    from mcp.client.streamable_http import streamablehttp_client

                    read_stream, write_stream, _ = await stack.enter_async_context(
                        streamablehttp_client(config.url or "", headers=config.headers or None)
                    )
                elif config.transport == "sse":
                    from mcp.client.sse import sse_client

                    read_stream, write_stream = await stack.enter_async_context(
                        sse_client(config.url or "", headers=config.headers or None)
                    )
                else:  # pragma: no cover - parse_config rejects unknown transports
                    raise MCPConfigError(f"unsupported transport '{config.transport}'")

                from mcp import ClientSession

                session = await stack.enter_async_context(
                    ClientSession(read_stream, write_stream)
                )
                await session.initialize()

                listed = await session.list_tools()
                self._sessions[config.name] = session
                self._register_tools(config, listed.tools)
                ready.set()

                await stop_event.wait()
        except Exception as exc:  # noqa: BLE001 - surfaced through status()
            self._errors[config.name] = f"{type(exc).__name__}: {exc}"
            Logger.error(f"MCP server '{config.name}' crashed: {self._errors[config.name]}")
            ready.set()
        finally:
            self._sessions.pop(config.name, None)
            if stderr_handle is not None:
                try:
                    stderr_handle.close()
                except OSError:
                    pass

    def _open_stderr_log(self, server: str):
        """Drain server stderr to a file.

        An undrained pipe fills up and deadlocks the child process, which looks
        exactly like a hung tool call, so this is not optional.
        """
        try:
            MCP_LOG_DIR.mkdir(parents=True, exist_ok=True)
            handle = open(MCP_LOG_DIR / f"{server}.log", "a", encoding="utf-8", errors="replace")
            self._stderr_handles.append(handle)
            return handle
        except OSError as exc:
            Logger.warn(f"MCP: cannot open stderr log for '{server}': {exc}")
            return None

    def _register_tools(self, config: MCPServerConfig, tools: Any) -> None:
        for tool in tools or []:
            qualified = qualify_tool(config.name, tool.name)
            self._tools[qualified] = MCPToolInfo(
                server=config.name,
                tool=tool.name,
                qualified_name=qualified,
                description=tool.description or "",
                input_schema=dict(tool.inputSchema or {}),
                read_only=resolve_read_only(config, tool.name, tool.annotations),
            )

    def stop(self, timeout: float = 8.0) -> None:
        """Signal every supervisor to close, then stop the loop thread.

        Order matters: the transport must be closed *inside* the loop before
        the loop stops, otherwise the supervisor task is destroyed mid-cleanup
        and its child process is orphaned.
        """
        with self._lifecycle_lock:
            if not self._started or self._loop is None:
                return
            loop = self._loop
            supervisors = list(self._supervisors.values())

            for stop_event in list(self._stop_events.values()):
                try:
                    loop.call_soon_threadsafe(stop_event.set)
                except RuntimeError:
                    pass

            # Wait for the supervisors to unwind their AsyncExitStack.
            deadline = time.time() + timeout
            for future in supervisors:
                remaining = max(0.0, deadline - time.time())
                try:
                    future.result(timeout=remaining)
                except Exception:  # noqa: BLE001 - includes cancellation
                    pass

            try:
                loop.call_soon_threadsafe(loop.stop)
            except RuntimeError:
                pass
            if self._thread is not None:
                self._thread.join(timeout=timeout)

            for handle in self._stderr_handles:
                try:
                    handle.close()
                except OSError:
                    pass
            self._stderr_handles.clear()
            self._sessions.clear()
            self._supervisors.clear()
            self._stop_events.clear()
            self._thread = None
            self._loop = None
            self._started = False
            Logger.info("MCP: stopped")

    # -- queries -----------------------------------------------------------

    def list_tools(self) -> Dict[str, MCPToolInfo]:
        return dict(self._tools)

    def get_tool(self, qualified_name: str) -> Optional[MCPToolInfo]:
        return self._tools.get(qualified_name)

    def catalog(self, budget: int = DEFAULT_CATALOG_CHAR_BUDGET) -> str:
        return build_catalog(list(self._tools.values()), budget=budget)

    def is_read_only(self, qualified_name: str) -> bool:
        info = self._tools.get(qualified_name)
        return bool(info and info.read_only)

    def server_for(self, qualified_name: str) -> Optional[str]:
        info = self._tools.get(qualified_name)
        return info.server if info else None

    def status(self) -> Dict[str, Any]:
        return {
            "started": self._started,
            "config_path": str(self.config_path),
            "servers": sorted(self._configs),
            "connected": sorted(self._sessions),
            "errors": dict(self._errors),
            "tools": len(self._tools),
        }

    # -- execution ---------------------------------------------------------

    def call_tool(self, qualified_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Call a namespaced MCP tool synchronously. Never raises."""
        parts = split_qualified(qualified_name)
        if parts is None:
            return error_envelope(qualified_name, f"Not an MCP tool name: {qualified_name}", "MCP_BAD_NAME")
        server, tool = parts

        session = self._sessions.get(server)
        if session is None:
            detail = self._errors.get(server, "server is not connected")
            return error_envelope(
                qualified_name, f"MCP server '{server}' unavailable: {detail}", "MCP_SERVER_DOWN"
            )

        if self._loop is None:
            return error_envelope(qualified_name, "MCP event loop is not running", "MCP_NO_LOOP")

        config = self._configs.get(server)
        timeout = config.timeout if config else DEFAULT_CALL_TIMEOUT

        try:
            future = asyncio.run_coroutine_threadsafe(
                session.call_tool(tool, arguments or {}), self._loop
            )
            result = future.result(timeout=timeout)
        except Exception as exc:  # noqa: BLE001 - timeouts and transport errors
            kind = type(exc).__name__
            if "Timeout" in kind:
                message = f"MCP tool '{qualified_name}' timed out after {timeout:.0f}s"
            else:
                message = f"MCP tool '{qualified_name}' failed: {kind}: {exc}"
            Logger.error(message)
            return error_envelope(qualified_name, message, "MCP_CALL_FAILED")

        return result_to_envelope(qualified_name, result)


# ---------------------------------------------------------------------------
# Process-wide singleton (module-level, mirroring how the app keeps one client)
# ---------------------------------------------------------------------------

_manager: Optional[MCPManager] = None
_manager_lock = threading.Lock()


def get_mcp_manager() -> MCPManager:
    """Return the process-wide manager without starting it."""
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = MCPManager()
        return _manager


def start_mcp(config_path: Optional[Path] = None) -> Optional[MCPManager]:
    """Start (or reuse) the global manager. Returns ``None`` when nothing runs."""
    global _manager
    with _manager_lock:
        if _manager is None:
            _manager = MCPManager(config_path)
        manager = _manager

    if manager.started:
        return manager
    try:
        if manager.start():
            return manager
    except Exception as exc:  # noqa: BLE001 - MCP must never break startup
        Logger.error(f"MCP startup failed: {exc}")
    return manager if manager.started else None


def stop_mcp() -> None:
    """Stop the global manager, if one was started."""
    global _manager
    with _manager_lock:
        manager = _manager
        _manager = None
    if manager is not None:
        try:
            manager.stop()
        except Exception as exc:  # noqa: BLE001
            Logger.warn(f"MCP shutdown error: {exc}")


def call_mcp_tool(qualified_name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
    """Dispatch entry point used by ``execute_tool``."""
    manager = get_mcp_manager()
    if not manager.started:
        return error_envelope(
            qualified_name,
            "No MCP servers are running. Configure config/mcp.json and run /mcp restart.",
            "MCP_NOT_STARTED",
        )
    return manager.call_tool(qualified_name, arguments)
