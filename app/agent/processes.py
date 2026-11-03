"""Shell command execution and background-process lifecycle management."""
from __future__ import annotations

import os
import shlex
import shutil
import subprocess
import threading
import uuid

from app.agent.logger import Logger
from app.agent.workspace import _resolve_cwd

# Background process tracking
BACKGROUND_PROCESSES = {}
_ACTIVE_FOREGROUND_PROCESS = None  # Tracks the currently running foreground subprocess

# Cache for shutil.which results to avoid repeated filesystem lookups
_WHICH_CACHE = {}
_state_lock = threading.Lock()

def _which_cached(cmd):
    """Cached version of shutil.which to avoid repeated PATH lookups (thread-safe)."""
    with _state_lock:
        if cmd not in _WHICH_CACHE:
            _WHICH_CACHE[cmd] = shutil.which(cmd)
        return _WHICH_CACHE[cmd]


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
