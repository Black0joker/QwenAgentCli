import json
import re
import time
import os
import secrets
import urllib.parse
from urllib.parse import urlparse, parse_qs

import cv2
import numpy as np
import requests

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.by import By
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

from app.agent.module import create_client
from pp_wasm import PPPowSolver


def extract_captcha_values(html_content: str, punish_url: str) -> dict:
    """Extract values from the punish HTML page and its URL."""
    result = {}

    # Extract x5secdata from the punish page URL
    parsed_url = urlparse(punish_url)
    query_params = parse_qs(parsed_url.query)
    result["x5secdata"] = query_params.get("x5secdata", [None])[0]

    # Extract action from URL
    action_match = re.search(r'action=([^&]+)', punish_url)
    if action_match:
        result["action"] = action_match.group(1)

    # Extract the token (t value) from the HTML
    token_match = re.search(r"c1:\s*'([a-f0-9]{32})'", html_content)
    if token_match:
        result["t"] = token_match.group(1)

    # Extract NCTOKENSTR if present
    nc_token_match = re.search(r'NCTOKENSTR["\s:]+(["\'])([^"\']+)\1', html_content)
    if nc_token_match:
        result["NCTOKENSTR"] = nc_token_match.group(2)

    # Extract window._config_ JSON if present
    config_match = re.search(r'window\._config_\s*=\s*(\{.*?\});', html_content, re.DOTALL)
    if config_match:
        try:
            result["config"] = json.loads(config_match.group(1))
        except json.JSONDecodeError:
            result["config"] = None
    else:
        result["config"] = None

    # Save HTML for debugging
    with open("captcha_page.html", "w", encoding="utf-8") as f:
        f.write(html_content)

    return result


def build_slide_request(client, extracted: dict, punish_url: str, bx_pp: str = "") -> requests.Response:
    """
    Build and send the /slide request using values extracted from the HTML.
    Mirrors the curl request structure from the 'request' file.
    """
    config = extracted.get("config") or {}

    # Use SECDATA from config as x5secdata (more reliable than URL parsing)
    x5secdata = config.get("SECDATA", extracted.get("x5secdata", ""))
    # 'a' = NCAPPKEY from config (e.g. 'X82Y__0e22225ae5a53732c71d6fe25deb0d23')
    ncappkey = config.get("NCAPPKEY", "")
    # 't' = NCTOKENSTR from config
    token_t = config.get("NCTOKENSTR", extracted.get("t", ""))

    # Build slidedata JSON
    slidedata = {
        "a": ncappkey,
        "t": token_t,
        "n": "850553",
        "p": json.dumps({
            "ncbtn": "",
            "umidToken": "",
            "ncSessionID": "",
            "et": "0",
        }, separators=(",", ":")),
        "scene": "register",
        "asyn": 0,
        "lang": "en",
        "v": 1,
    }

    slidedata_encoded = urllib.parse.quote(json.dumps(slidedata, separators=(",", ":")), safe="")
    x5secdata_encoded = urllib.parse.quote(x5secdata, safe="") if x5secdata else ""

    ts = int(time.time() * 1000)
    _rand = secrets.token_urlsafe(64).replace("=", "").replace("-", "")[:86]

    slide_url = (
        f"https://chat.qwen.ai/api/v2/chat/completions/_____tmd_____/slide"
        f"?slidedata={slidedata_encoded}"
        f"&x5secdata={x5secdata_encoded}"
        f"&ppt=9"
        f"&_rand={_rand}"
        f"&landscape=1"
        f"&ts={ts}"
        f"&v=03601698588249618"
    )

    # Headers matching the curl request
    headers = {
        "Pragma": "no-cache",
        "Cache-Control": "no-cache",
        "sec-ch-ua-platform": '"Windows"',
        "bx-et": "nosgn",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36",
        "sec-ch-ua": '"Not=A?Brand";v="99", "Brave";v="151", "Chromium";v="151"',
        "sec-ch-ua-mobile": "?0",
        "Accept": "*/*",
        "Sec-GPC": "1",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Referer": punish_url,
        "Accept-Language": "en-US,en;q=0.9",
    }

    # Add bx-pp header (Proof of Work computed via WASM)
    if bx_pp:
        headers["bx-pp"] = bx_pp

    print(f"  Sending slide request...")
    print(f"    slidedata keys: {list(slidedata.keys())}")
    print(f"    bx-pp: {'yes' if bx_pp else 'no'} ({len(bx_pp)} chars)")
    print(f"    URL: {slide_url[:120]}...")

    resp = client.session.get(slide_url, headers=headers, timeout=30)
    return resp


# Global WASM PoW solver (lazy-initialized)
_pow_solver = None


def get_pow_solver() -> PPPowSolver:
    """Get or create the WASM PoW solver singleton."""
    global _pow_solver
    if _pow_solver is None:
        print("  Initializing WASM PoW solver...")
        _pow_solver = PPPowSolver("program.wasm")
    return _pow_solver


def detect_gap_position(bg_path: str, slider_path: str) -> int:
    """
    Detect the gap position in the background image using template matching
    with the slider piece.
    Returns the x-coordinate of the gap.
    """
    bg = cv2.imread(bg_path)
    slider = cv2.imread(slider_path)

    if bg is None or slider is None:
        print("  [GAP] Failed to load images")
        return -1

    # Convert to grayscale
    bg_gray = cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY)
    slider_gray = cv2.cvtColor(slider, cv2.COLOR_BGR2GRAY)

    # Apply Canny edge detection for better matching
    bg_edges = cv2.Canny(bg_gray, 100, 200)
    slider_edges = cv2.Canny(slider_gray, 100, 200)

    # Template matching on edges
    result = cv2.matchTemplate(bg_edges, slider_edges, cv2.TM_CCOEFF_NORMED)
    _, max_val, _, max_loc = cv2.minMaxLoc(result)

    print(f"  [GAP] Template match confidence: {max_val:.4f}, position: {max_loc}")
    return max_loc[0]


def detect_gap_by_contrast(bg_path: str) -> int:
    """
    Detect the gap position by finding the dark rectangular region
    in the background image (the missing puzzle piece area).
    """
    bg = cv2.imread(bg_path)
    if bg is None:
        return -1

    gray = cv2.cvtColor(bg, cv2.COLOR_BGR2GRAY)
    # Blur to reduce noise
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    # Find edges
    edges = cv2.Canny(blurred, 50, 150)

    # Find contours
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)

    # Look for a rectangular contour that could be the gap
    # The gap is typically a square-ish region
    best_x = -1
    best_area = 0
    h, w = bg.shape[:2]

    for cnt in contours:
        x, y, cw, ch = cv2.boundingRect(cnt)
        area = cw * ch
        # Gap should be roughly square and not too small/large
        aspect = cw / max(ch, 1)
        if 0.5 < aspect < 2.0 and area > (h * 0.05) and x > w * 0.1:
            if area > best_area:
                best_area = area
                best_x = x

    if best_x > 0:
        print(f"  [GAP] Contrast detection found gap at x={best_x}")
    return best_x


def solve_captcha_with_browser(client, captcha_url: str, timeout: int = 60) -> str:
    """
    Solve the 'slide to verify' captcha using Selenium.
    The AWSC nc widget renders a slider track (300px) with a draggable button (42px).
    We drag the button across the full track width to solve it.
    """
    print(f"\n[BROWSER CAPTCHA] Opening captcha in browser...")
    print(f"  URL: {captcha_url}")

    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--window-size=1280,900")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
    )
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    driver = webdriver.Chrome(options=options)

    # Execute CDP command to hide webdriver flag
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
        "source": """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.navigator.chrome = {runtime: {}};
            Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
            Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
        """
    })

    x5sec = None
    try:
        # Navigate to the base domain first to set cookies
        driver.get("https://chat.qwen.ai/")
        time.sleep(1)

        # Copy cookies from the client session into the browser
        for cookie in client.session.cookies:
            try:
                driver.add_cookie({
                    "name": cookie.name,
                    "value": cookie.value,
                    "domain": cookie.domain or "chat.qwen.ai",
                    "path": cookie.path or "/",
                })
            except Exception:
                pass

        # Navigate to the captcha (punish) URL
        print(f"  Navigating to captcha page...")
        driver.get(captcha_url)
        time.sleep(3)

        # Wait for the slider captcha to load
        print(f"  Waiting for slider captcha to load...")
        wait = WebDriverWait(driver, 20)

        # Wait for the slider button to be present
        try:
            slider_elem = wait.until(
                EC.presence_of_element_located((By.CSS_SELECTOR, "#nc_1_n1z"))
            )
            print(f"  Found slider button: #nc_1_n1z")
        except Exception:
            # Try alternative selectors
            slider_elem = None
            for selector in [".btn_slide", "#nc_1_n1z", ".nc_iconfont"]:
                try:
                    slider_elem = driver.find_element(By.CSS_SELECTOR, selector)
                    if slider_elem:
                        print(f"  Found slider button: {selector}")
                        break
                except Exception:
                    continue

        if not slider_elem:
            print("  Could not find slider element. Saving page source for debugging.")
            with open("captcha_browser_page.html", "w", encoding="utf-8") as f:
                f.write(driver.page_source)
            driver.save_screenshot("captcha_browser_screenshot.png")
            return None

        # Wait a moment for the widget to fully initialize
        time.sleep(2)

        # Get the slider track width from the wrapper
        # The nc_1_wrapper has width: 300px, slider button is 42px
        track_elem = None
        try:
            track_elem = driver.find_element(By.CSS_SELECTOR, "#nc_1_n1t")
        except Exception:
            try:
                track_elem = driver.find_element(By.CSS_SELECTOR, "#nc_1_wrapper")
            except Exception:
                pass

        if track_elem:
            track_width = track_elem.size['width']
        else:
            track_width = 300  # default from CSS

        slider_width = slider_elem.size['width']
        print(f"  Track width: {track_width}px, Slider width: {slider_width}px")

        # Calculate drag distance: full track minus slider button width
        # Add a small buffer to ensure we reach the end
        drag_distance = track_width - slider_width + 5
        print(f"  Drag distance: {drag_distance}px")

        # Use CDP Input.dispatchMouseEvent for low-level mouse simulation
        # This is harder to detect than ActionChains
        print(f"  Dragging slider via CDP...")

        # Get the absolute position of the slider button
        slider_loc = slider_elem.location
        slider_size = slider_elem.size
        start_x = slider_loc['x'] + slider_size['width'] // 2
        start_y = slider_loc['y'] + slider_size['height'] // 2

        print(f"  Slider start position: ({start_x}, {start_y})")

        # Mouse down on the slider
        driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
            "type": "mousePressed",
            "x": start_x,
            "y": start_y,
            "button": "left",
            "clickCount": 1,
        })
        time.sleep(0.2)

        # Move in small increments with easing
        steps = 50
        total_moved = 0
        current_x = start_x
        current_y = start_y

        for i in range(steps):
            # Ease-in-out using sigmoid
            t = (i + 1) / steps
            prev_t = i / steps
            ease_curr = 1 / (1 + np.exp(-10 * (t - 0.5)))
            ease_prev = 1 / (1 + np.exp(-10 * (prev_t - 0.5)))
            step_distance = drag_distance * (ease_curr - ease_prev)
            step_distance = max(step_distance, 0.5)

            current_x += step_distance
            # Add slight vertical jitter
            current_y = start_y + np.random.uniform(-1.5, 1.5)

            driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
                "type": "mouseMoved",
                "x": int(current_x),
                "y": int(current_y),
                "button": "left",
            })
            total_moved += step_distance
            time.sleep(np.random.uniform(0.005, 0.015))

        # Final move to ensure full distance
        remaining = drag_distance - total_moved
        if remaining > 0:
            current_x += remaining
            driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
                "type": "mouseMoved",
                "x": int(current_x),
                "y": start_y,
                "button": "left",
            })

        time.sleep(0.1)

        # Mouse up
        driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
            "type": "mouseReleased",
            "x": int(current_x),
            "y": start_y,
            "button": "left",
            "clickCount": 1,
        })

        print(f"  Slider dragged ({total_moved:.0f}px). Waiting for response...")
        time.sleep(3)

        # Use CDP to get ALL cookies across all domains
        # (the redirect may go to taobao.com but x5sec is set on chat.qwen.ai)
        try:
            all_cookies_result = driver.execute_cdp_cmd("Network.getAllCookies", {})
            all_cookies = all_cookies_result.get("cookies", [])
            for c in all_cookies:
                if c["name"] == "x5sec":
                    x5sec = c["value"]
                    print(f"  Found x5sec via CDP getAllCookies (domain: {c.get('domain', 'unknown')})")
                    break
        except Exception as e:
            print(f"  CDP getAllCookies failed: {e}")

        if not x5sec:
            # Fallback: check current page cookies
            cookies = driver.get_cookies()
            for c in cookies:
                if c["name"] == "x5sec":
                    x5sec = c["value"]
                    break

        if not x5sec:
            # Check if we got redirected (captcha solved successfully)
            current_url = driver.current_url
            print(f"  Current URL: {current_url[:100]}")
            if "_____tmd_____" not in current_url:
                # Redirected means captcha was solved - navigate back to get cookies
                print(f"  Captcha solved (redirected). Navigating back to chat.qwen.ai...")
                driver.get("https://chat.qwen.ai/")
                time.sleep(2)
                # Now check cookies on chat.qwen.ai
                cookies = driver.get_cookies()
                for c in cookies:
                    if c["name"] == "x5sec":
                        x5sec = c["value"]
                        break
                if not x5sec:
                    # Try CDP again
                    try:
                        all_cookies_result = driver.execute_cdp_cmd("Network.getAllCookies", {})
                        all_cookies = all_cookies_result.get("cookies", [])
                        for c in all_cookies:
                            if c["name"] == "x5sec":
                                x5sec = c["value"]
                                break
                    except Exception:
                        pass

        if x5sec:
            print(f"  [BROWSER CAPTCHA] x5sec obtained: {x5sec[:40]}...")
        else:
            print(f"  [BROWSER CAPTCHA] No x5sec cookie obtained.")
            # Save debug info
            driver.save_screenshot("captcha_after_slide.png")
            with open("captcha_after_slide.html", "w", encoding="utf-8") as f:
                f.write(driver.page_source)
            print(f"  Debug files saved: captcha_after_slide.png, captcha_after_slide.html")

    except Exception as e:
        print(f"  [BROWSER CAPTCHA] Error: {e}")
        import traceback
        traceback.print_exc()
    finally:
        driver.quit()

    return x5sec


def handle_captcha(client, captcha_url: str) -> str:
    """
    Handle captcha using Selenium + image recognition auto-solver.
    Falls back to WASM PoW approach if browser solving fails.
    """
    print(f"\n[CAPTCHA DETECTED]")
    print(f"  Punish URL: {captcha_url}")

    # Use browser-based captcha solver
    x5sec = solve_captcha_with_browser(client, captcha_url)

    if x5sec:
        print(f"  x5sec cookie obtained: {x5sec[:40]}...")
        client.session.cookies.set("x5sec", x5sec, domain="chat.qwen.ai")
    else:
        print("  No x5sec cookie obtained from browser captcha solve.")

    return x5sec


def send_with_captcha_retry(client, prompt: str, chat_id: str, max_retries: int = 3):
    """Send a prompt with automatic captcha detection and retry."""
    for attempt in range(max_retries):
        print(f"\n[Attempt {attempt + 1}/{max_retries}] Sending prompt...")
        response = client.send_prompt(prompt, chat_id)

        if isinstance(response, dict) and response.get("error") == "captcha":
            captcha_url = response.get("url", "")

            # Handle captcha: fetch HTML, extract values, send slide request, get x5sec
            x5sec = handle_captcha(client, captcha_url)

            if x5sec:
                print(f"  x5sec set on session. Retrying prompt...")
            else:
                print(f"  No x5sec obtained. Retrying anyway...")

            continue

        # Success - got a stream response
        return response

    print("  Max retries reached.")
    return None


def main():
    # Create a new client
    client = create_client()

    # Create a new chat session
    chat_id = client.create_chat()
    print(f"Chat created: {chat_id}")

    # Read the content of agent.log
    with open("agent.log", "r", encoding="utf-8") as f:
        log_content = f.read()

    print(f"Log content loaded ({len(log_content)} chars)")

    # Send the prompt with captcha retry handling
    response = send_with_captcha_retry(client, log_content, chat_id)

    if response is None:
        print("Failed to send prompt after all retries.")
        return

    print(f"\nPrompt sent successfully. Response stream: {response}")
    for i in response.iter_lines(decode_unicode=True):
        print(i)


if __name__ == "__main__":
    main()
