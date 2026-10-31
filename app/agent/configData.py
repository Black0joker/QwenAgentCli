import base64
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests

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


# Client version advertised to the API. The server gates /api/v2/chat/completions on
# this value: versions below 0.3.0 are rejected with a misleading
# `{"code": "Bad_Request", "details": "Internal error..."}` instead of a 4xx.
# Bump these two together with the web client.
API_VERSION = '0.3.20'
BX_VERSION = '2.5.37'

# Static header values that do not change between requests
_STATIC_HEADERS = {
    # NOTE: no 'Host' header here. Setting Host globally made http.cookiejar
    # treat every request as chat.qwen.ai, which defeated cookie domain
    # scoping (the JWT, refresh token and x5sec leaked to any host the session
    # touched). requests sets Host from the URL; that is the correct behaviour.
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
    'Version': API_VERSION,
    'bx-v': BX_VERSION,
    'Sec-GPC': '1',
    'Origin': 'https://chat.qwen.ai',
    'Sec-Fetch-Site': 'same-origin',
    'Sec-Fetch-Mode': 'cors',
    'Sec-Fetch-Dest': 'empty',
}


def build_headers(token: Optional[str] = None) -> dict:
    """Build a fresh headers dict with a unique X-Request-Id and current Timezone.

    Must be called per-request (or per-session) to avoid reusing stale
    request IDs and outdated timezone strings.

    When ``token`` is given it is sent as ``Authorization: Bearer <token>``.
    The API now rejects the legacy ``token`` cookie on several endpoints
    (notably ``/api/v1/auths/`` and ``/api/v2/chats/new``), so callers that
    authenticate should pass the active token here.
    """
    headers = dict(_STATIC_HEADERS)
    headers['X-Request-Id'] = str(uuid.uuid4())
    headers['Timezone'] = _build_timezone_string()
    if token:
        headers['Authorization'] = f'Bearer {token}'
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
    """Get the first active (access) token from cookies.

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


def get_active_refresh_token() -> Optional[str]:
    """Get the refresh token paired with the active (first) access token.

    Supports the 'refresh_tokens' list (index-aligned with 'tokens') and the
    legacy scalar 'refresh_token' field.
    """
    cookies = load_cookies()
    refresh_tokens = cookies.get('refresh_tokens')
    if isinstance(refresh_tokens, list) and refresh_tokens:
        return refresh_tokens[0]
    legacy = cookies.get('refresh_token')
    if isinstance(legacy, str) and legacy:
        return legacy
    return None


def remove_first_token() -> bool:
    """Remove (delete) the first (active) token from the tokens list and save cookies.

    The rate-limited/exhausted token is discarded, not moved to the end
    of the list. Its paired refresh token is removed from the parallel
    'refresh_tokens' list.

    Returns True if a token was removed and saved, False otherwise.
    Also strips any legacy 'token' field to enforce the new structure.
    """
    cookies = load_cookies()
    tokens = cookies.get('tokens', [])
    if isinstance(tokens, list) and len(tokens) >= 1:
        tokens.pop(0)
        cookies['tokens'] = tokens
        refresh_tokens = cookies.get('refresh_tokens')
        if isinstance(refresh_tokens, list) and refresh_tokens:
            refresh_tokens.pop(0)
            cookies['refresh_tokens'] = refresh_tokens
        # Drop legacy scalar fields if present
        cookies.pop('token', None)
        cookies.pop('refresh_token', None)
        return save_cookies(cookies)
    # Fallback: legacy single-token format with no list
    if cookies.pop('token', None) is not None:
        cookies.pop('refresh_token', None)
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


# ---------------------------------------------------------------------------
# Captcha cookie (x5sec)
# ---------------------------------------------------------------------------
# Solving the slider captcha yields an `x5sec` cookie that the WAF accepts for
# a while. It used to live only on the in-memory session, so every new process
# had to solve the captcha again. It is now persisted alongside the tokens and
# re-applied on client construction.
#
# Staleness is handled reactively rather than by TTL: an expired x5sec simply
# produces another captcha challenge, which is solved and overwrites the value.

X5SEC_KEY = 'x5sec'
X5SEC_DOMAIN = '.qwen.ai'


def get_x5sec() -> Optional[str]:
    """Return the stored x5sec cookie, or None when absent/blank."""
    try:
        value = load_cookies().get(X5SEC_KEY)
    except (OSError, ValueError):
        return None
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def save_x5sec(value: Optional[str]) -> bool:
    """Persist the x5sec cookie. Returns True when it was written.

    A blank value is ignored rather than clearing the stored one: a failed
    solve must never destroy a cookie that still works.
    """
    if not isinstance(value, str) or not value.strip():
        return False
    try:
        cookies = load_cookies()
        if cookies.get(X5SEC_KEY) == value.strip():
            return True  # unchanged, avoid a pointless rewrite
        cookies[X5SEC_KEY] = value.strip()
        return save_cookies(cookies)
    except (OSError, ValueError):
        return False


def clear_x5sec() -> bool:
    """Remove the stored x5sec cookie (used by /tokens style diagnostics)."""
    try:
        cookies = load_cookies()
        if X5SEC_KEY not in cookies:
            return False
        cookies.pop(X5SEC_KEY, None)
        return save_cookies(cookies)
    except (OSError, ValueError):
        return False


def add_token(token: str, refresh_token: Optional[str] = None) -> bool:
    """Append an access token (and its paired refresh token) and save cookies.

    ``refresh_token`` is optional for backward compatibility, but a token
    without one cannot be renewed once the access token expires.

    Returns True if the token was added and saved successfully.
    """
    cookies = load_cookies()
    tokens = cookies.get('tokens', [])
    if not isinstance(tokens, list):
        tokens = []
    tokens.append(token)
    cookies['tokens'] = tokens
    if refresh_token:
        refresh_tokens = cookies.get('refresh_tokens', [])
        if not isinstance(refresh_tokens, list):
            refresh_tokens = []
        # Keep the list index-aligned with 'tokens' so pairing survives rotation.
        while len(refresh_tokens) < len(tokens) - 1:
            refresh_tokens.append("")
        refresh_tokens.append(refresh_token)
        cookies['refresh_tokens'] = refresh_tokens
        cookies.pop('refresh_token', None)
    return save_cookies(cookies)


def update_active_token(token: str, refresh_token: Optional[str] = None) -> bool:
    """Replace the active (first) access token in place, keeping its slot.

    Used after a successful refresh so the token stays at index 0 and the
    paired refresh token is rotated with it.
    """
    cookies = load_cookies()
    tokens = cookies.get('tokens')
    if isinstance(tokens, list) and tokens:
        tokens[0] = token
        cookies['tokens'] = tokens
    else:
        cookies['tokens'] = [token]
        cookies.pop('token', None)
    if refresh_token:
        refresh_tokens = cookies.get('refresh_tokens', [])
        if not isinstance(refresh_tokens, list):
            refresh_tokens = []
        while len(refresh_tokens) < 1:
            refresh_tokens.append("")
        refresh_tokens[0] = refresh_token
        cookies['refresh_tokens'] = refresh_tokens
        cookies.pop('refresh_token', None)
    return save_cookies(cookies)


def build_cookies_with_active_token() -> dict:
    """Build a cookies dict with the active (first) token set as the 'token' field.

    The session uses the single 'token' key for the active JWT, while the 'tokens'
    list is preserved on disk but excluded from the outgoing session cookies.
    The active refresh token is exposed as the scalar 'refresh_token' cookie
    (the auth refresh endpoint reads it from there).

    NOTE: x5sec is deliberately excluded here and applied domain-scoped in
    QwenClient.__init__ (see apply_qwen_cookies), so the captcha cookie is only
    sent to *.qwen.ai.
    """
    cookies = load_cookies()
    active = get_active_token()
    result = {
        k: v
        for k, v in cookies.items()
        if k not in ('tokens', 'token', 'refresh_tokens', 'refresh_token', X5SEC_KEY)
    }
    if active:
        result['qwen-theme'] = "dark"
        result['token'] = active
    refresh = get_active_refresh_token()
    if refresh:
        result['refresh_token'] = refresh
    return result


def apply_qwen_cookies(session, values: Optional[dict] = None) -> None:
    """Attach stored credentials to a session, scoped to *.qwen.ai.

    ``RequestsCookieJar.update()`` drops cookie metadata, so a jar populated
    from a plain dict sends every entry to every host — including the JWT and
    the captcha cookie. Setting each cookie with an explicit domain keeps
    credentials off third-party hosts (MCP servers, web_fetch targets).

    ``values`` is the dict from :func:`build_cookies_with_active_token`; it is
    re-derived only when omitted, so callers keep a single source of truth.
    Falls back to plain item assignment when ``session.cookies`` is a dict
    (in-memory test stand-ins) rather than a requests cookie jar.
    """
    jar = session.cookies
    setter = getattr(jar, "set", None)
    merged = dict(values if values is not None else build_cookies_with_active_token())

    stored_x5sec = get_x5sec()
    if stored_x5sec:
        merged[X5SEC_KEY] = stored_x5sec

    if not callable(setter):
        # Plain mapping stand-in: no domain support, just store the values.
        jar.update(merged)
        return

    clear = getattr(jar, "clear", None)
    if callable(clear):
        clear()
    for key, value in merged.items():
        if value is None:
            continue
        setter(key, value, domain=X5SEC_DOMAIN)


# ---------------------------------------------------------------------------
# Token refresh (access token renewal from the refresh token)
# ---------------------------------------------------------------------------

AUTH_REFRESH_URL = "https://auth.qwen.ai/api/v2/auths/refresh"

# Serializes concurrent refreshes: a streaming turn and a background upload can
# both hit an expired access token at the same time, and two parallel refresh
# calls would race on the on-disk token pair.
_REFRESH_LOCK = threading.Lock()

# Refresh a little before the JWT's exp so an in-flight request never uses a
# token that expires mid-stream.
_REFRESH_SKEW_SECONDS = 60


def decode_jwt_payload(token: Optional[str]) -> dict:
    """Best-effort decode of a JWT payload (no signature verification).

    Returns an empty dict when the token is not a well-formed JWT.
    """
    if not isinstance(token, str) or token.count('.') < 2:
        return {}
    try:
        payload_b64 = token.split('.')[1]
        payload_b64 += '=' * (-len(payload_b64) % 4)
        return json.loads(base64.urlsafe_b64decode(payload_b64).decode('utf-8'))
    except Exception:
        return {}


def get_token_expiry(token: Optional[str]) -> Optional[int]:
    """Return the JWT ``exp`` claim (epoch seconds), or None if unknown."""
    exp = decode_jwt_payload(token).get('exp')
    return exp if isinstance(exp, int) else None


def is_token_expired(token: Optional[str], skew: int = _REFRESH_SKEW_SECONDS) -> bool:
    """True when the token is missing, unparseable, or within ``skew`` of expiry."""
    if not token:
        return True
    exp = get_token_expiry(token)
    if exp is None:
        return False  # Unknown format: assume usable, let the API decide.
    return time.time() >= (exp - skew)


def refresh_access_token(refresh_token: Optional[str] = None, timeout: int = 30) -> Optional[dict]:
    """Exchange the refresh token for a fresh access token.

    Calls ``GET https://auth.qwen.ai/api/v2/auths/refresh`` with the refresh
    token in the cookie jar (the endpoint reads it from there) and persists the
    new access token in place, keeping the active slot at index 0.

    Two live-verified requirements: the ``Version`` header is mandatory (without
    it the server answers ``{"code": "Bad_Request", "details": "Invalid request
    header"}``), and the refresh token is NOT rotated — the same value comes back
    and stays reusable, so only the access token is updated.

    Returns ``{"access_token", "refresh_token", "id", "email", "name", "role"}``
    on success, or None on any failure. Never raises — callers fall back to the
    existing token-rotation path.
    """
    refresh = refresh_token or get_active_refresh_token()
    if not refresh:
        return None

    cookies = build_cookies_with_active_token()
    cookies['refresh_token'] = refresh
    headers = {
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9',
        'Origin': 'https://chat.qwen.ai',
        'Referer': 'https://chat.qwen.ai/',
        'Sec-Fetch-Dest': 'empty',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'same-site',
        'Sec-GPC': '1',
        'Timezone': _build_timezone_string(),
        'User-Agent': (
            'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
            '(KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36'
        ),
        'X-Request-Id': str(uuid.uuid4()),
        'sec-ch-ua-mobile': '?0',
        'sec-ch-ua-platform': '"Windows"',
        'source': 'web',
        'x-request-origin': 'https://chat.qwen.ai',
        # Required by auth.qwen.ai: without it every refresh is rejected with
        # `Bad_Request / Invalid request header` even though the token is valid.
        'Version': API_VERSION,
        'bx-v': BX_VERSION,
    }

    try:
        response = requests.get(
            AUTH_REFRESH_URL, cookies=cookies, headers=headers, timeout=timeout
        )
    except requests.exceptions.RequestException:
        return None

    if response.status_code != 200:
        return None
    try:
        payload = response.json()
    except ValueError:
        return None

    if not isinstance(payload, dict) or not payload.get('success'):
        return None
    data = payload.get('data') or {}
    access_token = data.get('access_token')
    if not access_token:
        return None

    new_refresh = data.get('refresh_token') or refresh
    # The endpoint returns the same refresh token (no rotation), so this only
    # rewrites the stored value if the server ever starts rotating.
    update_active_token(access_token, new_refresh)
    return {
        'access_token': access_token,
        'refresh_token': new_refresh,
        'id': data.get('id'),
        'email': data.get('email'),
        'name': data.get('name'),
        'role': data.get('role'),
    }


def ensure_valid_access_token() -> Optional[str]:
    """Return a usable access token, refreshing first if it is expired.

    Cheap when the current token is still valid (a base64 decode, no network).
    Concurrent callers serialize on a lock and re-check after acquiring it, so
    a burst of requests triggers exactly one refresh.
    """
    token = get_active_token()
    if token and not is_token_expired(token):
        return token
    if not get_active_refresh_token():
        return token  # Nothing to refresh with; caller decides how to fail.

    with _REFRESH_LOCK:
        token = get_active_token()  # Another thread may have refreshed already.
        if token and not is_token_expired(token):
            return token
        refreshed = refresh_access_token()
        if refreshed:
            return refreshed['access_token']
    return get_active_token()


# NOTE: Do NOT cache cookies at module level.
# Always call load_cookies() or build_cookies_with_active_token() fresh
# to ensure token rotation is reflected.

