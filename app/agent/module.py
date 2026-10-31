import json
import time
import subprocess
import os
import shutil
import shlex
import glob as glob_module
import re
import threading
import uuid
import sys
import datetime
import hashlib
import hmac
import itertools
import urllib.parse
from html.parser import HTMLParser
from pathlib import Path
from typing import Generator, Dict, Any, Optional
import requests
from app.agent.configData import (
    build_headers,
    load_cookies,
    save_cookies,
    build_cookies_with_active_token,
    get_active_token,
    get_active_refresh_token,
    ensure_valid_access_token,
    refresh_access_token,
    remove_first_token,
    get_token_count,
    get_x5sec,
    save_x5sec,
    clear_x5sec,
    apply_qwen_cookies,
    X5SEC_KEY,
    X5SEC_DOMAIN,
)
from app.agent.logger import Logger
from app.agent.edit_file import edit_file as _edit_file
from app.agent.mcp_client import is_mcp_tool, call_mcp_tool, get_mcp_manager

# Global working directory that can be updated dynamically
CURRENT_PATH = os.getcwd()

if getattr(sys, 'frozen', False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).parent.parent.parent

# Path to the CA certificate used for request interception
# _CERT_PATH = str(_BASE / "cert.pem")
_CERT_PATH = None

# Background process tracking
BACKGROUND_PROCESSES = {}
_ACTIVE_FOREGROUND_PROCESS = None  # Tracks the currently running foreground subprocess
# Plan mode is user-owned: toggled via the TAB key or the /plan command (set_plan_mode).
# The model has no tool for it and must never change it by itself.
PLAN_MODE_ENABLED = False
# Marker opening the plan-mode reminder prepended to prompts at send time.
# History replay detects this marker (not the full wording) so stored plan
# turns can be displayed without the instruction wall.
PLAN_MODE_MARKER = "[PLAN MODE ACTIVE]"
_plan_mode_lock = threading.Lock()


def set_plan_mode(enabled: bool) -> bool:
    """Enable/disable plan mode (thread-safe). Returns the new state."""
    global PLAN_MODE_ENABLED
    with _plan_mode_lock:
        PLAN_MODE_ENABLED = bool(enabled)
        return PLAN_MODE_ENABLED


def is_plan_mode() -> bool:
    """Return the current plan-mode state (thread-safe)."""
    with _plan_mode_lock:
        return PLAN_MODE_ENABLED

# Cached workspace path to avoid repeated os.path.abspath calls
_CACHED_WORKSPACE_PATH = None

def json_size_kb(results):
    return len(json.dumps(results).encode('utf-8')) / 1024

class _DDGParser(HTMLParser):
    """Reusable DuckDuckGo HTML parser. Defined at module level to avoid
    redefining the class on every google_web_search call."""
    def __init__(self):
        super().__init__()
        self.results = []
        self.in_result = False
        self.current = {}

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == 'a' and 'result__a' in attrs_dict.get('class', ''):
            self.in_result = True
            self.current = {'url': attrs_dict.get('href', ''), 'title': '', 'snippet': ''}

    def handle_data(self, data):
        if self.in_result and self.current:
            self.current['title'] += data.strip()

    def handle_endtag(self, tag):
        if tag == 'a' and self.in_result:
            self.in_result = False
            if self.current.get('url'):
                self.results.append(self.current)

def _get_workspace_path():
    """Get cached absolute workspace path. Recomputes only when CURRENT_PATH changes."""
    global _CACHED_WORKSPACE_PATH
    if _CACHED_WORKSPACE_PATH is None or _CACHED_WORKSPACE_PATH[0] != CURRENT_PATH:
        _CACHED_WORKSPACE_PATH = (CURRENT_PATH, os.path.abspath(CURRENT_PATH))
    return _CACHED_WORKSPACE_PATH[1]

# Pre-compiled regex for grep_search to avoid recompilation
_GREP_PATTERN_CACHE = {}
_MAX_GREP_CACHE_SIZE = 32

def _get_compiled_pattern(pattern_str):
    """Get a compiled regex pattern from cache, compiling if necessary."""
    if pattern_str in _GREP_PATTERN_CACHE:
        return _GREP_PATTERN_CACHE[pattern_str]
    compiled = re.compile(pattern_str)
    # Evict oldest entries if cache is full
    if len(_GREP_PATTERN_CACHE) >= _MAX_GREP_CACHE_SIZE:
        oldest_key = next(iter(_GREP_PATTERN_CACHE))
        del _GREP_PATTERN_CACHE[oldest_key]
    _GREP_PATTERN_CACHE[pattern_str] = compiled
    return compiled

# Cache for shutil.which results to avoid repeated filesystem lookups
_WHICH_CACHE = {}
_state_lock = threading.Lock()

def _which_cached(cmd):
    """Cached version of shutil.which to avoid repeated PATH lookups (thread-safe)."""
    with _state_lock:
        if cmd not in _WHICH_CACHE:
            _WHICH_CACHE[cmd] = shutil.which(cmd)
        return _WHICH_CACHE[cmd]


# ---------------------------------------------------------------------------
# File upload helpers (OSS-based upload via STS tokens)
# ---------------------------------------------------------------------------

_FILE_UPLOAD_BASE_URL = "https://chat.qwen.ai"


def _get_sts_token(filename, filesize, filetype='file'):
    """Request an STS token from the API for file upload."""
    cookies = build_cookies_with_active_token()
    json_data = {
        'filename': filename,
        'filesize': str(filesize),
        'filetype': filetype,
    }
    headers = {
        'Accept': 'application/json, text/plain, */*',
        'Content-Type': 'application/json',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36',
        'source': 'web',
    }
    token = ensure_valid_access_token()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    response = requests.post(
        f'{_FILE_UPLOAD_BASE_URL}/api/v2/files/getstsToken',
        cookies=cookies,
        headers=headers,
        json=json_data,
        verify=_CERT_PATH,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()['data']


def _compute_signature_v4(secret, date_string, region, product, canonical_request):
    """Compute the OSS V4 HMAC-SHA256 signature."""
    date = date_string.split('T')[0]
    hashed_canonical_request = hashlib.sha256(canonical_request.encode('utf-8')).hexdigest()
    string_to_sign = f"OSS4-HMAC-SHA256\n{date_string}\n{date}/{region}/{product}/aliyun_v4_request\n{hashed_canonical_request}"

    s = hmac.new(("aliyun_v4" + secret).encode('utf-8'), date.encode('utf-8'), hashlib.sha256).digest()
    a = hmac.new(s, region.encode('utf-8'), hashlib.sha256).digest()
    u = hmac.new(a, product.encode('utf-8'), hashlib.sha256).digest()
    c = hmac.new(u, "aliyun_v4_request".encode('utf-8'), hashlib.sha256).digest()

    return hmac.new(c, string_to_sign.encode('utf-8'), hashlib.sha256).hexdigest()


def _build_upload_canonical_request(method, bucket, object_path, put_headers, payload_hash):
    """Build the canonical request string for OSS V4 upload signing."""
    filtered_headers = {}
    for k, v in put_headers.items():
        lower_k = k.lower()
        if lower_k == 'content-type' or lower_k == 'content-md5' or lower_k.startswith('x-oss-'):
            filtered_headers[lower_k] = str(v).strip()

    sorted_header_keys = sorted(filtered_headers.keys())
    canonical_headers_str = "".join([f"{k}:{filtered_headers[k]}\n" for k in sorted_header_keys])

    canonical_uri = urllib.parse.quote(f"/{bucket}/{object_path}", safe='/').replace('%2F', '/')

    canonical_request = (
        f"{method.upper()}\n"
        f"{canonical_uri}\n"
        f"\n"
        f"{canonical_headers_str}"
        f"\n"
        f"\n"
        f"{payload_hash}"
    )
    return canonical_request


def _upload_to_oss(sts_data, file_data, content_type='text/plain'):
    """Upload file data to Alibaba Cloud OSS using STS credentials."""
    access_key_id = sts_data['access_key_id']
    access_key_secret = sts_data['access_key_secret']
    security_token = sts_data['security_token']
    bucket = sts_data['bucketname']
    object_path = sts_data['file_path']
    region = sts_data['region']
    region_for_signature = region.replace('oss-', '')
    endpoint = sts_data['endpoint']

    method = "PUT"
    payload_hash = "UNSIGNED-PAYLOAD"
    x_oss_date = datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')

    put_headers = {
        'Host': f"{bucket}.{endpoint}",
        'x-oss-date': x_oss_date,
        'x-oss-security-token': security_token,
        'x-oss-content-sha256': payload_hash,
        'content-type': content_type,
    }

    canonical_request = _build_upload_canonical_request(method, bucket, object_path, put_headers, payload_hash)
    signature = _compute_signature_v4(access_key_secret, x_oss_date, region_for_signature, "oss", canonical_request)

    put_headers['authorization'] = (
        f"OSS4-HMAC-SHA256 "
        f"Credential={access_key_id}/{x_oss_date.split('T')[0]}/{region_for_signature}/oss/aliyun_v4_request,"
        f"Signature={signature}"
    )

    response = requests.put(
        f"https://{bucket}.{endpoint}/{object_path}",
        headers=put_headers,
        data=file_data,
        verify=_CERT_PATH,
        timeout=120,
    )
    response.raise_for_status()
    return response


def _trigger_file_parse(file_id):
    """Send the parse request for an uploaded file."""
    cookies = build_cookies_with_active_token()
    json_data = {
        'file_id': file_id,
    }
    headers = {
        'Accept': 'application/json, text/plain, */*',
        'Content-Type': 'application/json',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36',
        'source': 'web',
    }
    token = ensure_valid_access_token()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    response = requests.post(
        f'{_FILE_UPLOAD_BASE_URL}/api/v2/files/parse',
        cookies=cookies,
        headers=headers,
        json=json_data,
        verify=_CERT_PATH,
        timeout=30,
    )
    response.raise_for_status()
    return response.json()


def _wait_for_file_parse_status(file_id):
    """Poll the parse status until it returns 'success'. Sleeps 0.5s between retries."""
    cookies = build_cookies_with_active_token()
    headers = {
        'Accept': 'application/json, text/plain, */*',
        'Content-Type': 'application/json',
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36',
        'source': 'web',
    }
    token = ensure_valid_access_token()
    if token:
        headers['Authorization'] = f'Bearer {token}'
    json_data = {
        'file_id_list': [file_id],
    }
    while True:
        response = requests.post(
            f'{_FILE_UPLOAD_BASE_URL}/api/v2/files/parse/status',
            cookies=cookies,
            headers=headers,
            json=json_data,
            verify=_CERT_PATH,
            timeout=30,
        )
        response.raise_for_status()
        data = response.json()
        statuses = data.get('data', [])
        if statuses and statuses[0].get('status') == 'success':
            return data
        time.sleep(0.5)


def _handle_file_upload(arguments: dict) -> dict:
    """Handle the file_upload tool: upload content as a file and return the file object."""
    content = arguments.get('content')
    filename = arguments.get('filename', 'output.txt')

    if content is None:
        return {
            "status": "error",
            "tool": "file_upload",
            "result": {"error_msg": "Missing 'content' argument"}
        }

    try:
        file_data = content if isinstance(content, bytes) else content.encode('utf-8')
        filesize = len(file_data)

        # Determine content type based on extension
        ext = os.path.splitext(filename)[1].lower()
        content_type_map = {
            '.txt': 'text/plain',
            '.md': 'text/markdown',
            '.json': 'application/json',
            '.csv': 'text/csv',
            '.html': 'text/html',
            '.xml': 'application/xml',
            '.py': 'text/x-python',
            '.js': 'application/javascript',
            '.css': 'text/css',
            '.log': 'text/plain',
        }
        content_type = content_type_map.get(ext, 'text/plain')

        Logger.info(f"file_upload: uploading '{filename}' ({filesize} bytes) as {content_type}")

        # Get STS token
        sts_data = _get_sts_token(filename, filesize, filetype='file')

        # Upload to OSS
        _upload_to_oss(sts_data, file_data, content_type=content_type)

        # Extract file_id from object_path: {user_id}/{file_id}_{filename}
        object_path = sts_data['file_path']
        path_filename = object_path.split('/')[-1]
        file_id = path_filename.replace(f"_{filename}", "")

        item_id = str(uuid.uuid4())
        upload_task_id = str(uuid.uuid4())[:16]
        now_ms = int(time.time() * 1000)
        url = sts_data.get('file_url', '')

        file_obj = {
            "type": "file",
            "file": {
                "created_at": now_ms,
                "data": {},
                "filename": filename,
                "hash": None,
                "id": file_id,
                "user_id": sts_data.get('user_id', ''),
                "meta": {
                    "name": filename,
                    "size": filesize,
                    "content_type": content_type,
                    "parse_meta": {
                        "parse_status": "success"
                    }
                },
                "update_at": now_ms,
                "lastModified": now_ms,
                "name": filename,
                "webkitRelativePath": "",
                "size": filesize,
                "type": content_type,
            },
            "id": file_id,
            "url": url,
            "name": filename,
            "collection_name": "",
            "progress": 0,
            "status": "uploaded",
            "greenNet": "success",
            "size": filesize,
            "error": "",
            "itemId": item_id,
            "file_type": content_type,
            "showType": "file",
            "file_class": "document",
            "uploadTaskId": upload_task_id,
        }

        Logger.success(f"file_upload: uploaded '{filename}' -> {url}")
        return {
            "status": "success",
            "tool": "file_upload",
            "result": {
                "file": file_obj,
                "url": url,
                "filename": filename,
                "size": filesize
            }
        }

    except requests.exceptions.RequestException as e:
        Logger.error(f"Tool 'file_upload' failed: network error: {e}")
        return {
            "status": "error",
            "tool": "file_upload",
            "result": {"error_msg": f"Upload failed (network): {e}"}
        }
    except Exception as e:
        Logger.error(f"Tool 'file_upload' failed: {e}")
        return {
            "status": "error",
            "tool": "file_upload",
            "result": {"error_msg": f"Upload failed: {e}"}
        }


def upload_file_content(content: str, filename: str = 'tool_output.txt') -> dict:
    """Upload content as a file and return the file object for use in send_prompt files array."""
    result = _handle_file_upload({'content': content, 'filename': filename})
    if result['status'] == 'success':
        return result['result']['file']
    raise RuntimeError(f"File upload failed: {result['result'].get('error_msg', 'Unknown error')}")


def _resolve_cwd(cwd: str) -> str:
    """Resolve a cwd argument to an absolute path relative to CURRENT_PATH."""
    if os.path.isabs(cwd):
        return cwd
    return os.path.abspath(os.path.join(CURRENT_PATH, cwd))


def _parse_command(command: str):
    """Parse a command string into (args_list, first_command).
    Falls back to whitespace splitting if shlex fails."""
    try:
        parsed = shlex.split(command, posix=True)
        if not parsed:
            return [], ""
        return parsed, parsed[0]
    except ValueError:
        parts = command.split()
        if not parts:
            return [], ""
        return parts, parts[0]


def _execute_subprocess(command: str, parsed_cmd, first_cmd: str, cwd: str, timeout):
    """Execute via native binary if available, otherwise via PowerShell.

    Uses Popen instead of subprocess.run so the process handle is stored
    in _ACTIVE_FOREGROUND_PROCESS and can be killed externally (e.g. on ESC).
    """
    global _ACTIVE_FOREGROUND_PROCESS
    if _which_cached(first_cmd):
        proc = subprocess.Popen(
            parsed_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
        )
    else:
        proc = subprocess.Popen(
            ["powershell", "-Command", command],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=cwd,
        )

    _ACTIVE_FOREGROUND_PROCESS = proc
    try:
        stdout, stderr = proc.communicate(timeout=timeout)
        return subprocess.CompletedProcess(
            args=proc.args,
            returncode=proc.returncode,
            stdout=stdout,
            stderr=stderr,
        )
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate()
        raise subprocess.TimeoutExpired(
            cmd=proc.args,
            timeout=timeout,
            output=stdout,
            stderr=stderr,
        )
    finally:
        _ACTIVE_FOREGROUND_PROCESS = None


def _run_background_process(proc_id: str, command: str, parsed_cmd, first_cmd: str, cwd: str, timeout):
    """Execute a background process with streaming output.

    Uses subprocess.Popen to read output incrementally as it is produced,
    updating the shared output buffer so that read_background_output can
    return partial results while the process is still running.

    A separate watchdog timer ensures the process is killed even if it
    produces no output (fixes the per-line-only timeout check bug).

    The thread releases all resources (process handles, pipes) upon completion.
    """
    proc = None
    timed_out = False
    timeout_timer = None

    def _timeout_watchdog():
        """Watchdog callback: kill the process if still running after timeout."""
        nonlocal timed_out
        if proc is not None and proc.poll() is None:
            timed_out = True
            proc.kill()

    try:
        # Use Popen for streaming output (merge stderr into stdout)
        if _which_cached(first_cmd):
            proc = subprocess.Popen(
                parsed_cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                cwd=cwd,
            )
        else:
            proc = subprocess.Popen(
                ["powershell", "-Command", command],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                cwd=cwd,
            )

        # Store the process object for external status checking / kill
        with _state_lock:
            if proc_id in BACKGROUND_PROCESSES:
                BACKGROUND_PROCESSES[proc_id]["process"] = proc

        # Stream output line by line into the shared buffer
        output_lines = []

        # Set up a watchdog timer to kill the process even if it produces no output
        if timeout:
            timeout_timer = threading.Timer(timeout, _timeout_watchdog)
            timeout_timer.daemon = True
            timeout_timer.start()

        for line in proc.stdout:
            output_lines.append(line)
            # Update the shared output buffer so readers can see partial output
            with _state_lock:
                if proc_id in BACKGROUND_PROCESSES:
                    BACKGROUND_PROCESSES[proc_id]["output"] = "".join(output_lines)

        # Cancel the watchdog timer if the process finished naturally
        if timeout_timer:
            timeout_timer.cancel()

        # Wait for process to fully exit and get return code
        proc.wait()
        returncode = proc.returncode

        with _state_lock:
            if proc_id in BACKGROUND_PROCESSES:
                if timed_out:
                    BACKGROUND_PROCESSES[proc_id]["output"] = "".join(output_lines) + f"\nProcess timed out after {timeout}s"
                    BACKGROUND_PROCESSES[proc_id]["status"] = "timeout"
                else:
                    BACKGROUND_PROCESSES[proc_id]["output"] = "".join(output_lines)
                    BACKGROUND_PROCESSES[proc_id]["status"] = "completed"
                    BACKGROUND_PROCESSES[proc_id]["returncode"] = returncode

    except Exception as ex:
        if timeout_timer:
            timeout_timer.cancel()
        with _state_lock:
            if proc_id in BACKGROUND_PROCESSES:
                BACKGROUND_PROCESSES[proc_id]["output"] = str(ex)
                BACKGROUND_PROCESSES[proc_id]["status"] = "failed"
    finally:
        # Cancel watchdog timer and release process resources
        if timeout_timer:
            timeout_timer.cancel()
        if proc is not None:
            try:
                if proc.stdout:
                    proc.stdout.close()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait(timeout=5)
            except Exception:
                pass

def _handle_shell_command(arguments: dict):
    """Handle the run_shell_command tool with full validation."""
    command = arguments.get('command')
    if not command:
        return {
            "status": "error",
            "tool": "run_shell_command",
            "result": {"error_msg": "Missing 'command' argument"}
        }

    # Validate timeout
    timeout = arguments.get('timeout')
    if timeout is not None:
        try:
            timeout = int(timeout)
        except (ValueError, TypeError):
            return {
                "status": "error",
                "tool": "run_shell_command",
                "result": {"error_msg": f"Invalid timeout value: {timeout!r}"}
            }
    else:
        timeout = 1800
    

    cwd = arguments.get('cwd', '.')
    resolved_cwd = _resolve_cwd(cwd)

    # Validate working directory exists
    if not os.path.isdir(resolved_cwd):
        return {
            "status": "error",
            "tool": "run_shell_command",
            "result": {"error_msg": f"Working directory does not exist: {resolved_cwd}"}
        }

    parsed_cmd, first_cmd = _parse_command(command)
    if not parsed_cmd:
        return {
            "status": "error",
            "tool": "run_shell_command",
            "result": {"error_msg": "Empty command"}
        }

    # Background execution
    if arguments.get('background', False):
        proc_id = str(uuid.uuid4())[:8]
        with _state_lock:
            BACKGROUND_PROCESSES[proc_id] = {
                "command": command,
                "status": "running",
                "output": "",
                "thread": None,
                "process": None,
                "returncode": None
            }
        t = threading.Thread(
            target=_run_background_process,
            args=(proc_id, command, parsed_cmd, first_cmd, resolved_cwd, None),
            daemon=True,
        )
        with _state_lock:
            BACKGROUND_PROCESSES[proc_id]["thread"] = t
        t.start()
        Logger.info(f"Background process started: id={proc_id}, command={command}")
        return {
            "status": "success",
            "tool": "run_shell_command",
            "command": command,
            "result": {
                "background_id": proc_id,
                "message": f"Process started in background with id {proc_id}"
            }
        }

    # Foreground execution
    try:
        result = _execute_subprocess(command, parsed_cmd, first_cmd, resolved_cwd, timeout)
        return {
            "status": "success",
            "tool": "run_shell_command",
            "command": command,
            "result": {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "returncode": result.returncode,
            }
        }
    except subprocess.TimeoutExpired as e:
        Logger.warn(f"Tool 'run_shell_command' timed out after {timeout}s: command={command}")
        stdout = e.stdout.decode() if isinstance(e.stdout, (bytes, bytearray)) else (e.stdout or '')
        stderr = e.stderr.decode() if isinstance(e.stderr, (bytes, bytearray)) else (e.stderr or '')
        return {
            "status": "success",
            "tool": "run_shell_command",
            "command": command,
            "result": {
                "stdout": stdout,
                "stderr": stderr,
                "returncode": -1,
            }
        }


def _handle_code_interpreter(arguments: dict) -> dict:
    """Handle the code_interpreter tool: execute Python code via python -c."""
    code = arguments.get('code')
    if not code:
        return {
            "status": "error",
            "tool": "code_interpreter",
            "result": {"error_msg": "Missing 'code' argument"}
        }

    timeout = arguments.get('timeout', 60)
    try:
        timeout = int(timeout)
    except (ValueError, TypeError):
        timeout = 60

    try:
        result = subprocess.run(
            ["python", "-c", code],
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=CURRENT_PATH,
        )
        return {
            "status": "success",
            "tool": "code_interpreter",
            "result": {
                "stdout": result.stdout,
                "stderr": result.stderr,
                "returncode": result.returncode,
            }
        }
    except subprocess.TimeoutExpired as e:
        stdout = e.stdout.decode() if isinstance(e.stdout, (bytes, bytearray)) else (e.stdout or '')
        stderr = e.stderr.decode() if isinstance(e.stderr, (bytes, bytearray)) else (e.stderr or '')
        return {
            "status": "success",
            "tool": "code_interpreter",
            "result": {
                "stdout": stdout,
                "stderr": stderr,
                "returncode": -1,
            }
        }
    except Exception as e:
        Logger.error(f"Tool 'code_interpreter' failed: {e}")
        return {
            "status": "error",
            "tool": "code_interpreter",
            "result": {"error_msg": str(e)}
        }


def _handle_list_background_processes() -> dict:
    """Handle the list_background_processes tool with thread-safe state access.
    
    Returns completed processes on first request, then removes them from
    tracking and joins (closes) their threads after returning.
    """
    processes = []
    threads_to_join = []

    with _state_lock:
        completed_ids = []
        for proc_id, proc_info in list(BACKGROUND_PROCESSES.items()):
            thread = proc_info.get("thread")
            actual_status = proc_info["status"]
            
            # Refresh status from thread state
            if thread is not None:
                if thread.is_alive():
                    actual_status = "running"
                elif actual_status == "running":
                    actual_status = "completed"
                    BACKGROUND_PROCESSES[proc_id]["status"] = "completed"

            # Include in the response (so the user sees it on first request)
            processes.append({
                "id": proc_id,
                "command": proc_info["command"],
                "status": actual_status,
                "source": "tracked"
            })

            # If completed, mark for cleanup AFTER the response is built
            if actual_status == "completed":
                completed_ids.append(proc_id)
                if thread is not None:
                    threads_to_join.append(thread)

        # Remove completed processes from tracking (after including them in response)
        for proc_id in completed_ids:
            del BACKGROUND_PROCESSES[proc_id]

        tracked_count = len(BACKGROUND_PROCESSES)

    # Join (close) completed threads outside the lock
    for t in threads_to_join:
        t.join(timeout=1)

    Logger.info(f"list_background_processes called: {len(processes)} total ({tracked_count} tracked)")
    return {
        "status": "success",
        "tool": "list_background_processes",
        "result": {
            "processes": processes,
            "tracked_count": tracked_count,
        }
    }


def _handle_read_background_output(arguments: dict) -> dict:
    """Handle the read_background_output tool with validation and thread-safe access.
    
    Returns the completed process output on first read, then removes it from
    tracking and joins (closes) its thread after returning.
    """
    proc_id = arguments.get('id')
    if not proc_id:
        return {
            "status": "error",
            "tool": "read_background_output",
            "result": {"error_msg": "Missing 'id' argument"}
        }
    
    thread_to_join = None
    
    with _state_lock:
        if proc_id not in BACKGROUND_PROCESSES:
            return {
                "status": "error",
                "tool": "read_background_output",
                "result": {"error_msg": f"Process {proc_id} not found"}
            }
        
        proc_info = BACKGROUND_PROCESSES[proc_id]
        
        # Refresh status from thread state if needed
        thread = proc_info.get("thread")
        actual_status = proc_info["status"]
        if thread is not None:
            if thread.is_alive():
                actual_status = "running"
            elif actual_status == "running":
                actual_status = "completed"
        
        # Build the result FIRST (so the user receives the data)
        result = {
            "status": "success",
            "tool": "read_background_output",
            "result": {
                "output": proc_info["output"],
                "status": actual_status
            }
        }
        
        # If completed, remove from tracking and schedule thread join AFTER returning
        if actual_status == "completed":
            if thread is not None:
                thread_to_join = thread
            del BACKGROUND_PROCESSES[proc_id]
    
    # Join (close) the thread outside the lock
    if thread_to_join is not None:
        thread_to_join.join(timeout=1)
    
    return result

def _handle_kill_process(arguments: dict) -> dict:
    """Handle the kill_process tool: terminate a background process by its ID."""
    proc_id = arguments.get('id')
    if not proc_id:
        return {
            "status": "error",
            "tool": "kill_process",
            "result": {"error_msg": "Missing 'id' argument"}
        }

    with _state_lock:
        if proc_id not in BACKGROUND_PROCESSES:
            return {
                "status": "error",
                "tool": "kill_process",
                "result": {"error_msg": f"Process {proc_id} not found"}
            }

        proc_info = BACKGROUND_PROCESSES[proc_id]
        process = proc_info.get("process")

        if process is None:
            return {
                "status": "error",
                "tool": "kill_process",
                "result": {"error_msg": f"Process {proc_id} has no associated OS process"}
            }

        # Check if already terminated
        if process.poll() is not None:
            BACKGROUND_PROCESSES[proc_id]["status"] = "completed"
            return {
                "status": "success",
                "tool": "kill_process",
                "result": {
                    "id": proc_id,
                    "message": f"Process {proc_id} was already terminated (exit code: {process.returncode})"
                }
            }

        # Kill the process
        try:
            process.kill()
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            # Force kill if graceful wait times out
            process.kill()
        except Exception as e:
            return {
                "status": "error",
                "tool": "kill_process",
                "result": {"error_msg": f"Failed to kill process {proc_id}: {e}"}
            }

        BACKGROUND_PROCESSES[proc_id]["status"] = "killed"
        Logger.info(f"Process killed: id={proc_id}, command={proc_info['command']}")

    return {
        "status": "success",
        "tool": "kill_process",
        "result": {
            "id": proc_id,
            "message": f"Process {proc_id} has been killed"
        }
    }


def kill_all_background_processes():
    """Kill all running background processes. Called when the agent is cancelled (ESC)."""
    killed = []
    with _state_lock:
        for proc_id, proc_info in list(BACKGROUND_PROCESSES.items()):
            process = proc_info.get("process")
            if process is not None and process.poll() is None:
                try:
                    process.kill()
                    process.wait(timeout=5)
                    killed.append(proc_id)
                except Exception:
                    try:
                        process.kill()
                        killed.append(proc_id)
                    except Exception:
                        pass
            proc_info["status"] = "killed"
    if killed:
        Logger.info(f"Killed {len(killed)} background process(es) on cancel: {', '.join(killed)}")
    return killed


def kill_active_foreground_process():
    """Kill the currently running foreground subprocess if any. Called on ESC cancel."""
    global _ACTIVE_FOREGROUND_PROCESS
    proc = _ACTIVE_FOREGROUND_PROCESS
    if proc is not None and proc.poll() is None:
        try:
            proc.kill()
            proc.wait(timeout=5)
            Logger.info(f"Killed active foreground process (pid={proc.pid}) on cancel")
            return True
        except Exception:
            try:
                proc.kill()
                return True
            except Exception:
                pass
    return False


def set_working_directory(path):
    """Update the global working directory for tool operations."""
    global CURRENT_PATH, _CACHED_WORKSPACE_PATH
    abs_path = os.path.abspath(path)
    if os.path.isdir(abs_path):
        CURRENT_PATH = abs_path
        # Invalidate workspace path cache
        _CACHED_WORKSPACE_PATH = None
        return True
    return False

def get_working_directory():
    """Get the current working directory for tool operations."""
    return CURRENT_PATH

# Image extensions recognized for vision attachments (single source of truth;
# reused by the input-box drop/paste detector). Keys must stay lowercase.
IMAGE_CONTENT_TYPES = {
    '.jpg': 'image/jpeg',
    '.jpeg': 'image/jpeg',
    '.png': 'image/png',
    '.gif': 'image/gif',
    '.bmp': 'image/bmp',
    '.webp': 'image/webp',
    '.svg': 'image/svg+xml',
    '.ico': 'image/x-icon',
    '.tiff': 'image/tiff',
    '.tif': 'image/tiff',
}

IMAGE_EXTENSIONS = frozenset(IMAGE_CONTENT_TYPES)

# Logical auth failures that Qwen sometimes reports inside an HTTP 200 body
# instead of using 401. Example:
#   {"success": false, "data": {"code": "unauthorized",
#    "details": "Token has expired, please log in again."}}
_UNAUTHORIZED_CODES = frozenset(
    {"unauthorized", "token_expired", "tokenexpired", "invalid_token"}
)


def _is_unauthorized_payload(payload) -> bool:
    """True when an API JSON body represents an expired/invalid token.

    Qwen returns these as HTTP 200 with ``success: false``, so status-code
    checks alone miss them. Detection is intentionally narrow to avoid
    treating unrelated business errors as auth failures.
    """
    if not isinstance(payload, dict):
        return False
    if payload.get("success") is True:
        return False
    data = payload.get("data")
    if not isinstance(data, dict):
        data = {}
    code = str(data.get("code") or payload.get("code") or "").strip().lower()
    details = str(
        data.get("details") or payload.get("details") or ""
    ).strip().lower()
    return code in _UNAUTHORIZED_CODES or "token has expired" in details


def _response_is_unauthorized(response) -> bool:
    """Best-effort check for a logical auth failure in a response body."""
    try:
        payload = response.json()
    except (ValueError, TypeError):
        return False
    return _is_unauthorized_payload(payload)


class QwenClient:
    """Client for interacting with the Qwen chat API."""
    def __init__(self, model="qwen3.8-max", mode="normal"):
        self.session = requests.Session()

        # Configure SSL certificate verification using cert.pem for request interception

        self.session.verify = _CERT_PATH

        # Load cookies from JSON file and build session cookies with the active (first) token.
        # The on-disk format uses a 'tokens' list (multi-token rotation); the session itself
        # uses a single 'token' field set to the active (first) token in the list.
        self._cookies = build_cookies_with_active_token()

        # Scope every credential (JWT, refresh token, x5sec) to *.qwen.ai so
        # none of them leak to third-party hosts. A persisted x5sec also means
        # a fresh process starts pre-verified instead of re-solving the slider.
        apply_qwen_cookies(self.session, self._cookies)
        if get_x5sec():
            Logger.info("Loaded stored x5sec cookie (captcha pre-solved)")
        # The JWT travels as `Authorization: Bearer <token>`. The legacy `token`
        # cookie is still accepted by some endpoints but rejected by
        # /api/v1/auths/ and /api/v2/chats/new, so Bearer is the primary auth.
        self._token = get_active_token()
        self.session.headers.update(build_headers(self._token))
        self.new_chat_url = "https://chat.qwen.ai/api/v2/chats/new"
        self.completion_url = "https://chat.qwen.ai/api/v2/chat/completions"
        
        self.Mode = mode  # Mode: "normal" or "thinking"
        self.model = model  # Configurable model name
        
        
    

    def _request(self, method, url, **kwargs):
        """Centralized request method with standard error handling.

        Refreshes X-Request-Id and Timezone headers on every request to
        avoid server-side request deduplication or stale timezone values.

        Also recovers from expired/invalid access tokens and retries once:
        first by exchanging the refresh token, then (when refresh fails) by
        discarding the active token so the next one in the list becomes
        active. Qwen reports some auth failures as HTTP 200 with
        ``{"success": false, "data": {"code": "unauthorized", ...}}``, so both
        the status code and the JSON body are checked.
        """
        self._ensure_token()
        self.session.headers.update(build_headers(self._token))
        renewed = False
        try:
            response = self.session.request(method, url, **kwargs)
            if response.status_code == 401 and self._renew_or_rotate_token():
                renewed = True
                response = self.session.request(method, url, **kwargs)
            response.raise_for_status()

            unauthorized = _response_is_unauthorized(response)
            if not renewed and unauthorized:
                if self._renew_or_rotate_token():
                    renewed = True
                    response = self.session.request(method, url, **kwargs)
                    response.raise_for_status()
                    unauthorized = _response_is_unauthorized(response)

            if unauthorized:
                raise requests.exceptions.HTTPError(
                    "Token expired and no usable token remains.",
                    response=response,
                )
            return response
        except requests.exceptions.RequestException as e:
            Logger.error(f"API request failed: {e}")
            raise

    def _renew_or_rotate_token(self) -> bool:
        """Recover from an expired/invalid access token.

        Tries the refresh token first (same account, new access token). If
        that fails, discards the active token and adopts the next one, but
        never removes the last remaining token. Returns True when a new token
        was applied and the caller may retry.
        """
        refreshed = refresh_access_token()
        if refreshed and refreshed.get('access_token'):
            Logger.warn(
                "Access token expired; refreshed token, retrying once."
            )
            self._apply_token(refreshed['access_token'])
            return True

        if get_token_count() > 1 and remove_first_token():
            token = get_active_token()
            if token:
                Logger.warn(
                    "Access token expired and refresh failed; rotated to the "
                    "next token, retrying once."
                )
                self._apply_token(token)
                return True
        return False

    def _set_session_cookie(self, name: str, value: str) -> None:
        """Set a session cookie, domain-scoped when the jar supports it.

        ``requests`` jars keep the domain so the credential is only sent to
        *.qwen.ai; plain-dict stand-ins used by tests fall back to item access.
        """
        jar = self.session.cookies
        setter = getattr(jar, 'set', None)
        if callable(setter):
            setter(name, value, domain=X5SEC_DOMAIN)
        else:
            jar[name] = value

    def _drop_session_cookie(self, name: str) -> None:
        """Remove a session cookie, tolerating both jar and dict stand-ins."""
        jar = self.session.cookies
        try:
            jar.clear(domain=X5SEC_DOMAIN, path="/", name=name)
        except (TypeError, KeyError, AttributeError):
            try:
                jar.pop(name, None)
            except (TypeError, AttributeError):
                pass

    def _apply_token(self, token: Optional[str]) -> None:
        """Adopt a (possibly refreshed) access token on the live session."""
        if not token:
            return
        self._token = token
        self.session.headers.update(build_headers(self._token))
        refresh = get_active_refresh_token()
        self._set_session_cookie('token', token)
        if refresh:
            self._set_session_cookie('refresh_token', refresh)
        else:
            # Drop a stale refresh cookie left over from a rotated token.
            self._drop_session_cookie('refresh_token')
        # Keep the snapshot used by the "no token loaded" guards accurate.
        if isinstance(self._cookies, dict):
            self._cookies['token'] = token
            if refresh:
                self._cookies['refresh_token'] = refresh
            else:
                self._cookies.pop('refresh_token', None)

    def _ensure_token(self) -> Optional[str]:
        """Refresh the access token if it is expired, and adopt it on the session.

        Cheap when the token is still valid (local JWT expiry check only).
        """
        token = ensure_valid_access_token()
        if token:
            self._apply_token(token)
        return self._token

    def create_chat(self):
        timestamp_ms = int(time.time() * 1000)

        json_data = {
            'title': 'New Chat',
            'models': [
                self.model,
            ],
            'chat_mode': 'normal',
            'chat_type': 't2t',
            'timestamp': timestamp_ms,
            'project_id': '',
        }

        response = self._request("POST", self.new_chat_url, json=json_data)
        
        chat_id = response.json()['data']['id']
        return chat_id

    def fetch_chats(self):
        """Fetches a list of chat sessions."""
        Logger.info("Fetching chat sessions...")
        params = {
            'page': '1',
            'exclude_project': 'true',
        }
        response = self._request(
            "GET",
            "https://chat.qwen.ai/api/v2/chats/",
            params=params
        )
        chats = response.json()["data"]
        Logger.success(f"Fetched {len(chats)} chat sessions.")
        return chats

    def fetch_all_chats(self):
        """Fetches all chat sessions with full history and messages in a single request.

        Calls the /api/v2/chats/all endpoint which returns every chat belonging to the
        authenticated user, including the complete message history (both user and assistant
        messages, content_list, feature_config, usage stats, etc.) embedded in each chat
        object.  Unlike `fetch_chats`, this endpoint is not paginated and returns the full
        dataset in one response.

        Returns:
            dict: The full JSON response payload from the server, containing:
                - success (bool): Whether the request succeeded
                - request_id (str): Server-side request identifier
                - data (list[dict]): List of chat objects, each containing:
                    - id (str): Chat UUID
                    - user_id (str): Owner UUID
                    - title (str): Chat title
                    - chat (dict): Full chat payload with 'history', 'models', 'messages'
                    - updated_at / created_at (int): Unix timestamps
                    - archived, pinned (bool)
                    - currentId, currentResponseIds, chat_type, etc.

        Raises:
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        Logger.info("Fetching all chats with full history...")
        response = self._request(
            "GET",
            "https://chat.qwen.ai/api/v2/chats/all",
        )
        data = response.json()
        if not data.get("success", False):
            Logger.error(f"fetch_all_chats returned unsuccessful response: {data}")
            raise RuntimeError(
                f"Server returned success=false for /api/v2/chats/all: {data}"
            )
        chats = data.get("data", [])
        Logger.success(
            f"Fetched {len(chats)} chat(s) with full history "
            f"(request_id={data.get('request_id', 'n/a')})."
        )
        return data

    def get_chat_parent_Id(self, chat_session_id):
        """Gets the history messages for a given chat session."""
        Logger.info(f"Fetching chat history for session: {chat_session_id}")
        response = self._request(
            "GET",
           f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
        )
        id= response.json()['data']['currentId']
        Logger.success(f"Fetched history for session: {chat_session_id}")
        return id

    def get_chat_history(self, chat_session_id):
        """Gets the full chat history for a given chat session."""
        Logger.info(f"Fetching chat history for session: {chat_session_id}")
        response = self._request(
            "GET",
            f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
            
        )
        data = response.json()
        Logger.success(f"Fetched history for session: {chat_session_id}")
        return data

    def get_chat_messages(self, chat_session_id):
            """Gets the full chat history for a given chat session."""
            Logger.info(f"Fetching chat history for session: {chat_session_id}")
            response = self._request(
                "GET",
                f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
                
            )
            data = dict(response.json())
            Logger.success(f"Fetched history for session: {chat_session_id}")

            messages=data.get("data")

            data['data']=[messages]

            return data

            
    def delete_chat(self, chat_session_id):
        """Deletes a chat session."""
        Logger.info(f"Deleting chat session: {chat_session_id}")
        response = self._request(
            "DELETE",
            f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
        )
        data = response.json()
        Logger.success(f"Deleted chat session: {chat_session_id}")
        return data

    def delete_all_chats(self) -> dict:
        """Delete all chats belonging to the authenticated user.

        Calls ``DELETE https://chat.qwen.ai/api/v2/chats/`` with no body.
        Expected success response::

            {
              "success": True,
              "request_id": "<uuid>",
              "data": {"status": True},
            }

        Returns:
            dict: The full JSON response payload from the server.

        Raises:
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        Logger.info("Deleting all chat sessions...")
        response = self._request(
            "DELETE",
            "https://chat.qwen.ai/api/v2/chats/",
        )
        data = response.json()
        Logger.success(f"Deleted all chat sessions: {data}")
        return data

    def upload_chat(self, file_or_data) -> dict:
        """Upload a chat to the server.

        Accepts either:
            - file_or_data (str): Path to a JSON file on disk (legacy behavior).
            - file_or_data (dict): In-memory JSON payload (e.g. the full response from
              fetch_all_chats).  The dict is serialized to bytes in memory and uploaded
              without touching the filesystem.

        Raises:
            FileNotFoundError: If a path is provided and the file does not exist.
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        import io

        if isinstance(file_or_data, dict):
            Logger.info("Uploading chat from in-memory JSON data...")
            json_bytes = json.dumps(file_or_data, ensure_ascii=False).encode('utf-8')
            file_obj = io.BytesIO(json_bytes)
            file_name = 'upload.json'
            files = {'file': (file_name, file_obj, 'application/json')}
            owns_file = True
        else:
            file_path = file_or_data
            Logger.info(f"Uploading chat from: {file_path}")
            file_name = os.path.basename(file_path)
            file_obj = open(file_path, 'rb')
            files = {'file': (file_name, file_obj, 'application/json')}
            owns_file = True

        try:
            # Refresh per-request headers (unique X-Request-Id, current Timezone)
            # and renew the access token first if it has expired.
            self._ensure_token()
            self.session.headers.update(build_headers(self._token))
            # Set Content-Type to None to override the session-level default
            # and let requests auto-set the multipart/form-data boundary
            headers = {'Content-Type': None}
            response = self.session.post(
                'https://chat.qwen.ai/api/v2/chats/import',
                files=files,
                headers=headers,
            )
            response.raise_for_status()
        finally:
            if owns_file:
                file_obj.close()

        data = response.json()
        Logger.success(f"Chat uploaded: {data}")
        return data

    def upload_image(self, file_path: str) -> dict:
        """
        Upload an image via the OSS file-upload pipeline (STS token) and
        return a file object compatible with the `files` array in
        send_prompt messages.  The image is uploaded with filetype='image'
        so the server treats it as a vision attachment.

        Raises:
            FileNotFoundError: If the image file does not exist.
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"Image file not found: {file_path}")

        filename = os.path.basename(file_path)
        filesize = os.path.getsize(file_path)

        with open(file_path, 'rb') as f:
            file_data = f.read()

        # Determine MIME type from file extension
        ext = os.path.splitext(filename)[1].lower()
        content_type = IMAGE_CONTENT_TYPES.get(ext, 'image/jpeg')

        Logger.info(f"Uploading image for chat: {file_path} ({filesize} bytes, {content_type})")

        # Get STS token with filetype='image'
        sts_data = _get_sts_token(filename, filesize, filetype='image')

        # Upload binary data to OSS
        _upload_to_oss(sts_data, file_data, content_type=content_type)

        # Extract file_id from object_path: {user_id}/{file_id}_{filename}
        object_path = sts_data['file_path']
        path_filename = object_path.split('/')[-1]
        file_id = path_filename.replace(f"_{filename}", "")

        item_id = str(uuid.uuid4())
        upload_task_id = str(uuid.uuid4())[:16]
        now_ms = int(time.time() * 1000)
        url = sts_data.get('file_url', '')

        file_obj = {
            "type": "image",
            "file": {
                "created_at": now_ms,
                "data": {},
                "filename": filename,
                "hash": None,
                "id": file_id,
                "user_id": sts_data.get('user_id', ''),
                "meta": {
                    "name": filename,
                    "size": filesize,
                    "content_type": content_type,
                },
                "update_at": now_ms,
                "lastModified": now_ms,
                "name": filename,
                "webkitRelativePath": "",
                "size": filesize,
                "type": content_type,
            },
            "id": file_id,
            "url": url,
            "name": filename,
            "collection_name": "",
            "progress": 0,
            "status": "uploaded",
            "greenNet": "success",
            "size": filesize,
            "error": "",
            "itemId": item_id,
            "file_type": content_type,
            "showType": "image",
            "file_class": "vision",
            "uploadTaskId": upload_task_id,
        }

        Logger.success(f"Image uploaded: {filename} -> {url}")
        return file_obj
    
    def close(self):
        """Close the underlying HTTP session to release resources."""
        if self.session:
            self.session.close()

    def StopSendingPrompt(self,chat_id,parent_message_id):
        params = {
            'chat_id': chat_id,
        }

        json_data = {
            'chat_id': chat_id,
            'response_id': parent_message_id,
        }

        response = self._request("POST",'https://chat.qwen.ai/api/v2/chat/completions/stop',
            params=params,
            json=json_data)
        
        # Logger.error(json.dumps(response.json())+f"\n {chat_id} ; {parent_message_id}")
        
        # return response.json()['success']


    def send_prompt(self, prompt, chat_id, parent_message_id=None, files=None):
        if files:
            Logger.info(f"send_prompt: attaching {len(files)} file(s) to message payload")

        if self.Mode=="thinking":
            feature_config = {
                'thinking_enabled': True,
                'output_schema': 'phase',
                'research_mode': 'normal',
                'auto_thinking': True,
                'thinking_mode': 'Thinking',
                'thinking_format': 'summary',
                'auto_search': True,
            }
        else:
            feature_config = {
                "thinking_enabled": False,
                "output_schema": "phase",
                "research_mode": "normal",
                "auto_thinking": False,
                "thinking_mode": "Fast",
                "auto_search": True
            }

        params = {
            'chat_id': chat_id,
            
        }
        timestamp = int(time.time())



        json_data = {
            'stream': True,
            'version': '2.1',
            'incremental_output': True,
            'chat_id': chat_id,
            'chat_mode': 'normal',
            'model': self.model,
            'parent_id': parent_message_id,
            'messages': [
                {
                    'fid': str(uuid.uuid4()),
                    'parentId': parent_message_id,
                    'childrenIds': [
                        str(uuid.uuid4()),
                    ],
                    'role': 'user',
                    'content': prompt,
                    'user_action': 'chat',
                    'files': files if files else [],
                    'timestamp': timestamp,
                    'models': [
                        self.model,
                    ],
                    'chat_type': 't2t',
                    'feature_config': feature_config,
                    'extra': {
                        'meta': {
                            'subChatType': 't2t',
                        },
                    },
                    'sub_chat_type': 't2t',
                },
            ],
            'timestamp': timestamp+1,
        }

        def _post_stream():
            return self.session.post(
                'https://chat.qwen.ai/api/v2/chat/completions',
                params=params,
                json=json_data,
                stream=True,
            )

        self._ensure_token()
        self.session.headers.update(build_headers(self._token))
        stream = _post_stream()

        renewed = False
        if stream.status_code == 401 and self._renew_or_rotate_token():
            # Expired/invalid access token: renew once and resend the same payload.
            renewed = True
            stream = _post_stream()

        content_type = stream.headers.get("Content-Type", "")

        if "application/json" in content_type:
            data = stream.json()
            if _is_unauthorized_payload(data):
                # Qwen can report an expired token as HTTP 200 + success=false.
                if not renewed and self._renew_or_rotate_token():
                    renewed = True
                    stream = _post_stream()
                    content_type = stream.headers.get("Content-Type", "")
                    if "application/json" not in content_type:
                        return stream
                    data = stream.json()
                if _is_unauthorized_payload(data):
                    data_block = (
                        data.get("data") if isinstance(data.get("data"), dict) else {}
                    )
                    return {
                        "error": "unauthorized",
                        "code": data_block.get("code", "unauthorized"),
                        "details": data_block.get("details", ""),
                        "raw": data,
                    }
            Logger.error(f"send_prompt error: {json.dumps(data)}")
            if 'ret' in data:
                return {"error":"captcha","url":data.get("data").get("url")}
            # Any other JSON body is an error envelope, not a stream. Returning the
            # raw Response here made the caller parse an error payload as SSE and
            # silently finish with "0 answer char(s)".
            code = (data.get("data") or {}).get("code", "unknown_error")
            details = (data.get("data") or {}).get("details", "")
            return {"error": "api", "code": code, "details": details, "raw": data}
        return stream
    
    def Me(self):
        response = self._request("GET",'https://chat.qwen.ai/api/v1/auths/')

        jsonD=response.json()

        return jsonD

    def update_system_prompt(self, instruction: str) -> dict:
        """Update the user's system prompt / personalization instruction."""
        json_data = {
            'personalization': {
                'name': '',
                'description': '',
                'instruction': instruction,
            },
        }
        response = self._request(
            "POST",
            'https://chat.qwen.ai/api/v2/users/user/settings/update',
            json=json_data,
        )
        return response.json()

    def update_settings(self) -> dict:
            
        json_data = {
            'tools_enabled': {
                'web_extractor': False,
                'web_search_image': False,
                'web_search': False,
                'image_gen_tool': False,
                'code_interpreter': False,
                'history_retriever': False,
                'image_edit_tool': False,
                'bio': False,
                'image_zoom_in_tool': False,
            },
        }
        response = self._request(
            "POST",
            'https://chat.qwen.ai/api/v2/users/user/settings/update',
            json=json_data,
        )
        return response.json()
        


# ---------------------------------------------------------------------------
# System prompt resolution (single source of truth)
# ---------------------------------------------------------------------------
# Canonical mapping of user choices (from /update_system_prompt) to files.
# UI (app/app.py), rotation (agent_wrapper.py) and account creation
# (qwen_account_creator.py) must all resolve through these helpers so the
# remembered choice survives token rotation and new accounts.
SYSTEM_PROMPT_FILES = {
    "1": "system_software_engineer.md",
    "2": "system_cyber_security.md",
    "software_engineer": "system_software_engineer.md",
    "cyber_security": "system_cyber_security.md",
}

DEFAULT_SYSTEM_PROMPT_CHOICE = "1"


def get_system_prompt_filename(choice=None) -> str:
    """Return the prompt filename for a user choice, falling back to default."""
    if choice is None:
        return SYSTEM_PROMPT_FILES[DEFAULT_SYSTEM_PROMPT_CHOICE]
    key = str(choice).lower().strip()
    return SYSTEM_PROMPT_FILES.get(key, SYSTEM_PROMPT_FILES[DEFAULT_SYSTEM_PROMPT_CHOICE])


def get_system_prompt_path(choice=None) -> Path:
    """Return the absolute prompt path under _BASE for a user choice."""
    return Path(_BASE) / get_system_prompt_filename(choice)


def load_system_prompt_by_choice(choice=None) -> str:
    """Load the system prompt for a user choice. Raises FileNotFoundError if missing."""
    path = get_system_prompt_path(choice)
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


# Header for the MCP section appended to the system prompt. Kept next to the
# composer so the wording and the section can never drift apart.
MCP_SYSTEM_PROMPT_HEADER = "## MCP TOOLS (LIVE)"

MCP_SYSTEM_PROMPT_INTRO = (
    "These tools come from MCP servers connected to this client. Call them "
    "exactly like built-in tools using the full mcp__<server>__<tool> name. "
    "Arguments show their type plus a short hint or the allowed values in "
    "parentheses; optional arguments are marked with '?'. Read the hint before "
    "building a value: servers often require a specific ID format, and a wrong "
    "format fails with an unhelpful error such as 'Requested entity was not "
    "found'. When a hint is truncated or ambiguous, call a read-only lookup tool "
    "(for example get_*/list_* ) to obtain the exact identifier instead of "
    "guessing or reusing a value another tool returned under a different name. "
    "Tools marked [read-only] never modify state. Only the names listed here "
    "exist: never invent one. If a call returns error_code MCP_SERVER_DOWN or "
    "MCP_NOT_STARTED the server is unreachable, so fall back to a built-in tool "
    "instead of retrying. A result with a 'note' saying the result is empty "
    "means the server found nothing - do not repeat the identical call. This "
    "list is refreshed by /mcp reload; after a reload the names below may be "
    "out of date until the next prompt."
)


def compose_system_prompt(choice=None, catalog: Optional[str] = None) -> str:
    """Return the base persona prompt plus a live MCP tool section.

    ``catalog`` defaults to the running manager's catalogue, so every caller
    (startup, /update_system_prompt, token rotation, /register_account, /mcp)
    produces byte-identical output for the same server set. When no MCP server
    is running the result is exactly the base prompt file.
    """
    base = load_system_prompt_by_choice(choice)

    if catalog is None:
        try:
            from app.agent.mcp_client import get_mcp_manager
            manager = get_mcp_manager()
            catalog = manager.catalog() if manager.started else ""
        except Exception as exc:  # noqa: BLE001 - a prompt must always load
            Logger.warn(f"Could not read MCP catalog for the system prompt: {exc}")
            catalog = ""

    catalog = (catalog or "").strip()
    if not catalog:
        return base

    return f"{base.rstrip()}\n\n{MCP_SYSTEM_PROMPT_HEADER}\n\n{MCP_SYSTEM_PROMPT_INTRO}\n\n{catalog}\n"


def mcp_prompt_signature(catalog: Optional[str] = None) -> str:
    """Stable fingerprint of the MCP tool set, used to skip redundant uploads.

    Returns an empty string when no catalog is available, so "no MCP tools"
    has a single well-defined signature.
    """
    if catalog is None:
        try:
            from app.agent.mcp_client import get_mcp_manager
            manager = get_mcp_manager()
            catalog = manager.catalog() if manager.started else ""
        except Exception:  # noqa: BLE001
            catalog = ""
    catalog = (catalog or "").strip()
    if not catalog:
        return ""
    return hashlib.sha256(catalog.encode("utf-8")).hexdigest()[:16]


def load_system_prompt(path: str = "system_qwen.md") -> str:
    """Loads the system prompt from the specified file.

    Kept for backward compatibility. The legacy default ``system_qwen.md``
    no longer exists on disk; when requested (or when the path does not
    exist), fall back to the default choice file so auto-paths keep working.
    """
    candidate = Path(path)
    if not candidate.is_absolute():
        # Resolve legacy relative paths against _BASE for determinism.
        candidate = Path(_BASE) / path
    if candidate.exists():
        with open(candidate, "r", encoding="utf-8") as f:
            return f.read()
    # Legacy/fallback: use the default choice file.
    return load_system_prompt_by_choice()


def create_client(mode="normal", model="qwen3.8-max") -> QwenClient:
    """Creates and configures a QwenClient using cookies from JSON and constant headers."""
    return QwenClient(model=model, mode=mode)


EXPECTED_TOOLS=[
  {
    "tool": "current_path",
    "arguments": {}
  },
  {
    "tool": "list_directory",
    "arguments": {
      "path": "string"
    }
  },
  {
    "tool": "glob",
    "arguments": {
      "pattern": "string",
      "path": "string (optional)"
    }
  },
  {
    "tool": "grep_search",
    "arguments": {
      "pattern": "string",
      "path": "string (optional)",
      "include": "string (optional)"
    }
  },
  {
      "tool": "read_file",
      "arguments": {
          "path": "string",
          "start_line": "integer (optional)",
          "end_line": "integer (optional)"
      }
  },
  {
    "tool": "replace",
    "arguments": {
      "path": "string",
      "search": "string",
      "replace": "string"
    }
  },
  {
    "tool": "write_file",
    "arguments": {
      "path": "string",
      "content": "string"
    }
  },
  {
  "tool": "run_shell_command",
  "arguments": {
  "command": "string",
  "cwd": "string (optional)",
  "timeout": "integer (optional)",
  "background": "boolean (optional)"
  }
  },
  {
  "tool": "code_interpreter",
  "arguments": {
  "code": "string",
  "timeout": "integer (optional)"
  }
  },
  {
    "tool": "list_background_processes",
    "arguments": {}
  },
  {
    "tool": "read_background_output",
    "arguments": {
      "id": "string"
    }
  },
  {
    "tool": "kill_process",
    "arguments": {
      "id": "string"
    }
  },
  {
    "tool": "google_web_search",
    "arguments": {
      "query": "string"
    }
  },
  {
    "tool": "web_fetch",
    "arguments": {
      "url": "string"
    }
  },
  {
    "tool": "ask_questions",
    "arguments": {
      "questions": "array of {question: string, options: string[]} (1+ questions, 1+ options each)"
    }
  },
  {
    "tool": "todos",
    "arguments": {
      "todos": "array of {content: string, status: pending|in_progress|completed, verification?: string} (full list replacement per call; verification required on newly completed items)"
    }
  },
  {
    "tool": "user_response",
    "arguments": {
      "description": "string"
    }
  }
]


def get_expected_tools() -> list:
    """Return the built-in tool catalogue plus any live MCP tools.

    MCP entries are appended from the running manager so the no-action retry
    hint advertises them without duplicating a static list. When no MCP server
    is running this is exactly ``EXPECTED_TOOLS``.
    """
    tools = list(EXPECTED_TOOLS)
    try:
        manager = get_mcp_manager()
        if manager.started:
            for info in manager.list_tools().values():
                tools.append(
                    {
                        "tool": info.qualified_name,
                        "arguments": info.input_schema or {},
                    }
                )
    except Exception as exc:  # noqa: BLE001 - never break the retry hint
        Logger.warn(f"Could not append MCP tools to the expected-tool list: {exc}")
    return tools




# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------

def execute_tool(name: str, arguments: dict):
    """Executes a tool by name with the provided arguments."""
    # Security: Validate file paths to prevent path traversal
    if name in ('read_file', 'write_file', 'replace', 'list_directory', 'run_shell_command', 'glob', 'grep_search'):
        if 'path' in arguments or 'cwd' in arguments:
            # Use cached workspace path to avoid repeated os.path.abspath
            workspace_path = _get_workspace_path()

            # Determine the target path to validate
            if name == 'run_shell_command':
                target_cwd = arguments.get('cwd', '.')
                target_path = os.path.abspath(os.path.join(CURRENT_PATH, target_cwd))
            else:
                target_path = os.path.abspath(os.path.join(CURRENT_PATH, arguments.get('path', '.')))
            
            # Fast prefix check before expensive commonpath call
            # Normalize both paths with trailing separator for accurate prefix matching
            norm_target = target_path.rstrip(os.sep) + os.sep
            norm_workspace = workspace_path.rstrip(os.sep) + os.sep
            
            if not norm_target.startswith(norm_workspace) and target_path != workspace_path:
                # Double-check with commonpath for edge cases (symlinks, case sensitivity)
                try:
                    common = os.path.commonpath([target_path, workspace_path])
                    if common != workspace_path:
                        error_msg = "Path traversal detected: path must be within workspace directory"
                        Logger.error(f"Tool '{name}' blocked: {error_msg} (path={arguments.get('path', arguments.get('cwd', ''))})")
                        if name == "read_file":
                            return {
                                "status": "error",
                                "tool": name,
                                "error": {
                                    "code": "PATH_TRAVERSAL",
                                    "message": error_msg
                                }
                            }
                        return {
                            "status": "error",
                            "tool": name,
                            "result": {
                                "path": arguments.get('path', arguments.get('cwd', '')),
                                "error_msg": error_msg
                            }
                        }
                except ValueError:
                    error_msg = "Path traversal detected: path must be within workspace directory"
                    Logger.error(f"Tool '{name}' blocked: {error_msg} (path={arguments.get('path', arguments.get('cwd', ''))})")
                    if name == "read_file":
                        return {
                            "status": "error",
                            "tool": name,
                            "error": {
                                "code": "PATH_TRAVERSAL",
                                "message": error_msg
                            }
                        }
                    return {
                        "status": "error",
                        "tool": name,
                        "result": {
                            "path": arguments.get('path', arguments.get('cwd', '')),
                            "error_msg": error_msg
                        }
                    }
    
    try:
        if name == "code_interpreter":
            return _handle_code_interpreter(arguments)
        elif name == "run_shell_command":
            return _handle_shell_command(arguments)
                
        elif name=="current_path":
            return {
                    "status": "success",
                    "tool": "current_path",
                    "result": {
                        "path": CURRENT_PATH
                    },
                }

        elif name == "list_directory":
            try:
                target_path = os.path.join(CURRENT_PATH, arguments['path'])
                entries = os.listdir(target_path)
                return {
                    "status": "success",
                    "tool": "list_directory",
                    "path": arguments['path'],
                    "result": {
                        "entries": entries
                    }
                }
            except PermissionError as e:
                Logger.error(f"Tool 'list_directory' failed: Permission denied for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "list_directory",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"Permission denied: {e}"
                    }
                }
            except FileNotFoundError as e:
                Logger.error(f"Tool 'list_directory' failed: Directory not found path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "list_directory",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"Directory not found: {e}"
                    }
                }
        
        elif name=="search_file" or name=="glob":
            try:
                matches = []
                search_path = os.path.join(CURRENT_PATH, arguments.get('path', '.'))
                pattern = arguments['pattern']
                full_pattern = os.path.join(search_path, pattern)
                for match in glob_module.glob(full_pattern, recursive=True):
                    matches.append(os.path.relpath(match, CURRENT_PATH))
                return {
                    "status": "success",
                    "tool": name,
                    "path": arguments.get('path', '.'),
                    "result": {
                        "pattern": pattern,
                        "matches": matches
                    }
                }
            except PermissionError as e:
                Logger.error(f"Tool '{name}' failed: Permission denied for path={arguments.get('path', '.')} ({e})")
                return {
                    "status": "error",
                    "tool": name,
                    "path": arguments.get('path', '.'),
                    "result": {
                        "path": arguments.get('path', '.'),
                        "error_msg": f"Permission denied: {e}"
                    }
                }
            except FileNotFoundError as e:
                Logger.error(f"Tool '{name}' failed: Directory not found path={arguments.get('path', '.')} ({e})")
                return {
                    "status": "error",
                    "tool": name,
                    "path": arguments.get('path', '.'),
                    "result": {
                        "path": arguments.get('path', '.'),
                        "error_msg": f"Directory not found: {e}"
                    }
                }

        elif name=="grep_search":
            try:
                results = []
                search_path = os.path.join(CURRENT_PATH, arguments.get('path', '.'))
                # Use cached compiled pattern to avoid recompilation on repeated searches
                pattern = _get_compiled_pattern(arguments['pattern'])
                include = arguments.get('include', '*')
                # Pre-compute relpath base to avoid repeated string operations
                current_path_norm = CURRENT_PATH
                max_results = 500  # Cap results to prevent memory issues on large codebases

                # If search_path is a file, search it directly instead of globbing
                if os.path.isfile(search_path):
                    try:
                        with open(search_path, 'r', encoding='utf-8', errors='ignore') as f:
                            rel_file = os.path.relpath(search_path, current_path_norm)
                            for line_num, line in enumerate(f, 1):
                                if pattern.search(line):
                                    results.append({
                                        "file": rel_file,
                                        "line": line_num,
                                        "content": line.rstrip()
                                    })
                                    if len(results) >= max_results:
                                        break
                    except (PermissionError, UnicodeDecodeError):
                        pass
                else:
                    full_pattern = os.path.join(search_path, '**', include)
                    for filepath in glob_module.glob(full_pattern, recursive=True):
                        if os.path.isfile(filepath):
                            try:
                                with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                                    rel_file = os.path.relpath(filepath, current_path_norm)
                                    for line_num, line in enumerate(f, 1):
                                        if pattern.search(line):
                                            results.append({
                                                "file": rel_file,
                                                "line": line_num,
                                                "content": line.rstrip()
                                            })
                                            if len(results) >= max_results:
                                                break
                            except (PermissionError, UnicodeDecodeError):
                                continue
                        if len(results) >= max_results:
                            break
                return {
                    "status": "success",
                    "tool": "grep_search",
                    "result": {
                        "results": results
                    }
                }
            except Exception as e:
                Logger.error(f"Tool 'grep_search' failed: {e}")
                return {
                    "status": "error",
                    "tool": "grep_search",
                    "result": {
                        "error_msg": str(e)
                    }
                }

        elif name=="list_background_processes":
            return _handle_list_background_processes()

        elif name=="read_background_output":
            return _handle_read_background_output(arguments)

        elif name=="kill_process":
            return _handle_kill_process(arguments)

        elif name=="google_web_search":
            try:
                query = arguments['query']
                # Use DuckDuckGo HTML search as fallback (no API key needed)
                search_url = f"https://html.duckduckgo.com/html/?q={requests.utils.quote(query)}"
                resp = requests.get(search_url, timeout=30, headers={'User-Agent': 'Mozilla/5.0'}, verify=_CERT_PATH)
                results = []
                # Simple parsing of DDG HTML results - parser class defined at module level for reuse
                parser = _DDGParser()
                parser.feed(resp.text)
                results = [{'title': r['title'], 'url': r['url'], 'snippet': ''} for r in parser.results[:10]]
                return {
                    "status": "success",
                    "tool": "google_web_search",
                    "result": {
                        "results": results
                    }
                }
            except Exception as e:
                Logger.error(f"Tool 'google_web_search' failed: {e}")
                return {
                    "status": "error",
                    "tool": "google_web_search",
                    "result": {
                        "error_msg": str(e)
                    }
                }

        elif name=="web_fetch":
            try:
                resp = requests.get(arguments['url'], timeout=30, verify=_CERT_PATH)
                return {
                    "status": "success",
                    "tool": "web_fetch",
                    "result": {
                        # NOTE: returned untruncated; callers must handle large pages.
                        "content": resp.text,
                        "status_code": resp.status_code
                    }
                }
            except Exception as e:
                Logger.error(f"Tool 'web_fetch' failed: {e}")
                return {
                    "status": "error",
                    "tool": "web_fetch",
                    "result": {
                        "error_msg": str(e)
                    }
                }

        elif name == "write_file":
            try:
                file_path = Path(os.path.join(CURRENT_PATH, arguments['path']))
                file_path.parent.mkdir(parents=True, exist_ok=True)

                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(arguments["content"])

                return {
                    "status": "success",
                    "tool": "write_file",
                    "path": arguments['path'],
                    "result": {
                        "path": arguments['path']
                    }
                }
            except PermissionError as e:
                Logger.error(f"Tool 'write_file' failed: Permission denied for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "write_file",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"Permission denied: {e}"
                    }
                }
            except OSError as e:
                Logger.error(f"Tool 'write_file' failed: OS error for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "write_file",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"OS error writing file: {e}"
                    }
                }

        elif name == "read_file":
            try:
                file_path = os.path.join(CURRENT_PATH, arguments['path'])
                # Validate line range arguments
                start_line = arguments.get('start_line')
                end_line = arguments.get('end_line')
                if start_line is not None:
                    try:
                        start_line = int(start_line)
                    except (ValueError, TypeError):
                        return {
                            "status": "error",
                            "tool": "read_file",
                            "error": {
                                "code": "INVALID_LINE_RANGE",
                                "message": f"start_line must be an integer, got: {start_line!r}"
                            }
                        }
                    if start_line < 1:
                        return {
                            "status": "error",
                            "tool": "read_file",
                            "error": {
                                "code": "INVALID_LINE_RANGE",
                                "message": "start_line must be >= 1."
                            }
                        }
                if end_line is not None:
                    try:
                        end_line = int(end_line)
                    except (ValueError, TypeError):
                        return {
                            "status": "error",
                            "tool": "read_file",
                            "error": {
                                "code": "INVALID_LINE_RANGE",
                                "message": f"end_line must be an integer, got: {end_line!r}"
                            }
                        }
                    if end_line < 1:
                        return {
                            "status": "error",
                            "tool": "read_file",
                            "error": {
                                "code": "INVALID_LINE_RANGE",
                                "message": "end_line must be >= 1."
                            }
                        }
                if start_line is not None and end_line is not None and end_line < start_line:
                    return {
                        "status": "error",
                        "tool": "read_file",
                        "error": {
                            "code": "INVALID_LINE_RANGE",
                            "message": "start_line must be less than or equal to end_line."
                        }
                    }
                # Count total lines with chunked reads (memory-safe) instead of
                # loading the entire file via readlines(). Text mode with universal
                # newlines keeps line semantics identical to readlines() and
                # surfaces UnicodeDecodeError the same way.
                _COUNT_CHUNK = 65536
                newline_count = 0
                last_char = ''
                with open(file_path, encoding="utf-8") as f:
                    while True:
                        chunk = f.read(_COUNT_CHUNK)
                        if not chunk:
                            break
                        newline_count += chunk.count('\n')
                        last_char = chunk[-1]
                total_lines = newline_count + (1 if last_char and last_char != '\n' else 0)
                # Determine effective range
                if start_line is None:
                    start_line = 1
                range_end = min(end_line, total_lines) if end_line is not None else total_lines
                # Clamp start_line to file bounds
                if start_line > total_lines:
                    # Requested range is beyond EOF - return empty content
                    return {
                        "status": "success",
                        "tool": "read_file",
                        "result": {
                            "path": arguments['path'],
                            "content": "",
                            "start_line": start_line,
                            "end_line": start_line,
                            "total_lines": total_lines,
                            "truncated": False
                        }
                    }
                # Stream only the requested lines and stop accumulating once the
                # serialized result would exceed the 100 KB cap. This avoids holding
                # the whole file in memory in a single pass (the old 20 KB
                # halving loop was removed).
                MAX_RESULT_SIZE_KB = 100
                max_bytes = MAX_RESULT_SIZE_KB * 1024
                # Fixed envelope overhead (result object with empty content)
                base_bytes = len(json.dumps({
                    "status": "success",
                    "tool": "read_file",
                    "result": {
                        "path": arguments['path'],
                        "content": "",
                        "start_line": start_line,
                        "end_line": range_end,
                        "total_lines": total_lines,
                        "truncated": False
                    }
                }).encode('utf-8'))
                selected_lines = []
                used_bytes = base_bytes
                with open(file_path, encoding="utf-8") as f:
                    for line in itertools.islice(f, start_line - 1, range_end):
                        line_bytes = len(json.dumps(line).encode('utf-8'))
                        if selected_lines and used_bytes + line_bytes > max_bytes:
                            break
                        selected_lines.append(line)
                        used_bytes += line_bytes
                effective_end = start_line + len(selected_lines) - 1
                content_str = "".join(selected_lines)
                truncated = effective_end < total_lines

                return {
                    "status": "success",
                    "tool": "read_file",
                    "result": {
                        "path": arguments['path'],
                        "content": content_str,
                        "start_line": start_line,
                        "end_line": effective_end,
                        "total_lines": total_lines,
                        "truncated": truncated
                    }
                }
            except FileNotFoundError:
                Logger.error(f"Tool 'read_file' failed: File not found path={arguments['path']}")
                return {
                    "status": "error",
                    "tool": "read_file",
                    "error": {
                        "code": "FILE_NOT_FOUND",
                        "message": f"File '{arguments['path']}' does not exist."
                    }
                }
            except PermissionError:
                Logger.error(f"Tool 'read_file' failed: Permission denied for path={arguments['path']}")
                return {
                    "status": "error",
                    "tool": "read_file",
                    "error": {
                        "code": "PERMISSION_DENIED",
                        "message": f"Permission denied while reading '{arguments['path']}'."
                    }
                }
            except UnicodeDecodeError:
                Logger.error(f"Tool 'read_file' failed: Invalid UTF-8 for path={arguments['path']}")
                return {
                    "status": "error",
                    "tool": "read_file",
                    "error": {
                        "code": "INVALID_ENCODING",
                        "message": f"File '{arguments['path']}' is not valid UTF-8 text."
                    }
                }
            
        
            
        elif name=="replace":
            edit_result = _edit_file(
                file_path=os.path.join(CURRENT_PATH, arguments['path']),
                search=arguments['search'],
                replace=arguments['replace'],
                operation="replace"
            )
            if edit_result.success:
                result_data = {
                    "replacements_made": 1,
                    "match_type": edit_result.match_type,
                    "confidence": edit_result.confidence
                }
                if edit_result.diff_preview:
                    result_data["diff_preview"] = edit_result.diff_preview
                if edit_result.lines_added > 0:
                    result_data["lines_added"] = edit_result.lines_added
                if edit_result.lines_removed > 0:
                    result_data["lines_removed"] = edit_result.lines_removed
                if edit_result.start_line is not None:
                    result_data["start_line"] = edit_result.start_line
                if edit_result.end_line is not None:
                    result_data["end_line"] = edit_result.end_line
                return {
                    "status": "success",
                    "tool": "replace",
                    "path": arguments['path'],
                    "result": result_data
                }
            else:
                Logger.error(f"Tool 'replace' failed: {edit_result.error} - {edit_result.message} (path={arguments['path']}, match_count={edit_result.match_count})")
                error_result = {
                    "error_msg": edit_result.message or "Target code not found.",
                    "error_type": edit_result.error
                }
                if edit_result.hint:
                    error_result["hint"] = edit_result.hint
                if edit_result.suggested_action:
                    error_result["suggested_action"] = edit_result.suggested_action
                if edit_result.match_count > 0:
                    error_result["match_count"] = edit_result.match_count
                if edit_result.candidates:
                    error_result["candidates"] = edit_result.candidates
                return {
                    "status": "error",
                    "tool": "replace",
                    "path": arguments['path'],
                    "result": error_result
                }
        elif is_mcp_tool(name):
            # MCP tools are namespaced mcp__<server>__<tool> and dispatched to
            # their server. They are deliberately excluded from the workspace
            # path jail above: the server owns its own sandboxing, which is
            # scoped by config/mcp.json (allow_outside_workspace).
            Logger.tool(name, arguments)
            result = call_mcp_tool(name, arguments)
            Logger.tool_result(name, result)
            return result
        else:
            Logger.error(f"Tool execution failed: Unknown tool '{name}' with args={arguments}")
            return {
                    "status": "error",
                    "tool": "unknown tool",
                    "result":{
                        "tool":name,
                        "args":arguments
                    }
                    }

    except Exception as e:
        Logger.error(f"Tool '{name}' failed with unexpected exception: {e} (args={arguments})")
        return {
            "status": "error",
            "tool": name,
            "result": {
                "error_msg": str(e)
            }
        }
