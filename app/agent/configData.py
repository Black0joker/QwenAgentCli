import json
import os
from pathlib import Path

# Cookie JSON file path
COOKIE_FILE = Path(__file__).parent.parent.parent / "config" / "cookies.json"

# Headers as constants
HEADERS = headers = {
    'Host': 'chat.qwen.ai',
    'X-Request-Id': '4a16e33c-c53d-43c6-8f5f-ed155e04439f',
    'sec-ch-ua-platform': '"Windows"',
    'X-Accel-Buffering': 'no',
    'Accept-Language': 'en-US,en;q=0.9',
    'Timezone': 'Mon Jul 06 2026 15:57:47 GMT+0300',
    'sec-ch-ua': '"Not;A=Brand";v="8", "Chromium";v="150", "Brave";v="150"',
    'sec-ch-ua-mobile': '?0',
    'source': 'web',
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/150.0.0.0 Safari/537.36',
    'Accept': 'application/json',
    'Content-Type': 'application/json',
    'Version': '0.2.71',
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
        
    raise Exception("The File Is Not Found")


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

