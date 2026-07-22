import json
import os
import sys
from pathlib import Path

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

# Headers as constants
HEADERS = {
    'Host': 'chat.qwen.ai',
    'Pragma': 'no-cache',
    'Cache-Control': 'no-cache',
    'X-Request-Id': '43f6ae12-a8c4-435f-8369-de5184b64591',
    'sec-ch-ua-platform': '"Windows"',
    'X-Accel-Buffering': 'no',
    'Accept-Language': 'en-US,en;q=0.9',
    'Timezone': 'Sun Jul 19 2026 11:20:27 GMT+0300',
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


def load_cookies() -> dict:
    """Load cookies from JSON file. Returns empty dict if file doesn't exist."""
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


# Load cookies from JSON file (fallback to empty dict)
cookies = load_cookies()

