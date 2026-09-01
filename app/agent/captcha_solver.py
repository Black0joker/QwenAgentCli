"""
Automated captcha solver for the Qwen chat API.

Uses Selenium with CDP (Chrome DevTools Protocol) mouse events to solve
the AWSC 'slide to verify' captcha that appears when the server returns
a FAIL_SYS_USER_VALIDATE error with a punish URL.

Flow:
1. Open the captcha punish URL in a headless Chrome browser
2. Copy session cookies into the browser for authentication context
3. Wait for the AWSC nc slider widget to load
4. Drag the slider button across the full track using CDP mouse events
5. Capture the x5sec cookie from the browser after successful verification
"""

import sys
import time
import math
import random
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC

from app.agent.logger import Logger


def _base_dir():
    """Directory that holds runtime assets (exe dir when frozen, project root in dev)."""
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).parent
    return Path(__file__).parent.parent.parent


def _find_bundled_chrome():
    """Locate Chrome for Testing + chromedriver bundled next to the executable.

    Expected layout (created by setup_chrome.py):
        Windows:
            <base>/chrome/chrome-win64/chrome.exe
            <base>/chrome/chromedriver.exe
        Linux:
            <base>/chrome/chrome-linux64/chrome
            <base>/chrome/chromedriver

    Returns (chrome_binary_path, chromedriver_path); either may be None when absent.
    Using explicit paths bypasses selenium-manager entirely, which is required on
    hosting servers that have no Chrome installed and no disk space to download one.
    """
    base = _base_dir()

    if sys.platform == "win32":
        chrome_binary = base / "chrome" / "chrome-win64" / "chrome.exe"
        chromedriver = base / "chrome" / "chromedriver.exe"
    else:
        # Linux / macOS
        chrome_binary = base / "chrome" / "chrome-linux64" / "chrome"
        chromedriver = base / "chrome" / "chromedriver"
        # Also check for chromedriver inside the linux64 subdirectory
        if not chromedriver.exists():
            chromedriver = base / "chrome" / "chrome-linux64" / "chromedriver"

    return (
        str(chrome_binary) if chrome_binary.exists() else None,
        str(chromedriver) if chromedriver.exists() else None,
    )


def _create_driver():
    """Create and configure a headless Chrome WebDriver with anti-detection measures."""
    options = Options()
    options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--window-size=1280,900")
    # Use port 0 to let the OS assign a free port, avoiding collisions
    # when multiple Chrome instances run concurrently.
    options.add_argument("--remote-debugging-port=0")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36"
    )
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    chrome_binary, chromedriver_path = _find_bundled_chrome()
    if chrome_binary:
        options.binary_location = chrome_binary
        Logger.info(f"Captcha solver: using bundled Chrome: {chrome_binary}")
    else:
        Logger.info("Captcha solver: no bundled Chrome found, falling back to system Chrome")

    try:
        if chromedriver_path:
            from selenium.webdriver.chrome.service import Service
            driver = webdriver.Chrome(service=Service(executable_path=chromedriver_path), options=options)
        else:
            driver = webdriver.Chrome(options=options)
    except Exception as e:
        error_msg = str(e)
        if "Status code was: 127" in error_msg:
            Logger.error(
                "Captcha solver: chromedriver failed to start (exit code 127). "
                "This usually means a shared library is missing. "
                "Install Chrome dependencies with: "
                "apt-get install -y libnss3 libatk1.0-0 libatk-bridge2.0-0 "
                "libcups2 libdrm2 libxkbcommon0 libxcomposite1 libxdamage1 "
                "libxrandr2 libgbm1 libpango-1.0-0 libcairo2 libasound2 "
                "libxshmfence1 libx11-xcb1"
            )
        elif "unexpectedly exited" in error_msg:
            Logger.error(
                f"Captcha solver: chromedriver exited unexpectedly: {error_msg}. "
                "Ensure Chrome/Chromium is installed and compatible with the chromedriver version."
            )
        raise

    # Hide webdriver fingerprint via CDP
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
        "source": """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.navigator.chrome = {runtime: {}};
            Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
            Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
        """
    })

    return driver


def _inject_session_cookies(driver, session):
    """Copy cookies from a requests.Session into the browser."""
    driver.get("https://chat.qwen.ai/")
    time.sleep(1)
    for cookie in session.cookies:
        try:
            driver.add_cookie({
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain or "chat.qwen.ai",
                "path": cookie.path or "/",
            })
        except Exception:
            pass


def _find_slider(driver):
    """Locate the AWSC nc slider button element. Returns the element or None."""
    wait = WebDriverWait(driver, 20)
    try:
        elem = wait.until(
            EC.presence_of_element_located((By.CSS_SELECTOR, "#nc_1_n1z"))
        )
        return elem
    except Exception:
        pass

    for selector in [".btn_slide", ".nc_iconfont"]:
        try:
            elem = driver.find_element(By.CSS_SELECTOR, selector)
            if elem:
                return elem
        except Exception:
            continue

    return None


def _get_track_width(driver):
    """Get the slider track width in pixels."""
    for selector in ["#nc_1_n1t", "#nc_1_wrapper"]:
        try:
            elem = driver.find_element(By.CSS_SELECTOR, selector)
            return elem.size['width']
        except Exception:
            continue
    return 300  # default from AWSC CSS


def _drag_slider_cdp(driver, slider_elem, drag_distance):
    """
    Drag the slider using CDP Input.dispatchMouseEvent for low-level,
    hard-to-detect mouse simulation with sigmoid easing.
    """
    slider_loc = slider_elem.location
    slider_size = slider_elem.size
    start_x = slider_loc['x'] + slider_size['width'] // 2
    start_y = slider_loc['y'] + slider_size['height'] // 2

    Logger.info(f"Captcha solver: slider at ({start_x}, {start_y}), drag {drag_distance}px")

    # Mouse down
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mousePressed",
        "x": start_x,
        "y": start_y,
        "button": "left",
        "clickCount": 1,
    })
    time.sleep(0.2)

    # Move in increments with sigmoid easing
    steps = 50
    total_moved = 0
    current_x = start_x
    current_y = start_y

    for i in range(steps):
        t = (i + 1) / steps
        prev_t = i / steps
        ease_curr = 1 / (1 + math.exp(-10 * (t - 0.5)))
        ease_prev = 1 / (1 + math.exp(-10 * (prev_t - 0.5)))
        step_distance = drag_distance * (ease_curr - ease_prev)
        step_distance = max(step_distance, 0.5)

        current_x += step_distance
        current_y = start_y + random.uniform(-1.5, 1.5)

        driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
            "type": "mouseMoved",
            "x": int(current_x),
            "y": int(current_y),
            "button": "left",
        })
        total_moved += step_distance
        time.sleep(random.uniform(0.005, 0.015))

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

    time.sleep(0.1)

    # Mouse up
    driver.execute_cdp_cmd("Input.dispatchMouseEvent", {
        "type": "mouseReleased",
        "x": int(current_x),
        "y": start_y,
        "button": "left",
        "clickCount": 1,
    })


def _extract_x5sec(driver):
    """
    Extract the x5sec cookie from the browser after the slider is solved.
    Checks CDP getAllCookies first (cross-domain), then page cookies,
    then navigates back to chat.qwen.ai if redirected.
    """
    time.sleep(3)

    # Try CDP getAllCookies (works across domains)
    try:
        result = driver.execute_cdp_cmd("Network.getAllCookies", {})
        for c in result.get("cookies", []):
            if c["name"] == "x5sec":
                Logger.info(f"Captcha solver: x5sec found via CDP (domain: {c.get('domain')})")
                return c["value"]
    except Exception as e:
        Logger.warn(f"Captcha solver: CDP getAllCookies failed: {e}")

    # Fallback: current page cookies
    for c in driver.get_cookies():
        if c["name"] == "x5sec":
            return c["value"]

    # If redirected away from the punish page, captcha was solved
    current_url = driver.current_url
    if "_____tmd_____" not in current_url:
        Logger.info("Captcha solver: redirected after solve, navigating back for cookies...")
        driver.get("https://chat.qwen.ai/")
        time.sleep(2)
        for c in driver.get_cookies():
            if c["name"] == "x5sec":
                return c["value"]
        # One more CDP attempt
        try:
            result = driver.execute_cdp_cmd("Network.getAllCookies", {})
            for c in result.get("cookies", []):
                if c["name"] == "x5sec":
                    return c["value"]
        except Exception:
            pass

    return None


def solve_captcha(session, captcha_url: str, on_progress=None) -> str | None:
    """
    Solve the slider captcha and return the x5sec token.

    Attempts the hybrid solver first (HTTP + minimal browser for token generation).
    Falls back to the full browser-based solver if the hybrid method fails.

    Args:
        session: The requests.Session whose cookies will be injected into the browser.
        captcha_url: The punish URL returned by the API on captcha trigger.
        on_progress: Optional callable receiving human-readable progress strings
            as the solver works through each stage.

    Returns:
        The x5sec cookie value on success, or None on failure.
    """
    # Try the hybrid solver first (HTTP + minimal browser)
    try:
        from app.agent.captcha_solver_hybrid import solve_captcha_hybrid
        Logger.info("Captcha solver: attempting hybrid HTTP+browser solve...")
        x5sec = solve_captcha_hybrid(session, captcha_url, on_progress)
        if x5sec:
            return x5sec
        Logger.warn("Captcha solver: hybrid method failed, falling back to full browser...")
    except Exception as e:
        Logger.warn(f"Captcha solver: hybrid method error ({e}), falling back to full browser...")

    # Fall back to full browser-based solver
    return _solve_captcha_browser(session, captcha_url, on_progress)


def _solve_captcha_browser(session, captcha_url: str, on_progress=None) -> str | None:
    """
    Solve the slider captcha using a headless browser (original method).

    Args:
        session: The requests.Session whose cookies will be injected into the browser.
        captcha_url: The punish URL returned by the API on captcha trigger.
        on_progress: Optional callable receiving human-readable progress strings
            as the solver works through each stage.

    Returns:
        The x5sec cookie value on success, or None on failure.
    """

    def _progress(message: str) -> None:
        """Emit a progress message to the logger and the optional UI callback."""
        Logger.info(f"Captcha solver: {message}")
        if on_progress is not None:
            try:
                on_progress(message)
            except Exception:
                pass

    _progress("Opening captcha page...")
    driver = _create_driver()

    try:
        _inject_session_cookies(driver, session)

        _progress("Navigating to the captcha page...")
        driver.get(captcha_url)
        time.sleep(3)

        _progress("Waiting for the slider widget to load...")
        slider_elem = _find_slider(driver)
        if not slider_elem:
            Logger.error("Captcha solver: slider element not found")
            _progress("The slider widget could not be found. Captcha was not solved.")
            return None

        _progress("Slider found. Computing the drag distance...")
        time.sleep(2)

        track_width = _get_track_width(driver)
        slider_width = slider_elem.size['width']
        drag_distance = track_width - slider_width + 5

        _progress(f"Sliding the handle across {drag_distance}px...")
        _drag_slider_cdp(driver, slider_elem, drag_distance)

        _progress("Verifying the slide and reading the security token...")
        x5sec = _extract_x5sec(driver)
        if x5sec:
            Logger.success(f"Captcha solver: x5sec obtained ({len(x5sec)} chars)")
        else:
            Logger.warn("Captcha solver: no x5sec cookie obtained")

        return x5sec

    except Exception as e:
        Logger.error(f"Captcha solver: error: {e}")
        import traceback
        Logger.error(traceback.format_exc())
        return None
    finally:
        driver.quit()
