#!/usr/bin/env python3
"""
Qwen Account Creator - End-to-end Qwen Chat account creation.

Combines:
  * Temporary email generation (mail.tm API)
  * Qwen Chat registration (with WAF captcha handling)
  * Activation email monitoring
  * Automatic account activation

Flow:
  1. Create a temporary mail.tm inbox (random address + password)
  2. Register a Qwen Chat account using that inbox
  3. Poll the inbox for the Qwen activation email (from qwenlm@service.qwenlm.ai)
  4. Extract the activation link
  5. Visit the activation link to activate the Qwen account
  6. Return the full credential bundle
"""

import os
import re
import json
import time
import random
import string
import hashlib
import uuid
import logging
import webbrowser
import threading
from datetime import datetime
from pathlib import Path
from typing import Optional

import requests
from app.agent.module import _BASE
# Import client helpers for post-creation setup (shared prompt resolution).
try:
    from app.agent.module import QwenClient, create_client, get_system_prompt_path, compose_system_prompt
except ImportError:
    QwenClient = None
    create_client = None
    get_system_prompt_path = None
    compose_system_prompt = None

# =============================================================================
# Logging configuration
# =============================================================================

logger = logging.getLogger("qwen_account_creator")
logger.addHandler(logging.NullHandler())
logger.propagate = False


# =============================================================================
# Utility helpers
# =============================================================================

def hash_password_sha256(password: str) -> str:
    """Hash password using SHA256 algorithm (required by Qwen signup API)."""
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def generate_random_string(length: int = 12,
                           chars: str = string.ascii_lowercase + string.digits) -> str:
    """Generate a random alphanumeric string of `length`."""
    return "".join(random.choice(chars) for _ in range(length))


# =============================================================================
# Mail.tm - Temporary email client
# =============================================================================

class MailCreator:
    """Client for the mail.tm temporary inbox API."""

    def __init__(self):
        self.base_url = "https://api.mail.tm"
        self.headers = {
            "Host": "api.mail.tm",
            "sec-ch-ua-platform": '"Windows"',
            "user-agent": (
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/150.0.0.0 Safari/537.36"
            ),
            "sec-ch-ua": '"Not;A=Brand";v="8", "Chromium";v="150", "Brave";v="150"',
            "sec-ch-ua-mobile": "?0",
            "sec-gpc": "1",
            "accept-language": "en-US,en;q=0.7",
            "origin": "https://mail.tm",
            "sec-fetch-site": "same-site",
            "sec-fetch-mode": "cors",
            "sec-fetch-dest": "empty",
            "referer": "https://mail.tm/",
            "priority": "u=1, i",
        }
        self.token = None
        self.account_id = None
        self.email = None
        self.password = None

    # ----- retry helper (handles HTTP 429 Too Many Requests) ----------------
    def _request_with_retry(self, method, url, headers,
                            json_payload=None, max_retries=5, base_delay=2.0):
        last_error = None
        for attempt in range(max_retries + 1):
            try:
                if method.upper() == "GET":
                    response = requests.get(url, headers=headers, timeout=30)
                else:
                    response = requests.post(url, headers=headers,
                                             json=json_payload, timeout=30)
            except requests.exceptions.RequestException as e:
                last_error = e
                time.sleep(base_delay * (2 ** attempt))
                continue

            if response.status_code != 429:
                return response

            retry_after = response.headers.get("retry-after")
            try:
                wait_seconds = float(retry_after)
            except (TypeError, ValueError):
                wait_seconds = base_delay * (2 ** attempt)
            wait_seconds = min(wait_seconds, 120)

            logger.warning("[mail.tm][429] Rate limited. Waiting %.1fs "
                           "(attempt %d/%d)...",
                           wait_seconds, attempt + 1, max_retries + 1)
            time.sleep(wait_seconds)

        if last_error is not None:
            raise last_error
        return response

    # ----- mail.tm endpoints ------------------------------------------------
    def get_domains(self):
        headers = self.headers.copy()
        headers["accept"] = "*/*"
        response = self._request_with_retry("GET", f"{self.base_url}/domains", headers)
        response.raise_for_status()
        data = response.json()
        domains = [
            m["domain"] for m in data.get("hydra:member", []) if m.get("isActive")
        ]
        if not domains:
            raise Exception("No active mail.tm domains available")
        return domains

    def create_account(self, email=None, password=None):
        if not email or not password:
            domain = random.choice(self.get_domains())
            username = generate_random_string(12)
            email = f"{username}@{domain}"
            password = generate_random_string(16)

        headers = self.headers.copy()
        headers["accept"] = "application/json"
        headers["content-type"] = "application/json"
        payload = {"address": email, "password": password}

        response = self._request_with_retry(
            "POST", f"{self.base_url}/accounts", headers, json_payload=payload
        )
        response.raise_for_status()
        data = response.json()
        self.email = email
        self.password = password
        self.account_id = data.get("id")
        return {"id": self.account_id, "email": self.email, "password": self.password}

    def login(self):
        if not self.email or not self.password:
            raise Exception("No mail.tm credentials. Create an account first.")

        headers = self.headers.copy()
        headers["accept"] = "application/json"
        headers["content-type"] = "application/json"
        payload = {"address": self.email, "password": self.password}

        response = self._request_with_retry(
            "POST", f"{self.base_url}/token", headers, json_payload=payload
        )
        response.raise_for_status()
        data = response.json()
        self.token = data.get("token")
        self.account_id = data.get("id")
        return {"token": self.token, "account_id": self.account_id}

    def create_and_login(self, email=None, password=None):
        account = self.create_account(email, password)
        self.login()
        return account

    def get_messages(self):
        if not self.token:
            raise Exception("Not authenticated with mail.tm. Login first.")
        headers = self.headers.copy()
        headers["authorization"] = f"Bearer {self.token}"
        headers["accept"] = "*/*"
        response = self._request_with_retry(
            "GET", f"{self.base_url}/messages", headers
        )
        response.raise_for_status()
        return response.json().get("hydra:member", [])

    def get_message(self, message_id):
        if not self.token:
            raise Exception("Not authenticated with mail.tm. Login first.")
        headers = self.headers.copy()
        headers["authorization"] = f"Bearer {self.token}"
        headers["accept"] = "*/*"
        response = self._request_with_retry(
            "GET", f"{self.base_url}/messages/{message_id}", headers
        )
        response.raise_for_status()
        return response.json()

    def find_qwen_activation_email(self,
                                   target_sender="qwenlm@service.qwenlm.ai",
                                   max_wait=240, poll_interval=10):
        """
        Poll the inbox for an email from `target_sender`, read it, and
        extract the Qwen account activation link.
        """
        if not self.token:
            raise Exception("Not authenticated with mail.tm. Login first.")

        activation_link_pattern = re.compile(
            r"https://chat\.qwen\.ai/api/v1/auths/activate"
            r"\?id=[A-Za-z0-9\-]+&token=[A-Za-z0-9]+"
        )

        deadline = time.time() + max_wait
        checked_ids = set()
        attempt = 0

        while time.time() < deadline:
            attempt += 1
            remaining = int(deadline - time.time())
            logger.info("  [poll #%d] checking inbox (remaining: %ds)...",
                        attempt, remaining)

            try:
                messages = self.get_messages()
            except Exception as e:
                logger.error("  [poll] get_messages failed: %s", e)
                messages = []

            for summary in messages:
                msg_id = summary.get("id")
                if not msg_id or msg_id in checked_ids:
                    continue
                checked_ids.add(msg_id)

                sender_info = summary.get("from") or {}
                sender_addr = sender_info.get("address", "")

                if sender_addr.lower() != target_sender.lower():
                    continue

                full = self.get_message(msg_id)
                text_body = full.get("text", "") or ""
                html_body = ""
                if full.get("html"):
                    html_body = (full["html"][0]
                                 if isinstance(full["html"], list)
                                 else full["html"])

                combined = text_body + "\n" + html_body
                match = activation_link_pattern.search(combined)
                if match:
                    return {
                        "message": full,
                        "activation_link": match.group(0),
                        "sender": sender_addr,
                        "subject": full.get("subject", ""),
                    }

            time.sleep(poll_interval)

        return None


# =============================================================================
# Qwen Chat signup
# =============================================================================

def _qwen_create_signup_request(name, email, password,
                                profile_image_url=(
                                    "https://img.alicdn.com/imgextra/i4/"
                                    "O1CN01HixsDs1PEZYpgigdP_!!6000000001809-"
                                    "0-tps-400-400.jpg")):
    hashed_password = hash_password_sha256(password)
    return {
        "name": name,
        "email": email,
        "password": hashed_password,
        "agree": True,
        "profile_image_url": profile_image_url,
        "oauth_sub": "",
        "oauth_token": "",
        "module": "chat",
    }


def _qwen_get_headers():
    request_id = str(uuid.uuid4())
    timezone = datetime.now().astimezone().strftime(
        "%a %b %d %Y %H:%M:%S GMT%z"
    )
    return {
        "Host": "chat.qwen.ai",
        "X-Request-Id": request_id,
        "sec-ch-ua-platform": '"Windows"',
        "Accept-Language": "en-US,en;q=0.9",
        "Timezone": timezone,
        "sec-ch-ua": '"Not;A=Brand";v="8", "Chromium";v="150", "Brave";v="150"',
        "sec-ch-ua-mobile": "?0",
        "source": "web",
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/150.0.0.0 Safari/537.36"
        ),
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json",
        "Version": "0.2.76",
        "bx-v": "2.5.36",
        "Sec-GPC": "1",
        "Origin": "https://chat.qwen.ai",
        "Sec-Fetch-Site": "same-origin",
        "Sec-Fetch-Mode": "cors",
        "Sec-Fetch-Dest": "empty",
        "Referer": "https://chat.qwen.ai/auth?mode=register",
    }


def _qwen_create_session():
    session = requests.Session()
    session.cookies.update({
        "qwen-theme": "light",
        "qwen-locale": "en-US",
        "x-ap": "na-vancouver-pop",
    })
    return session


def _qwen_extract_waf_tokens(html_content: str):
    pattern = (r'<textarea id="renderData" style="display:none">'
               r'var requestInfo = ({.*?});</textarea>')
    match = re.search(pattern, html_content, re.DOTALL)
    if not match:
        return None
    try:
        request_info = json.loads(match.group(1))
    except (json.JSONDecodeError, KeyError):
        return None

    u_atoken = request_info.get("token")
    u_asig = request_info.get("traceid")
    refer = request_info.get("refer")
    if not (u_atoken and u_asig):
        return None

    captcha_js_match = re.search(
        r'(//[a-zA-Z0-9./_-]*?captcha[a-zA-Z0-9./_?=&%-]*?'
        r'AliyunCaptcha\.js[^"\'>\s]*)',
        html_content,
    )
    captcha_js_url = None
    if captcha_js_match:
        url = captcha_js_match.group(1)
        if url.startswith("//"):
            url = "https:" + url
        captcha_js_url = url

    captcha_endpoint = None
    captcha_endpoint_match = re.search(
        r'"captchaEndpoint"\s*:\s*\[([^\]]+)\]', html_content
    )
    if captcha_endpoint_match:
        try:
            captcha_endpoint = json.loads(
                "[" + captcha_endpoint_match.group(1) + "]"
            )
        except json.JSONDecodeError:
            captcha_endpoint = captcha_endpoint_match.group(1).strip()

    waf_aa = re.search(
        r'<meta name="aliyun_waf_aa" content="([^"]+)">', html_content
    )
    waf_bb = re.search(
        r'<meta name="aliyun_waf_bb" content="([^"]+)">', html_content
    )

    captcha_config = {
        "userId": request_info.get("userId"),
        "userUserId": request_info.get("userUserId"),
        "SceneId": request_info.get("sceneId"),
        "region": request_info.get("region"),
        "UserCertifyId": request_info.get("traceid"),
        "token": u_atoken,
        "language": "en",
    }

    return {
        "u_atoken": u_atoken,
        "u_asig": u_asig,
        "u_aref": refer if refer else "undefined",
        "request_info": request_info,
        "captcha_js_url": captcha_js_url,
        "captcha_endpoint": captcha_endpoint,
        "captcha_config": captcha_config,
        "waf_aa": waf_aa.group(1) if waf_aa else None,
        "waf_bb": waf_bb.group(1) if waf_bb else None,
    }


def _qwen_start_local_server(html_content: str, port: int,
                             shutdown_event: threading.Event):
    from http.server import HTTPServer, BaseHTTPRequestHandler
    import urllib.parse

    result = {
        "u_atoken": None, "u_asig": None, "u_aref": None, "form_data": None
    }

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def _send(self, code, body, ctype="text/html; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._send(200, html_content.encode("utf-8"))

        def do_POST(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            result["u_atoken"] = (qs.get("u_atoken") or [None])[0]
            result["u_asig"] = (qs.get("u_asig") or [None])[0]
            result["u_aref"] = (qs.get("u_aref") or [None])[0]
            length = int(self.headers.get("Content-Length", "0") or 0)
            result["form_data"] = (
                self.rfile.read(length).decode("utf-8", errors="replace")
                if length else ""
            )
            success_page = (
                b"<html><body><h2>Captcha solved. You can close this tab.</h2>"
                b"<p>The Python script has the tokens and will continue.</p>"
                b"</body></html>"
            )
            self._send(200, success_page)
            shutdown_event.set()

    server = HTTPServer(("127.0.0.1", port), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, result


def _qwen_request_with_retry(session, method, url, headers,
                             json_payload=None, max_retries=5, base_delay=2.0):
    """Run a Qwen API request with automatic retry on HTTP 429."""
    last_error = None
    for attempt in range(max_retries + 1):
        try:
            logger.debug("    [attempt %d/%d] %s %s",
                         attempt + 1, max_retries + 1, method, url)
            if method.upper() == "GET":
                response = session.get(url, headers=headers, timeout=30)
            else:
                response = session.post(url, headers=headers,
                                        json=json_payload, timeout=30)
            logger.debug("    Response: %d", response.status_code)
        except requests.exceptions.RequestException as e:
            logger.error("    Request failed: %s: %s", type(e).__name__, e)
            last_error = e
            wait = base_delay * (2 ** attempt)
            logger.info("    Waiting %.1fs before retry...", wait)
            time.sleep(wait)
            continue

        if response.status_code != 429:
            return response

        retry_after = response.headers.get("retry-after")
        try:
            wait_seconds = float(retry_after)
        except (TypeError, ValueError):
            wait_seconds = base_delay * (2 ** attempt)
        wait_seconds = min(wait_seconds, 120)

        logger.warning("    [429] Rate limited. Waiting %.1fs...", wait_seconds)
        time.sleep(wait_seconds)

    if last_error is not None:
        raise last_error
    return response


def _qwen_signup_without_captcha(session, name, email, password):
    url = "https://chat.qwen.ai/api/v1/auths/signup"
    headers = _qwen_get_headers()
    payload = _qwen_create_signup_request(name, email, password)
    return _qwen_request_with_retry(session, "POST", url, headers,
                                    json_payload=payload)


def _qwen_signup_with_captcha(session, name, email, password,
                              u_atoken, u_asig, u_aref="undefined"):
    url = (
        f"https://chat.qwen.ai/api/v1/auths/signup"
        f"?u_atoken={u_atoken}&u_asig={u_asig}&u_aref={u_aref}"
    )
    headers = _qwen_get_headers()
    payload = _qwen_create_signup_request(name, email, password)
    return _qwen_request_with_retry(session, "POST", url, headers,
                                    json_payload=payload)


def qwen_signup_full_flow(name, email, password,
                          interactive=True, port=8765):
    """
    Run the full Qwen signup flow, optionally opening a browser so the
    user can solve the WAF slider captcha.
    """
    session = _qwen_create_session()

    logger.info("[Qwen] Step 1: Initial signup request...")
    initial_response = _qwen_signup_without_captcha(session, name, email, password)
    logger.info("  Status code: %d", initial_response.status_code)

    if '<textarea id="renderData"' not in initial_response.text:
        is_json = False
        try:
            initial_response.json()
            is_json = True
        except Exception:
            pass
        return {
            "success": initial_response.status_code == 200 and is_json,
            "status_code": initial_response.status_code,
            "response": initial_response,
            "session": session,
        }

    logger.info("  WAF challenge detected. Extracting tokens...")
    tokens = _qwen_extract_waf_tokens(initial_response.text)
    if not tokens:
        logger.error("  Failed to extract WAF tokens.")
        return {
            "success": False,
            "error": "Failed to extract WAF tokens",
            "initial_response": initial_response,
            "session": session,
        }

    logger.debug("  Initial u_atoken: %s", tokens["u_atoken"])
    logger.debug("  Initial u_asig: %s", tokens["u_asig"])

    if not interactive:
        return {
            "success": False,
            "status_code": initial_response.status_code,
            "initial_response": initial_response,
            "tokens": tokens,
            "session": session,
            "needs_captcha_solve": True,
        }

    shutdown_event = threading.Event()
    server, server_thread, callback_result = _qwen_start_local_server(
        initial_response.text, port, shutdown_event
    )

    local_url = f"http://127.0.0.1:{port}/"
    logger.info("  Local captcha server: %s", local_url)
    logger.info("  Opening browser - please solve the slider captcha...")

    try:
        webbrowser.open(local_url)
    except Exception as e:
        logger.warning("  (could not auto-open browser: %s)", e)
        logger.info("  Please open %s manually.", local_url)

    logger.info("  Waiting for captcha solve...")
    shutdown_event.wait()

    u_atoken = callback_result.get("u_atoken") or tokens["u_atoken"]
    u_asig = callback_result.get("u_asig") or tokens["u_asig"]
    u_aref = callback_result.get("u_aref") or "undefined"
    server.shutdown()

    logger.debug("  Captured solved u_atoken: %s", u_atoken)
    logger.debug("  Captured solved u_asig: %s", u_asig)

    if not u_atoken or not u_asig:
        return {
            "success": False,
            "error": "Failed to capture captcha tokens from callback",
            "initial_response": initial_response,
            "tokens": tokens,
            "session": session,
        }

    tokens["solved_u_atoken"] = u_atoken
    tokens["solved_u_asig"] = u_asig

    logger.info("[Qwen] Step 2: Final signup request with solved CAPTCHA...")
    final_response = _qwen_signup_with_captcha(
        session, name, email, password, u_atoken, u_asig, u_aref
    )
    logger.info("  Final status code: %d", final_response.status_code)

    is_json = False
    try:
        if final_response.text.strip().startswith("{"):
            final_response.json()
            is_json = True
    except Exception:
        is_json = False

    return {
        "success": final_response.status_code == 200 and is_json,
        "status_code": final_response.status_code,
        "response": final_response,
        "initial_response": initial_response,
        "tokens": tokens,
        "session": session,
    }


# =============================================================================
# Orchestrator - combines both flows
# =============================================================================

class QwenAccountCreator:
    """
    End-to-end orchestrator that:
      1. Creates a temporary email
      2. Registers a Qwen Chat account with that email
      3. Polls for the Qwen activation email
      4. Visits the activation link to activate the Qwen account
      5. Returns the full credential bundle
    """

    def __init__(self, qwen_username=None, qwen_password=None):
        self.mail = MailCreator()
        self.qwen_username = qwen_username
        self.qwen_password = qwen_password
        self.activation_result = None

    # ----- Activation -------------------------------------------------------
    def activate_account(self, activation_url: str) -> dict:
        """
        Visit the Qwen activation link (GET request) to activate the account.

        Returns:
            dict with keys: success, status_code, response_text
        """
        logger.info("[Activate] Visiting activation link...")
        logger.debug("  %s", activation_url)

        try:
            response = requests.get(
                activation_url,
                headers={
                    "User-Agent": (
                        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                        "AppleWebKit/537.36 (KHTML, like Gecko) "
                        "Chrome/150.0.0.0 Safari/537.36"
                    ),
                    "Accept": "text/html,application/xhtml+xml,"
                              "application/xml;q=0.9,*/*;q=0.8",
                },
                allow_redirects=True,
                timeout=30,
            )
        except requests.exceptions.RequestException as e:
            return {
                "success": False,
                "status_code": None,
                "response_text": str(e),
                "error": "network_error",
            }

        is_success = (
            200 <= response.status_code < 300
            or response.status_code in (301, 302, 303, 307, 308)
        )

        return {
            "success": is_success,
            "status_code": response.status_code,
            "response_text": response.text[:1000],
            "final_url": response.url,
        }

    # ----- Main orchestration ----------------------------------------------
    def create_full_account(self,
                           qwen_username: Optional[str] = None,
                           qwen_password: Optional[str] = None,
                           email_activation_wait: int = 240,
                           email_poll_interval: int = 10,
                           captcha_port: int = 8765,
                           interactive_captcha: bool = True,
                           system_prompt_choice: str = "1") -> dict:
        """
        Run the full account creation pipeline.

        Args:
            qwen_username: Display name for the Qwen account
            qwen_password: Password for the Qwen account
                           (if omitted, a random one is generated)
            email_activation_wait: Max seconds to wait for activation email
            email_poll_interval: Inbox polling interval in seconds
            captcha_port: Local port used to solve the WAF captcha
            interactive_captcha: Whether to open a browser for captcha solving
            system_prompt_choice: Prompt persona to apply ("1"/"2"/names,
                           defaults to software engineer). Reuses the shared
                           resolver so new accounts match manual selection.

        Returns:
            dict with all relevant state (emails, credentials, links, status)
        """
        result = {
            "success": False,
            "stages": {
                "email_created": False,
                "qwen_signed_up": False,
                "activation_email_received": False,
                "account_activated": False,
                "settings_configured": False,
            },
            "email": None,
            "email_password": None,
            "qwen_username": None,
            "qwen_password": None,
            "activation_link": None,
            "activation_status": None,
            "cookies": {},
            "errors": [],
        }

        # --- Defaults ------------------------------------------------------
        qwen_username = qwen_username or self.qwen_username \
                        or generate_random_string(10, string.ascii_lowercase)
        qwen_password = qwen_password or self.qwen_password \
                        or generate_random_string(16)
        self.qwen_username = qwen_username
        self.qwen_password = qwen_password
        result["qwen_username"] = qwen_username
        result["qwen_password"] = qwen_password

        # --- Stage 1: Temporary email -------------------------------------
        logger.info("=" * 70)
        logger.info("STAGE 1: Create temporary email")
        logger.info("=" * 70)
        try:
            mail_account = self.mail.create_and_login()
            result["email"] = mail_account["email"]
            result["email_password"] = mail_account["password"]
            result["stages"]["email_created"] = True
            logger.info("  Email:    %s", mail_account["email"])
            logger.info("  Password: %s", mail_account["password"])
        except Exception as e:
            result["errors"].append(f"email_creation_failed: {e}")
            return result

        # --- Stage 2: Qwen signup -----------------------------------------
        logger.info("=" * 70)
        logger.info("STAGE 2: Register Qwen account")
        logger.info("=" * 70)
        logger.info("  Username: %s", qwen_username)
        logger.info("  Email:    %s", result["email"])
        logger.info("  Password: %s", qwen_password)
        try:
            signup_result = qwen_signup_full_flow(
                name=qwen_username,
                email=result["email"],
                password=qwen_password,
                interactive=interactive_captcha,
                port=captcha_port,
            )
        except Exception as e:
            import traceback
            logger.exception("  EXCEPTION: %s: %s", type(e).__name__, e)
            result["errors"].append(f"qwen_signup_exception: {e}")
            return result

        if not signup_result.get("success"):
            err = signup_result.get("error") or \
                  f"status {signup_result.get('status_code')}"
            result["errors"].append(f"qwen_signup_failed: {err}")
            if signup_result.get("needs_captcha_solve"):
                result["needs_captcha_solve"] = True
                result["signup_result"] = signup_result
            return result

        result["stages"]["qwen_signed_up"] = True
        logger.info("  Qwen signup succeeded.")

        # --- Stage 3: Wait for activation email ---------------------------
        logger.info("=" * 70)
        logger.info("STAGE 3: Wait for Qwen activation email")
        logger.info("         (from qwenlm@service.qwenlm.ai, up to %ds)",
                    email_activation_wait)
        logger.info("=" * 70)
        activation_email = self.mail.find_qwen_activation_email(
            max_wait=email_activation_wait,
            poll_interval=email_poll_interval,
        )

        if not activation_email:
            result["errors"].append(
                "activation_email_not_received_within_timeout"
            )
            return result

        result["stages"]["activation_email_received"] = True
        result["activation_link"] = activation_email["activation_link"]
        logger.info("  Subject: %s", activation_email["subject"])
        logger.info("  Link:    %s", activation_email["activation_link"])

        # --- Stage 4: Activate the Qwen account ---------------------------
        logger.info("=" * 70)
        logger.info("STAGE 4: Activate Qwen account")
        logger.info("=" * 70)
        activation_result = self.activate_account(
            activation_email["activation_link"]
        )
        self.activation_result = activation_result
        result["activation_status"] = activation_result

        # Capture cookies from the signup session
        if signup_result.get("session") is not None:
            try:
                cookies_dict = {}
                for cookie in signup_result["session"].cookies:
                    cookies_dict[cookie.name] = cookie.value
                result["cookies"] = cookies_dict
                logger.debug("  [cookies] extracted %d cookies", len(cookies_dict))
            except Exception as e:
                logger.warning("  [cookies] failed to extract: %s", e)
                result["cookies"] = {}

        if activation_result.get("success"):
            result["stages"]["account_activated"] = True
            result["success"] = True
            logger.info("  Account activated successfully.")

            # --- Stage 5: Configure Qwen account settings -----------------
            logger.info("=" * 70)
            logger.info("STAGE 5: Configure Qwen account settings")
            logger.info("=" * 70)
            if QwenClient is not None and result.get("cookies"):
                try:
                    # QwenClient loads cookies from disk; inject the freshly
                    # created session cookies instead of passing them to the
                    # constructor (which takes only model/mode).
                    if create_client is not None:
                        client = create_client()
                    else:
                        client = QwenClient()
                    try:
                        client.session.cookies.update(result["cookies"])
                    except Exception:
                        pass
                    try:
                        client._cookies.update(result["cookies"])
                    except Exception:
                        pass

                    logger.info("  Updating account settings...")
                    settings_resp = client.update_settings()
                    logger.info("  Settings response: %s", settings_resp)

                    if get_system_prompt_path is not None:
                        system_prompt_path = get_system_prompt_path(system_prompt_choice)
                    else:
                        system_prompt_path = Path(_BASE) / "system_software_engineer.md"
                    if system_prompt_path.exists():
                        # Compose so a fresh account also gets the live MCP
                        # section, matching what the main client uploads.
                        if compose_system_prompt is not None:
                            system_prompt = compose_system_prompt(system_prompt_choice)
                        else:
                            system_prompt = system_prompt_path.read_text(encoding="utf-8")
                        logger.info("  Updating system prompt (%d chars, choice=%s)...",
                                    len(system_prompt), system_prompt_choice)
                        prompt_resp = client.update_system_prompt(system_prompt)
                        logger.info("  System prompt response: %s", prompt_resp)
                        result["stages"]["settings_configured"] = True
                    else:
                        logger.warning("  system prompt not found at %s",
                                       system_prompt_path)
                except Exception as e:
                    logger.warning("  Failed to configure settings: %s", e)
                    result["errors"].append(f"settings_config_failed: {e}")
            else:
                if QwenClient is None:
                    logger.info("  [skip] module.QwenClient not available")
                if not result.get("cookies"):
                    logger.info("  [skip] No cookies available")
        else:
            result["errors"].append(
                "activation_request_failed: "
                f"status={activation_result.get('status_code')}"
            )
            logger.error("  Activation failed: %s", activation_result)

        return result


# =============================================================================
# CLI entry point
# =============================================================================

def main():
    logger.info("=" * 70)
    logger.info("Qwen Account Creator (full pipeline)")
    logger.info("=" * 70)

    creator = QwenAccountCreator()
    result = creator.create_full_account(
        email_activation_wait=240,
        email_poll_interval=10,
        captcha_port=8765,
        interactive_captcha=True,
    )

    logger.info("=" * 70)
    logger.info("FINAL RESULT")
    logger.info("=" * 70)
    logger.info("Success:               %s", result["success"])
    logger.info("Stages:                %s", result["stages"])
    logger.info("Email:                 %s", result["email"])
    logger.info("Email password:        %s", result["email_password"])
    logger.info("Qwen username:         %s", result["qwen_username"])
    logger.info("Qwen password:         %s", result["qwen_password"])
    logger.info("Activation link:       %s", result["activation_link"])
    if result.get("cookies"):
        logger.info("Cookies:               %s", result["cookies"])
    if result.get("errors"):
        logger.error("Errors:                %s", result["errors"])
    if result.get("activation_status"):
        logger.info("Activation HTTP status: %s",
                    result["activation_status"].get("status_code"))
    logger.info("=" * 70)

    # Save credentials to JSON for downstream automation (append to list)
    creds_path = "created_accounts.json"
    try:
        # Load existing accounts array
        accounts = []
        if os.path.exists(creds_path):
            try:
                with open(creds_path, "r", encoding="utf-8") as f:
                    accounts = json.load(f)
                if not isinstance(accounts, list):
                    accounts = [accounts]
            except (json.JSONDecodeError, IOError):
                accounts = []

        # Append new account entry
        accounts.append({
            "success": result["success"],
            "email": result["email"],
            "email_password": result["email_password"],
            "qwen_username": result["qwen_username"],
            "qwen_password": result["qwen_password"],
            "activation_link": result["activation_link"],
            "stages": result["stages"],
            "errors": result["errors"],
            "activation_status_code": (
                result["activation_status"].get("status_code")
                if result.get("activation_status") else None
            ),
            "cookies": result.get("cookies", {}),
        })

        # Write back the full array
        with open(creds_path, "w", encoding="utf-8") as f:
            json.dump(accounts, f, indent=2)
        logger.info("Credentials saved to %s (total accounts: %d)",
                    creds_path, len(accounts))
    except Exception as e:
        logger.error("Failed to save credentials: %s", e)

    return result


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
        datefmt="%H:%M:%S",
    )
    logger.removeHandler(logger.handlers[0])  # Remove NullHandler
    logger.addHandler(logging.StreamHandler())
    logger.propagate = False
    main()
