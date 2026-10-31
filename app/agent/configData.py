import base64
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import List, Optional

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
        json.dump([], f, indent=2)


# ---------------------------------------------------------------------------
# On-disk schema
# ---------------------------------------------------------------------------
# cookies.json is a JSON **array of account objects**. The first entry is the
# active account; the rest are rotation fallbacks. Every entry is independent,
# so a captcha cookie belongs to the account that solved it instead of being
# shared globally.
#
#   [
#     {
#       "access_token": "...",
#       "refresh_token": "...",
#       "x5sec": "..."
#     },
#     { ... }
#   ]
#
# Legacy layouts (a single object with "tokens"/"refresh_tokens" lists, or a
# scalar "token"/"refresh_token" pair) are still read: they are normalised into
# the array form on load and rewritten in the new shape on the next save.

ACCESS_TOKEN_KEY = 'access_token'
REFRESH_TOKEN_KEY = 'refresh_token'
X5SEC_KEY = 'x5sec'
X5SEC_DOMAIN = '.qwen.ai'

# Keys that describe credentials rather than browser cookies. They never go
# into the requests cookie jar.
_CREDENTIAL_KEYS = (
    ACCESS_TOKEN_KEY,
    REFRESH_TOKEN_KEY,
    X5SEC_KEY,
    'tokens',
    'token',
    'refresh_tokens',
)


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


# ---------------------------------------------------------------------------
# Schema normalisation
# ---------------------------------------------------------------------------

def _clean_account(entry: dict) -> dict:
    """Return one account object with only known credential keys."""
    account = {
        ACCESS_TOKEN_KEY: str(entry.get(ACCESS_TOKEN_KEY) or '').strip(),
        REFRESH_TOKEN_KEY: str(entry.get(REFRESH_TOKEN_KEY) or '').strip(),
        X5SEC_KEY: str(entry.get(X5SEC_KEY) or '').strip(),
    }
    return account


def normalize_accounts(raw) -> List[dict]:
    """Normalise any supported on-disk shape into the array-of-accounts form.

    Accepts the current array schema, the previous ``{"tokens": [...],
    "refresh_tokens": [...], "x5sec": ...}`` object, and the legacy scalar
    ``{"token": ..., "refresh_token": ...}`` object. Unknown keys are dropped:
    the array schema is authoritative, so stray browser cookies cannot leak
    back into the file.
    """
    accounts: List[dict] = []

    if isinstance(raw, list):
        for entry in raw:
            if isinstance(entry, dict):
                accounts.append(_clean_account(entry))
        return accounts

    if not isinstance(raw, dict):
        return accounts

    tokens = raw.get('tokens')
    refresh_tokens = raw.get('refresh_tokens')
    shared_x5sec = raw.get(X5SEC_KEY) or ''

    if isinstance(tokens, list) and tokens:
        if not isinstance(refresh_tokens, list):
            refresh_tokens = []
        for index, token in enumerate(tokens):
            refresh = refresh_tokens[index] if index < len(refresh_tokens) else ''
            accounts.append(
                _clean_account(
                    {
                        ACCESS_TOKEN_KEY: token,
                        REFRESH_TOKEN_KEY: refresh,
                        # A legacy file has one shared captcha cookie; attach it
                        # to the active account only.
                        X5SEC_KEY: shared_x5sec if index == 0 else '',
                    }
                )
            )
        return accounts

    legacy_access = raw.get('token') or raw.get(ACCESS_TOKEN_KEY)
    legacy_refresh = raw.get('refresh_token') or raw.get(REFRESH_TOKEN_KEY)
    if legacy_access or legacy_refresh:
        accounts.append(
            _clean_account(
                {
                    ACCESS_TOKEN_KEY: legacy_access,
                    REFRESH_TOKEN_KEY: legacy_refresh,
                    X5SEC_KEY: shared_x5sec,
                }
            )
        )
    return accounts


def _is_legacy_shape(raw) -> bool:
    """True when the on-disk document is not the array schema."""
    return not isinstance(raw, list)


# ---------------------------------------------------------------------------
# Load / save
# ---------------------------------------------------------------------------

def load_accounts() -> List[dict]:
    """Load and normalise the account list. Empty list when unavailable."""
    COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not COOKIE_FILE.exists():
        return []
    try:
        with open(COOKIE_FILE, 'r', encoding='utf-8') as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return []
    return normalize_accounts(raw)


def load_cookies() -> List[dict]:
    """Load the account array (the canonical on-disk structure)."""
    return load_accounts()


def save_accounts(accounts: List[dict]) -> bool:
    """Persist the account array. Returns True on success."""
    try:
        COOKIE_FILE.parent.mkdir(parents=True, exist_ok=True)
        payload = [_clean_account(a) for a in accounts if isinstance(a, dict)]
        with open(COOKIE_FILE, 'w', encoding='utf-8') as f:
            json.dump(payload, f, indent=2)
        return True
    except (IOError, OSError):
        return False


def save_cookies(accounts: List[dict]) -> bool:
    """Persist the account array (canonical writer)."""
    return save_accounts(accounts)


# ---------------------------------------------------------------------------
# Active account accessors (index 0 is active)
# ---------------------------------------------------------------------------

def get_active_account() -> Optional[dict]:
    """Return the active (first) account object, or None."""
    accounts = load_accounts()
    return accounts[0] if accounts else None


def _active_field(key: str) -> Optional[str]:
    account = get_active_account()
    if not account:
        return None
    value = account.get(key)
    if isinstance(value, str) and value.strip():
        return value.strip()
    return None


def get_active_token() -> Optional[str]:
    """Access token of the active (first) account."""
    return _active_field(ACCESS_TOKEN_KEY)


def get_active_refresh_token() -> Optional[str]:
    """Refresh token of the active (first) account."""
    return _active_field(REFRESH_TOKEN_KEY)


def get_token_count() -> int:
    """Number of accounts in the rotation list."""
    return len(load_accounts())


def add_token(token: str, refresh_token: Optional[str] = None) -> bool:
    """Append a new account. Returns True when it was saved.

    A token without a refresh token cannot be renewed once it expires, but it
    is still accepted so existing callers keep working.
    """
    if not isinstance(token, str) or not token.strip():
        return False
    accounts = load_accounts()
    accounts.append(
        _clean_account(
            {
                ACCESS_TOKEN_KEY: token,
                REFRESH_TOKEN_KEY: refresh_token or '',
            }
        )
    )
    return save_accounts(accounts)


def update_active_token(token: str, refresh_token: Optional[str] = None) -> bool:
    """Replace the active account's access token in place, keeping its slot."""
    if not isinstance(token, str) or not token.strip():
        return False
    accounts = load_accounts()
    if accounts:
        accounts[0][ACCESS_TOKEN_KEY] = token.strip()
        if refresh_token:
            accounts[0][REFRESH_TOKEN_KEY] = str(refresh_token).strip()
    else:
        accounts = [
            _clean_account(
                {ACCESS_TOKEN_KEY: token, REFRESH_TOKEN_KEY: refresh_token or ''}
            )
        ]
    return save_accounts(accounts)


def remove_first_token() -> bool:
    """Discard the active (first) account and promote the next one.

    The rate-limited/exhausted account is removed, not moved to the end, so the
    next prompt uses a different account.
    """
    accounts = load_accounts()
    if not accounts:
        return False
    accounts.pop(0)
    return save_accounts(accounts)


def rotate_first_token() -> bool:
    """Deprecated alias for :func:`remove_first_token`."""
    return remove_first_token()


# ---------------------------------------------------------------------------
# Captcha cookie (x5sec)
# ---------------------------------------------------------------------------
# Solving the slider captcha yields an `x5sec` cookie that the WAF accepts for a
# while. It is stored on the account that solved it and re-applied when that
# account becomes active, so a fresh process starts already verified.
#
# Staleness is handled reactively rather than by TTL: an expired x5sec simply
# produces another captcha challenge, which is solved and overwrites the value.

def get_x5sec() -> Optional[str]:
    """x5sec cookie of the active account, or None when absent/blank."""
    return _active_field(X5SEC_KEY)


def save_x5sec(value: Optional[str]) -> bool:
    """Store the x5sec cookie on the active account.

    A blank value is ignored rather than clearing the stored one: a failed
    solve must never destroy a cookie that still works.
    """
    if not isinstance(value, str) or not value.strip():
        return False
    accounts = load_accounts()
    if not accounts:
        # No account yet: keep the value so it is not silently dropped.
        accounts = [_clean_account({X5SEC_KEY: value})]
    elif accounts[0].get(X5SEC_KEY) == value.strip():
        return True  # unchanged, avoid a pointless rewrite
    else:
        accounts[0][X5SEC_KEY] = value.strip()
    return save_accounts(accounts)


def clear_x5sec() -> bool:
    """Remove the x5sec cookie from the active account."""
    accounts = load_accounts()
    if not accounts or not accounts[0].get(X5SEC_KEY):
        return False
    accounts[0][X5SEC_KEY] = ''
    return save_accounts(accounts)


# ---------------------------------------------------------------------------
# Session cookie construction
# ---------------------------------------------------------------------------

def build_cookies_with_active_token() -> dict:
    """Build the cookie dict for the active account's session.

    The session uses ``token`` for the JWT and ``refresh_token`` for the
    renewal endpoint. ``x5sec`` is deliberately excluded here and applied
    domain-scoped in ``QwenClient`` (see :func:`apply_qwen_cookies`), so the
    captcha cookie is only sent to *.qwen.ai.
    """
    result: dict = {}
    active = get_active_token()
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


# NOTE: Do NOT cache accounts at module level.
# Always call load_accounts() / build_cookies_with_active_token() fresh
# to ensure token rotation is reflected.
