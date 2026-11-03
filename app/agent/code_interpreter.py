"""code_interpreter tool: execute Python code via ``python -c``."""
from __future__ import annotations

import subprocess

from app.agent import workspace
from app.agent.logger import Logger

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
            cwd=workspace.CURRENT_PATH,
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
