"""
Manual captcha solver for the Qwen chat API.

The AWSC behavioral analysis rejects synthetic (CDP-drawn) trajectories on
many accounts — every automated verify returns code 300 ("Verification
failed") regardless of position or trajectory quality. The standalone punish
URL rejects even correct manual solves (validation is bound to the browser
session that triggered the challenge), so the solve is done by hand on the
real chat.qwen.ai app page: a **visible** browser window opens logged into the
account, the user solves the inline captcha there, and the resulting ``x5sec``
cookie is captured and returned. Microsoft Edge is used (Chrome as fallback) —
the AWSC risk engine accepts the real Edge engine on the affected setups.

Flow:
1. Open https://chat.qwen.ai/ in a visible Edge browser (Chrome as fallback)
2. Copy session cookies (JWT ``token`` included) into the browser so it is logged in
3. Wait for the user to solve the inline captcha by hand
4. Poll for the x5sec cookie until it appears, then return it
"""

import sys
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.chrome.options import Options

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


def _find_bundled_edge():
    """Locate Microsoft Edge + msedgedriver bundled next to the executable.

    Expected layout (mirrors the chrome/ layout):
        Windows:
            <base>/edge/edge-win64/msedge.exe
            <base>/edge/msedgedriver.exe
        Linux:
            <base>/edge/edge-linux64/msedge
            <base>/edge/msedgedriver

    Returns (edge_binary_path, edgedriver_path); either may be None when absent.
    Using explicit paths bypasses selenium-manager entirely.
    """
    base = _base_dir()

    if sys.platform == "win32":
        edge_binary = base / "edge" / "edge-win64" / "msedge.exe"
        edgedriver = base / "edge" / "msedgedriver.exe"
    else:
        # Linux / macOS
        edge_binary = base / "edge" / "edge-linux64" / "msedge"
        edgedriver = base / "edge" / "msedgedriver"
        if not edgedriver.exists():
            edgedriver = base / "edge" / "edge-linux64" / "msedgedriver"

    return (
        str(edge_binary) if edge_binary.exists() else None,
        str(edgedriver) if edgedriver.exists() else None,
    )


def _hide_automation_fingerprint(driver):
    """Hide the webdriver fingerprint via CDP (Chromium/Edge)."""
    driver.execute_cdp_cmd("Page.addScriptToEvaluateOnNewDocument", {
        "source": """
            Object.defineProperty(navigator, 'webdriver', {get: () => undefined});
            window.navigator.chrome = {runtime: {}};
            Object.defineProperty(navigator, 'plugins', {get: () => [1, 2, 3, 4, 5]});
            Object.defineProperty(navigator, 'languages', {get: () => ['en-US', 'en']});
        """
    })
    return driver


def _create_driver(headless: bool = True):
    """Create and configure a WebDriver with anti-detection measures.

    Microsoft Edge is tried first — the AWSC risk engine accepts the real Edge
    engine on the affected setups — with Chrome as the fallback (e.g. hosting
    servers that bundle Chrome next to the executable). ``headless=False``
    opens a visible window — the manual solve flow, so the user can solve the
    captcha by hand (the AWSC behavioral analysis rejects synthetic/CDP-drawn
    trajectories regardless of position).
    """
    try:
        return _create_edge_driver(headless)
    except Exception as edge_err:
        Logger.warn(
            f"Captcha solver: Edge driver failed ({edge_err}); falling back to Chrome"
        )
    return _create_chrome_driver(headless)


def _create_edge_driver(headless: bool = True):
    """Launch Microsoft Edge (visible window when ``headless=False``)."""
    from selenium.webdriver.edge.options import Options as EdgeOptions
    from selenium.webdriver.edge.service import Service as EdgeService

    options = EdgeOptions()
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--disable-gpu")
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--window-size=1280,900")
    # Use port 0 to let the OS assign a free port, avoiding collisions
    # when multiple browser instances run concurrently.
    options.add_argument("--remote-debugging-port=0")
    options.add_argument(
        "user-agent=Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/151.0.0.0 Safari/537.36 Edg/151.0.0.0"
    )
    options.add_experimental_option("excludeSwitches", ["enable-automation"])
    options.add_experimental_option("useAutomationExtension", False)

    edge_binary, edgedriver_path = _find_bundled_edge()
    if edge_binary:
        options.binary_location = edge_binary
        Logger.info(f"Captcha solver: using bundled Edge: {edge_binary}")
    else:
        Logger.info("Captcha solver: no bundled Edge found, using system Edge")

    if edgedriver_path:
        driver = webdriver.Edge(
            service=EdgeService(executable_path=edgedriver_path), options=options
        )
    else:
        driver = webdriver.Edge(options=options)

    return _hide_automation_fingerprint(driver)


def _create_chrome_driver(headless: bool = True):
    """Launch Chrome (fallback browser when Edge is unavailable)."""
    options = Options()
    if headless:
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

    return _hide_automation_fingerprint(driver)


def _inject_session_cookies(driver, session):
    """Copy cookies from a requests.Session into the browser, then reload.

    The stored ``x5sec`` is deliberately NOT injected: when the API returns a
    captcha error the persisted x5sec is stale, and injecting it made the fresh
    browser look already-solved the instant polling started (a false positive
    that closed the window before the user could solve).
    """
    driver.get("https://chat.qwen.ai/")
    time.sleep(1)
    for cookie in session.cookies:
        if cookie.name == "x5sec":
            Logger.info("Captcha solver: not injecting the stored (stale) x5sec cookie")
            continue
        try:
            driver.add_cookie({
                "name": cookie.name,
                "value": cookie.value,
                "domain": cookie.domain or "chat.qwen.ai",
                "path": cookie.path or "/",
            })
        except Exception:
            pass
    # Reload so the SPA boots authenticated — the cookies above were added after
    # the first page load, so without this reload the page stays logged out.
    driver.get("https://chat.qwen.ai/")


def _current_x5sec(driver):
    """Return the x5sec cookie currently in the browser (any domain), or None."""
    try:
        result = driver.execute_cdp_cmd("Network.getAllCookies", {})
        for cookie in result.get("cookies", []):
            if cookie["name"] == "x5sec":
                return cookie["value"]
    except Exception:
        pass
    try:
        for cookie in driver.get_cookies():
            if cookie["name"] == "x5sec":
                return cookie["value"]
    except Exception:
        pass
    return None


def _wait_for_x5sec(driver, timeout: float = 25.0, revisit: bool = True,
                    ignore_value: str | None = None) -> str | None:
    """Poll for a NEW x5sec cookie after a manual solve.

    AWSC verification is not instant — a single check after a fixed sleep misses
    the token when the server takes longer than the sleep. Poll both CDP
    (cross-domain) and page cookies until the deadline. When ``revisit`` is set
    (the punish-page flow), also revisit chat.qwen.ai if the page redirected
    away after a successful solve; the inline chat.qwen.ai flow passes
    ``revisit=False`` because the page already IS chat.qwen.ai.

    ``ignore_value`` is the x5sec present before the user started solving (e.g.
    one the page set on load); a cookie with that value never counts as a solve.
    """
    deadline = time.time() + timeout
    redirected = False
    last_error = None

    while time.time() < deadline:
        try:
            result = driver.execute_cdp_cmd("Network.getAllCookies", {})
            for cookie in result.get("cookies", []):
                if cookie["name"] == "x5sec" and cookie["value"] != ignore_value:
                    Logger.info(
                        f"Captcha solver: x5sec found via CDP "
                        f"(domain: {cookie.get('domain')})"
                    )
                    return cookie["value"]
        except Exception as e:
            last_error = e

        try:
            for cookie in driver.get_cookies():
                if cookie["name"] == "x5sec" and cookie["value"] != ignore_value:
                    return cookie["value"]
        except Exception as e:
            last_error = e

        if revisit and not redirected:
            try:
                current_url = driver.current_url
            except Exception:
                current_url = ""
            if current_url and "_____tmd_____" not in current_url:
                redirected = True
                Logger.info(
                    "Captcha solver: redirected after solve, revisiting chat.qwen.ai"
                )
                try:
                    driver.get("https://chat.qwen.ai/")
                except Exception:
                    pass

        time.sleep(0.5)

    if last_error:
        Logger.warn(f"Captcha solver: x5sec polling ended without token: {last_error}")
    return None


def solve_captcha(session, on_progress=None, timeout: float = 180.0) -> str | None:
    """
    Solve the captcha by opening a visible browser on the real chat.qwen.ai page.

    This is the default (and only) path: the AWSC behavioral analysis rejects
    synthetic/CDP-drawn trajectories, and the standalone punish URL rejects even
    correct manual solves (validation is bound to the browser session that
    triggered the challenge). The session cookies are injected so the browser
    opens logged into chat.qwen.ai; the user solves the inline captcha there,
    and the x5sec cookie is polled until the deadline and returned.

    Args:
        session: The requests.Session whose cookies will be injected into the browser.
        on_progress: Optional callable receiving human-readable progress strings.
        timeout: How long to wait (seconds) for the user to finish and the
            x5sec cookie to appear.

    Returns:
        The x5sec cookie value on success, or None on timeout/failure.
    """
    return solve_captcha_manual(session, on_progress, timeout)


def solve_captcha_manual(session, on_progress=None, timeout: float = 180.0) -> str | None:
    """Open a visible browser logged into chat.qwen.ai so the user can solve the captcha.

    The AWSC behavioral analysis rejects synthetic (CDP-drawn) trajectories
    regardless of position — every automated verify returns code 300
    ("other-punish") on affected accounts. The standalone punish URL fails even
    with a correct human drag because validation is bound to the browser session
    that triggered the challenge. Opening the real chat.qwen.ai page with the
    session cookies injected makes the captcha appear inline (as it does during
    normal browsing), where a real human drag passes. This mirrors the proven
    `qwen_account_creator` pattern.

    The session cookies (including the JWT ``token`` cookie) are injected so
    the browser is logged into chat.qwen.ai as the account; the x5sec cookie is
    polled until the deadline and returned on success.

    Args:
        session: The requests.Session whose cookies will be injected into the browser.
        on_progress: Optional callable receiving human-readable progress strings.
        timeout: How long to wait (seconds) for the user to finish and the
            x5sec cookie to appear.

    Returns:
        The x5sec cookie value on success, or None on timeout/failure.
    """

    def _progress(message: str) -> None:
        Logger.info(f"Captcha solver (manual): {message}")
        if on_progress is not None:
            try:
                on_progress(message)
            except Exception:  # noqa: BLE001
                pass

    _progress("Opening chat.qwen.ai in a browser window...")
    driver = _create_driver(headless=False)
    try:
        # Injects the session cookies (JWT `token` cookie included) and reloads
        # so the browser is logged into chat.qwen.ai. The stale x5sec is NOT
        # injected (see _inject_session_cookies).
        _inject_session_cookies(driver, session)

        # Let the SPA boot so the inline captcha can appear before polling.
        time.sleep(4)

        # A page load can itself set an x5sec (the WAF clearing the HTML
        # request); ignore that one — only a value that appears after the solve
        # counts.
        baseline_x5sec = _current_x5sec(driver)
        if baseline_x5sec:
            Logger.info("Captcha solver: ignoring the pre-existing x5sec from the page load")

        _progress(
            "chat.qwen.ai is open and logged in. Solve the captcha if it appears; "
            "if not, send any message in the chat to trigger it (log in first if "
            "you're prompted). Keep this window open, then return to the terminal."
        )
        x5sec = _wait_for_x5sec(
            driver, timeout=timeout, revisit=False, ignore_value=baseline_x5sec
        )
        if x5sec:
            Logger.success(
                f"Captcha solver (manual): x5sec obtained ({len(x5sec)} chars)"
            )
        else:
            Logger.warn("Captcha solver (manual): timed out without x5sec")
        return x5sec
    except Exception as e:
        Logger.error(f"Captcha solver (manual): error: {e}")
        import traceback
        Logger.error(traceback.format_exc())
        return None
    finally:
        driver.quit()
