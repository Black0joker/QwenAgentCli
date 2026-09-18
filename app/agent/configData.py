import json
import os
import sys
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

# Cookie JSON file path
# When running as a PyInstaller bundle, use the exe's directory for writable config.
# Otherwise (development), use the project root config folder.
if getattr(sys, 'frozen', False):
    # Running as compiled executable
    _BASE_DIR = Path(sys.executable).parent
else:
    # Running in development
    _BASE_DIR = Path(__file__).parent.parent.parent

COOKIE_FILE = _BASE_DIR / "config" / "cookies.json"

# Ensure the config directory and cookies.json file exist
if not COOKIE_FILE.exists():
    COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(COOKIE_FILE, 'w', encoding='utf-8') as f:
        json.dump({}, f, indent=2)


def _build_timezone_string() -> str:
    """Build a timezone string matching the format expected by the API.

    Example output: 'Thu Aug 13 2026 14:30:00 GMT+0300'
    """
    now = datetime.now().astimezone()
    utc_offset = now.utcoffset()
    if utc_offset is None:
        offset_str = "GMT+0000"
    else:
        total_seconds = int(utc_offset.total_seconds())
        sign = "+" if total_seconds >= 0 else "-"
        total_seconds = abs(total_seconds)
        hours, remainder = divmod(total_seconds, 3600)
        minutes = remainder // 60
        offset_str = f"GMT{sign}{hours:02d}{minutes:02d}"
    return now.strftime(f"%a %b %d %Y %H:%M:%S {offset_str}")


# Static header values that do not change between requests
_STATIC_HEADERS = {
    'Host': 'chat.qwen.ai',
    'Pragma': 'no-cache',
    'Cache-Control': 'no-cache',
    'sec-ch-ua-platform': '"Windows"',
    'X-Accel-Buffering': 'no',
    'Accept-Language': 'en-US,en;q=0.9',
    'sec-ch-ua': '"Not;A=Brand";v="8", "Chromium";v="150", "Brave";v="150"',
    'sec-ch-ua-mobile': '?0',
    'source': 'web',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36',
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    'Version': '0.2.74',
    'bx-v': '2.5.36',
    'Sec-GPC': '1',
    'Origin': 'https://chat.qwen.ai',
    'Sec-Fetch-Site': 'same-origin',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Dest': 'empty',
}


def build_headers() -> dict:
    """Build a fresh headers dict with a unique X-Request-Id and current Timezone.

    Must be called per-request (or per-session) to avoid reusing stale
    request IDs and outdated timezone strings.
    """
    headers = dict(_STATIC_HEADERS)
    headers['X-Request-Id'] = str(uuid.uuid4())
    headers['Timezone'] = _build_timezone_string()
    return headers


def load_cookies() -> dict:
    """Load cookies from JSON file. Returns empty dict if file doesn't exist."""
    COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if COOKIE_FILE.exists():
        with open(COOKIE_FILE, 'r', encoding='utf-8') as f:
            return json.load(f)
    return {}


def save_cookies(cookies_dict: dict) -> bool:
    """Save cookies to JSON file. Returns True on success."""
    try:
        COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(COOKIE_FILE, 'w', encoding='utf-8') as f:
            json.dump(cookies_dict, f, indent=2)
        return True
    except IOError:
        return False


def get_active_token() -> Optional[str]:
    """Get the first active token from cookies.

    Supports both the new 'tokens' list structure and the legacy 'token' field.
    Returns None if no token is available.
    """
    cookies = load_cookies()
    tokens = cookies.get('tokens')
    if isinstance(tokens, list) and tokens:
        return tokens[0]
    # Fallback to legacy 'token' field
    legacy = cookies.get('token')
    if legacy:
        return legacy
    return None


def remove_first_token() -> bool:
    """Remove (delete) the first (active) token from the tokens list and save cookies.

    The rate-limited/exhausted token is discarded, not moved to the end
    of the list.

    Returns True if a token was removed and saved, False otherwise.
    Also strips any legacy 'token' field to enforce the new structure.
    """
    cookies = load_cookies()
    tokens = cookies.get('tokens', [])
    if isinstance(tokens, list) and len(tokens) >= 1:
        tokens.pop(0)
        cookies['tokens'] = tokens
        # Drop legacy 'token' field if present
        cookies.pop('token', None)
        return save_cookies(cookies)
    # Fallback: legacy single-token format with no list
    if cookies.pop('token', None) is not None:
        return save_cookies(cookies)
    return False


def rotate_first_token() -> bool:
    """Deprecated alias for :func:`remove_first_token`.

    Previously moved the first token to the end of the list; now removes
    (deletes) it so rate-limited tokens are discarded. Kept for backward
    compatibility with existing callers.
    """
    return remove_first_token()


def get_token_count() -> int:
    """Get the number of available tokens."""
    cookies = load_cookies()
    tokens = cookies.get('tokens', [])
    if isinstance(tokens, list):
        return len(tokens)
    if cookies.get('token'):
        return 1
    return 0


def add_token(token: str) -> bool:
    """Append a token to the tokens list and save cookies.

    Returns True if the token was added and saved successfully.
    """
    cookies = load_cookies()
    tokens = cookies.get('tokens', [])
    if not isinstance(tokens, list):
        tokens = []
    tokens.append(token)
    cookies['tokens'] = tokens
    return save_cookies(cookies)


def build_cookies_with_active_token() -> dict:
    """Build a cookies dict with the active (first) token set as the 'token' field.

    The session uses the single 'token' key for the active JWT, while the 'tokens'
    list is preserved on disk but excluded from the outgoing session cookies.
    """
    cookies = load_cookies()
    active = get_active_token()
    result = {k: v for k, v in cookies.items() if k not in ('tokens', 'token')}
    if active:
        result['qwen-theme'] = "dark"
        result['token'] = active
    return result


# NOTE: Do NOT cache cookies at module level.
# Always call load_cookies() or build_cookies_with_active_token() fresh
# to ensure token rotation is reflected.

