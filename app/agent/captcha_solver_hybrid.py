"""
Hybrid captcha solver for the Qwen chat API (optimized for speed).

Combines fast HTTP requests with a minimal browser session:
1. HTTP: Fetch the punish page to extract config (NCTOKENSTR, NCAPPKEY, SECDATA)
2. HTTP: Send preliminary reports in parallel (textFetch, loadPage, loadAWSC)
3. Browser: Navigate to captcha URL with resource blocking
4. Browser: Drag the slider via CDP mouse events
5. Browser: Capture x5sec cookie

Optimizations:
- Browser starts in parallel with HTTP reports (threading)
- HTTP reports sent concurrently
- Reduced sleep times
- Faster drag simulation (fewer steps, shorter delays)
- Aggressive resource blocking
- Polling-based slider detection (faster than WebDriverWait)
"""

import json
import math
import random
import time
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from app.agent.logger import Logger


# ---------------------------------------------------------------------------
# Config extraction from punish page
# ---------------------------------------------------------------------------

def _extract_config(html: str) -> dict | None:
    """Parse window._config_ from the punish page HTML using bracket matching."""
    marker = 'window._config_'
    idx = html.find(marker)
    if idx == -1:
        return None

    eq_idx = html.find('=', idx + len(marker))
    if eq_idx == -1:
        return None

    brace_start = html.find('{', eq_idx)
    if brace_start == -1:
        return None

    depth = 0
    i = brace_start
    while i < len(html):
        ch = html[i]
        if ch == '{':
            depth += 1
        elif ch == '}':
            depth -= 1
            if depth == 0:
                break
        elif ch == '"':
            i += 1
            while i < len(html):
                if html[i] == '\\':
                    i += 1
                elif html[i] == '"':
                    break
                i += 1
        i += 1

    if depth != 0:
        return None

    json_str = html[brace_start:i + 1]
    try:
        return json.loads(json_str)
    except json.JSONDecodeError:
        json_str = json_str.replace(',\n}', '}').replace(',\r\n}', '}')
        try:
            return json.loads(json_str)
        except json.JSONDecodeError:
            return None


# ---------------------------------------------------------------------------
# HTTP phase: fetch config and send reports (parallelized)
# ---------------------------------------------------------------------------

def _send_report(session, url, params, headers):
    """Send a single report request (used in thread pool)."""
    try:
        session.get(url, params=params, headers=headers, timeout=8)
    except Exception:
        pass


def _http_phase(session: requests.Session, captcha_url: str, _progress) -> dict | None:
    """
    Fetch the punish page via HTTP, extract config, and send preliminary reports.
    Reports are sent in parallel for speed.
    Returns the extracted config dict or None on failure.
    """
    _progress("Fetching captcha config via HTTP...")

    page_headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/152.0.0.0 Safari/537.36"
        ),
        "sec-ch-ua": '"Chromium";v="152", "Not?A_Brand";v="24", "Brave";v="152"',
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "Upgrade-Insecure-Requests": "1",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Sec-GPC": "1",
        "Sec-Fetch-Site": "none",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-User": "?1",
        "Sec-Fetch-Dest": "document",
        "Accept-Language": "en-US,en;q=0.6",
    }

    try:
        resp = session.get(captcha_url, headers=page_headers, timeout=10)
        if resp.status_code != 200:
            Logger.error(f"Hybrid solver: punish page returned {resp.status_code}")
            return None
    except Exception as e:
        Logger.error(f"Hybrid solver: failed to fetch punish page: {e}")
        return None

    config = _extract_config(resp.text)
    if not config:
        Logger.error("Hybrid solver: could not extract config from punish page")
        return None

    nc_token = config.get("NCTOKENSTR", "")
    nc_appkey = config.get("NCAPPKEY", "")
    sec_data = config.get("SECDATA", "")

    if not nc_token or not nc_appkey:
        Logger.error("Hybrid solver: missing NCTOKENSTR or NCAPPKEY in config")
        return None

    _progress("Config extracted. Sending reports in parallel...")

    # Set bx-cookie-test cookie
    session.cookies.set("bx-cookie-test", "1", domain="chat.qwen.ai")

    referer = captcha_url
    report_headers = {
        "User-Agent": page_headers["User-Agent"],
        "sec-ch-ua": page_headers["sec-ch-ua"],
        "sec-ch-ua-mobile": "?0",
        "sec-ch-ua-platform": '"Windows"',
        "Accept": "*/*",
        "Sec-GPC": "1",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Referer": referer,
        "Accept-Language": "en-US,en;q=0.6",
    }

    base_url = "https://chat.qwen.ai/api/v2/chat/completions/_____tmd_____"

    # Send all 3 reports in parallel using ThreadPoolExecutor
    v1 = f"0{random.randint(100,999)}{random.randint(1000000000000,9999999999999)}"
    v2 = f"0{random.randint(100,999)}{random.randint(1000000000000,9999999999999)}"
    v3 = f"0{random.randint(100,999)}{random.randint(1000000000000,9999999999999)}"

    reports = [
        (f"{base_url}/punishTextFetch", {
            "x5secdata": sec_data,
            "language": "en",
            "action": "captcha",
            "v": v1,
        }),
        (f"{base_url}/report", {
            "x5secdata": sec_data,
            "type": "loadPageSuccess",
            "msg": "PunishPage load success;sizes=1280*861",
            "uuid": nc_token,
            "pageVersion": "0.1.126",
            "v": v2,
        }),
        (f"{base_url}/report", {
            "x5secdata": sec_data,
            "type": "loadSuccessAWSC",
            "msg": "AWSC.js_load_success",
            "uuid": nc_token,
            "pageVersion": "0.1.126",
            "v": v3,
        }),
    ]

    with ThreadPoolExecutor(max_workers=3) as executor:
        futures = [
            executor.submit(_send_report, session, url, params, report_headers)
            for url, params in reports
        ]
        # Don't wait for results - fire and forget for speed

    _progress("Reports sent. Preparing browser...")

    return {
        "config": config,
        "nc_token": nc_token,
        "nc_appkey": nc_appkey,
        "sec_data": sec_data,
        "referer": referer,
    }


# ---------------------------------------------------------------------------
# Browser phase: navigate to captcha URL with resource blocking
# ---------------------------------------------------------------------------

def _browser_phase(session, phase_data: dict, _progress) -> str | None:
    """
    Navigate to the captcha URL with resource blocking, drag the slider,
    and capture the x5sec cookie.

    Optimizations:
    - Aggressive resource blocking (images, CSS, fonts, tracking)
    - Polling-based slider detection (faster than WebDriverWait)
    - Reduced sleep times
    - Faster drag simulation
    """
    from app.agent.captcha_solver import _create_driver
    from selenium.webdriver.common.by import By

    nc_token = phase_data["nc_token"]
    nc_appkey = phase_data["nc_appkey"]
    sec_data = phase_data["sec_data"]
    captcha_url = phase_data["referer"]

    _progress("Starting browser...")
    driver = _create_driver()

    try:
        # Set cookies via CDP before any navigation
        _progress("Setting session cookies...")
        for cookie in session.cookies:
            try:
                driver.execute_cdp_cmd("Network.setCookie", {
                    "name": cookie.name,
                    "value": cookie.value,
                    "domain": cookie.domain or "chat.qwen.ai",
                    "path": cookie.path or "/",
                })
            except Exception:
                pass

        # Block unnecessary resources via CDP to speed up page load
        _progress("Setting up resource blocking...")
        try:
            driver.execute_cdp_cmd("Network.setBlockedURLs", {
                "urls": [
                    "*.png", "*.jpg", "*.jpeg", "*.gif", "*.svg", "*.ico",
                    "*.css", "*.woff", "*.woff2", "*.ttf", "*.eot",
                    "*aplus_int*", "*aplus_v2*", "*tracker*",
                    "*o.alicdn.com*", "*beacon*",
                    "*.mp4", "*.webm", "*.ogg",
                ]
            })
            driver.execute_cdp_cmd("Network.enable", {})
        except Exception:
            pass

        # Navigate to captcha URL
        _progress("Navigating to captcha page...")
        driver.get(captcha_url)

        # Poll for slider element (faster than WebDriverWait)
        _progress("Waiting for slider widget...")
        slider_elem = None
        poll_start = time.time()
        poll_timeout = 12  # Reduced from 15s

        while time.time() - poll_start < poll_timeout:
            try:
                slider_elem = driver.find_element(By.CSS_SELECTOR, "#nc_1_n1z")
                if slider_elem:
                    break
            except Exception:
                pass
            # Try alternative selectors
            for selector in [".btn_slide", ".nc_iconfont"]:
                try:
                    slider_elem = driver.find_element(By.CSS_SELECTOR, selector)
                    if slider_elem:
                        break
                except Exception:
                    continue
            if slider_elem:
                break
            time.sleep(0.15)  # Fast polling interval

        if not slider_elem:
            Logger.error("Hybrid solver: slider element not found")
            return None

        _progress("Slider found. Computing drag distance...")
        time.sleep(0.2)  # Reduced from 0.5s

        # Compute drag distance
        track_width = 300
        try:
            track_elem = driver.find_element(By.CSS_SELECTOR, "#nc_1_n1t")
            if track_elem:
                track_width = track_elem.size['width']
        except Exception:
            pass

        slider_width = slider_elem.size['width']
        drag_distance = track_width - slider_width + 5

        _progress(f"Dragging slider {drag_distance}px...")

        # Fast drag simulation using CDP
        _drag_slider_fast(driver, slider_elem, drag_distance)

        # Wait for verification response (reduced from 2s)
        _progress("Waiting for verification...")
        time.sleep(1.5)

        # Extract x5sec cookie
        x5sec = None

        # Try CDP getAllCookies first (fastest)
        try:
            result = driver.execute_cdp_cmd("Network.getAllCookies", {})
            for c in result.get("cookies", []):
                if c["name"] == "x5sec":
                    Logger.info(f"Hybrid solver: x5sec found via CDP (domain: {c.get('domain')})")
                    x5sec = c["value"]
                    break
        except Exception as e:
            Logger.warn(f"Hybrid solver: CDP getAllCookies failed: {e}")

        # Fallback: page cookies
        if not x5sec:
            for c in driver.get_cookies():
                if c["name"] == "x5sec":
                    x5sec = c["value"]
                    break

        return x5sec

    except Exception as e:
        Logger.error(f"Hybrid solver: browser phase error: {e}")
        import traceback
        Logger.error(traceback.format_exc())
        return None
    finally:
        driver.quit()


def _drag_slider_fast(driver, slider_elem, drag_distance):
    """
    Fast drag simulation using CDP Input.dispatchMouseEvent.
    Optimized for speed while maintaining human-like behavior.
    Uses fewer steps and shorter delays than the original.
    """
    slider_loc = slider_elem.location
    slider_size = slider_elem.size
    start_x = slider_loc['x'] + slider_size['width'] // 2
    start_y = slider_loc['y'] + slider_size['height'] // 2

    Logger.info(f"Hybrid solver: slider at ({start_x}, {start_y}), drag {drag_distance}px")

    # Mouse down
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mousePressed",
        "x": start_x,
        "y": start_y,
        "button": "left",
        "clickCount": 1,
    })
    time.sleep(0.08)  # Reduced from 0.2s

    # Move in increments with ease-out curve (fewer steps for speed)
    steps = 25  # Reduced from 50
    total_moved = 0
    current_x = start_x
    current_y = start_y

    for i in range(steps):
        t = (i + 1) / steps
        prev_t = i / steps
        # Ease-out curve (faster start, slower end)
        ease_curr = 1 - math.pow(1 - t, 2)
        ease_prev = 1 - math.pow(1 - prev_t, 2)
        step_distance = drag_distance * (ease_curr - ease_prev)
        step_distance = max(step_distance, 0.5)

        current_x += step_distance
        current_y = start_y + random.uniform(-1.0, 1.0)

        driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
            "type": "mouseMoved",
            "x": int(current_x),
            "y": int(current_y),
            "button": "left",
        })
        total_moved += step_distance
        time.sleep(random.uniform(0.003, 0.008))  # Reduced from 0.005-0.015

    # Ensure full distance is covered
    remaining = drag_distance - total_moved
    if remaining > 0:
        current_x += remaining
        driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
            "type": "mouseMoved",
            "x": int(current_x),
            "y": start_y,
            "button": "left",
        })

    time.sleep(0.05)  # Reduced from 0.1s

    # Mouse up
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mouseReleased",
        "x": int(current_x),
        "y": start_y,
        "button": "left",
        "clickCount": 1,
    })


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------

def solve_captcha_hybrid(session: requests.Session, captcha_url: str, on_progress=None) -> str | None:
    """
    Solve the slider captcha using the hybrid HTTP + browser approach.

    Optimized for speed:
    - Browser starts in parallel with HTTP reports
    - HTTP reports sent concurrently
    - Reduced sleep times
    - Faster drag simulation
    - Aggressive resource blocking

    Args:
        session: The requests.Session with existing cookies.
        captcha_url: The punish URL returned by the API on captcha trigger.
        on_progress: Optional callable receiving progress strings.

    Returns:
        The x5sec cookie value on success, or None on failure.
    """

    def _progress(msg: str):
        Logger.info(f"Hybrid solver: {msg}")
        if on_progress:
            try:
                on_progress(msg)
            except Exception:
                pass

    try:
        # Start browser creation in a background thread while HTTP phase runs
        _progress("Starting browser in background...")
        browser_result = {"driver": None, "error": None}

        def _start_browser():
            try:
                from app.agent.captcha_solver import _create_driver
                browser_result["driver"] = _create_driver()
            except Exception as e:
                browser_result["error"] = e

        browser_thread = threading.Thread(target=_start_browser, daemon=True)
        browser_thread.start()

        # Phase 1: HTTP - get config and send reports (runs in parallel with browser startup)
        phase_data = _http_phase(session, captcha_url, _progress)
        if not phase_data:
            _progress("HTTP phase failed.")
            browser_thread.join(timeout=5)
            if browser_result["driver"]:
                browser_result["driver"].quit()
            return None

        # Wait for browser to be ready
        browser_thread.join(timeout=15)
        if browser_result["error"]:
            Logger.error(f"Hybrid solver: browser startup failed: {browser_result['error']}")
            return None

        driver = browser_result["driver"]
        if not driver:
            Logger.error("Hybrid solver: browser not ready")
            return None

        _progress("Browser ready. Proceeding with captcha solve...")

        # Phase 2: Browser - navigate, drag slider, capture x5sec
        x5sec = _browser_phase_with_driver(session, phase_data, driver, _progress)

        if x5sec:
            Logger.success(f"Hybrid solver: x5sec obtained ({len(x5sec)} chars)")
        else:
            Logger.warn("Hybrid solver: no x5sec cookie obtained")

        return x5sec

    except Exception as e:
        Logger.error(f"Hybrid solver: error: {e}")
        import traceback
        Logger.error(traceback.format_exc())
        return None


def _wait_for_x5sec(driver, timeout: float = 25.0) -> str | None:
    """Poll for the x5sec cookie after the slider drag.

    AWSC verification is not instant, and a single check after a fixed sleep
    misses the token when the server takes longer than that sleep. Poll both
    CDP (cross-domain) and page cookies until the deadline, and revisit
    chat.qwen.ai if the punish page redirected away after a successful slide.
    """
    deadline = time.time() + timeout
    redirected = False
    last_error = None

    while time.time() < deadline:
        try:
            result = driver.execute_cdp_cmd("Network.getAllCookies", {})
            for cookie in result.get("cookies", []):
                if cookie["name"] == "x5sec":
                    Logger.info(
                        f"Hybrid solver: x5sec found via CDP "
                        f"(domain: {cookie.get('domain')})"
                    )
                    return cookie["value"]
        except Exception as e:
            last_error = e

        try:
            for cookie in driver.get_cookies():
                if cookie["name"] == "x5sec":
                    return cookie["value"]
        except Exception as e:
            last_error = e

        if not redirected:
            try:
                current_url = driver.current_url
            except Exception:
                current_url = ""
            if current_url and "_____tmd_____" not in current_url:
                redirected = True
                Logger.info(
                    "Hybrid solver: redirected after solve, revisiting chat.qwen.ai"
                )
                try:
                    driver.get("https://chat.qwen.ai/")
                except Exception:
                    pass

        time.sleep(0.5)

    if last_error:
        Logger.warn(f"Hybrid solver: x5sec polling ended without token: {last_error}")
    return None


def _browser_phase_with_driver(session, phase_data: dict, driver, _progress) -> str | None:
    """
    Browser phase using a pre-created driver.
    Navigate to captcha URL, drag slider, capture x5sec.
    """
    from selenium.webdriver.common.by import By
    from app.agent.captcha_solver import _drag_slider_cdp

    captcha_url = phase_data["referer"]

    try:
        # Set cookies via CDP before any navigation
        _progress("Setting session cookies...")
        for cookie in session.cookies:
            try:
                driver.execute_cdp_cmd("Network.setCookie", {
                    "name": cookie.name,
                    "value": cookie.value,
                    "domain": cookie.domain or "chat.qwen.ai",
                    "path": cookie.path or "/",
                })
            except Exception:
                pass

        # Block only non-essential media/tracking resources. The AWSC widget
        # needs its CSS, images/fonts, and o.alicdn.com scripts to render and
        # position the slider correctly.
        _progress("Setting up resource blocking...")
        try:
            driver.execute_cdp_cmd("Network.enable", {})
            driver.execute_cdp_cmd("Network.setBlockedURLs", {
                "urls": [
                    "*aplus_int*", "*aplus_v2*", "*tracker*", "*beacon*",
                    "*.mp4", "*.webm", "*.ogg",
                ]
            })
        except Exception:
            pass

        # Navigate to captcha URL
        _progress("Navigating to captcha page...")
        driver.get(captcha_url)

        # Poll for slider element (faster than WebDriverWait)
        _progress("Waiting for slider widget...")
        slider_elem = None
        poll_start = time.time()
        poll_timeout = 12

        while time.time() - poll_start < poll_timeout:
            try:
                slider_elem = driver.find_element(By.CSS_SELECTOR, "#nc_1_n1z")
                if slider_elem:
                    break
            except Exception:
                pass
            for selector in [".btn_slide", ".nc_iconfont"]:
                try:
                    slider_elem = driver.find_element(By.CSS_SELECTOR, selector)
                    if slider_elem:
                        break
                except Exception:
                    continue
            if slider_elem:
                break
            time.sleep(0.15)

        if not slider_elem:
            Logger.error("Hybrid solver: slider element not found")
            return None

        _progress("Slider found. Computing drag distance...")
        time.sleep(0.5)

        # Compute drag distance
        track_width = 300
        try:
            track_elem = driver.find_element(By.CSS_SELECTOR, "#nc_1_n1t")
            if track_elem:
                track_width = track_elem.size['width']
        except Exception:
            pass

        slider_width = slider_elem.size['width']
        drag_distance = track_width - slider_width + 5

        _progress(f"Dragging slider {drag_distance}px...")

        # Use the proven sigmoid-easing drag from the full browser solver.
        _drag_slider_cdp(driver, slider_elem, drag_distance)

        # AWSC verification can take several seconds; poll for the token
        # instead of checking once after a fixed delay.
        _progress("Waiting for verification...")
        return _wait_for_x5sec(driver, timeout=25)

    except Exception as e:
        Logger.error(f"Hybrid solver: browser phase error: {e}")
        import traceback
        Logger.error(traceback.format_exc())
        return None
    finally:
        driver.quit()
