"""Qwen chat API client: auth, chats, completions and uploads."""
from __future__ import annotations

import json
import os
import time
import uuid
from typing import Optional

import requests

from app.agent._base import _CERT_PATH
from app.agent.configData import (
    X5SEC_DOMAIN,
    apply_qwen_cookies,
    build_cookies_with_active_token,
    build_headers,
    ensure_valid_access_token,
    get_active_refresh_token,
    get_active_token,
    get_token_count,
    get_x5sec,
    refresh_access_token,
    remove_first_token,
)
from app.agent.logger import Logger
from app.agent.tool_catalog import IMAGE_CONTENT_TYPES
from app.agent.tools.upload import _get_sts_token, _upload_to_oss

# Logical auth failures that Qwen sometimes reports inside an HTTP 200 body
# instead of using 401. Example:
#   {"success": false, "data": {"code": "unauthorized",
#    "details": "Token has expired, please log in again."}}
_UNAUTHORIZED_CODES = frozenset(
    {"unauthorized", "token_expired", "tokenexpired", "invalid_token"}
)


def _is_unauthorized_payload(payload) -> bool:
    """True when an API JSON body represents an expired/invalid token.

    Qwen returns these as HTTP 200 with ``success: false``, so status-code
    checks alone miss them. Detection is intentionally narrow to avoid
    treating unrelated business errors as auth failures.
    """
    if not isinstance(payload, dict):
        return False
    if payload.get("success") is True:
        return False
    data = payload.get("data")
    if not isinstance(data, dict):
        data = {}
    code = str(data.get("code") or payload.get("code") or "").strip().lower()
    details = str(
        data.get("details") or payload.get("details") or ""
    ).strip().lower()
    return code in _UNAUTHORIZED_CODES or "token has expired" in details


def _response_is_unauthorized(response) -> bool:
    """Best-effort check for a logical auth failure in a response body."""
    try:
        payload = response.json()
    except (ValueError, TypeError):
        return False
    return _is_unauthorized_payload(payload)


class QwenClient:
    """Client for interacting with the Qwen chat API."""
    def __init__(self, model="qwen3.8-max", mode="normal"):
        self.session = requests.Session()

        # Configure SSL certificate verification using cert.pem for request interception

        self.session.verify = _CERT_PATH

        # Load cookies from JSON file and build session cookies with the active (first) token.
        # The on-disk format uses a 'tokens' list (multi-token rotation); the session itself
        # uses a single 'token' field set to the active (first) token in the list.
        self._cookies = build_cookies_with_active_token()

        # Scope every credential (JWT, refresh token, x5sec) to *.qwen.ai so
        # none of them leak to third-party hosts. A persisted x5sec also means
        # a fresh process starts pre-verified instead of re-solving the slider.
        apply_qwen_cookies(self.session, self._cookies)
        if get_x5sec():
            Logger.info("Loaded stored x5sec cookie (captcha pre-solved)")
        # The JWT travels as `Authorization: Bearer <token>`. The legacy `token`
        # cookie is still accepted by some endpoints but rejected by
        # /api/v1/auths/ and /api/v2/chats/new, so Bearer is the primary auth.
        self._token = get_active_token()
        self.session.headers.update(build_headers(self._token))
        self.new_chat_url = "https://chat.qwen.ai/api/v2/chats/new"
        self.completion_url = "https://chat.qwen.ai/api/v2/chat/completions"
        
        self.Mode = mode  # Mode: "normal" or "thinking"
        self.model = model  # Configurable model name
        
        
    

    def _request(self, method, url, **kwargs):
        """Centralized request method with standard error handling.

        Refreshes X-Request-Id and Timezone headers on every request to
        avoid server-side request deduplication or stale timezone values.

        Also recovers from expired/invalid access tokens and retries once:
        first by exchanging the refresh token, then (when refresh fails) by
        discarding the active token so the next one in the list becomes
        active. Qwen reports some auth failures as HTTP 200 with
        ``{"success": false, "data": {"code": "unauthorized", ...}}``, so both
        the status code and the JSON body are checked.
        """
        self._ensure_token()
        self.session.headers.update(build_headers(self._token))
        renewed = False
        try:
            response = self.session.request(method, url, **kwargs)
            if response.status_code == 401 and self._renew_or_rotate_token():
                renewed = True
                response = self.session.request(method, url, **kwargs)
            response.raise_for_status()

            unauthorized = _response_is_unauthorized(response)
            if not renewed and unauthorized:
                if self._renew_or_rotate_token():
                    renewed = True
                    response = self.session.request(method, url, **kwargs)
                    response.raise_for_status()
                    unauthorized = _response_is_unauthorized(response)

            if unauthorized:
                raise requests.exceptions.HTTPError(
                    "Token expired and no usable token remains.",
                    response=response,
                )
            return response
        except requests.exceptions.RequestException as e:
            Logger.error(f"API request failed: {e}")
            raise

    def _renew_or_rotate_token(self) -> bool:
        """Recover from an expired/invalid access token.

        Tries the refresh token first (same account, new access token). If
        that fails, discards the active token and adopts the next one, but
        never removes the last remaining token. Returns True when a new token
        was applied and the caller may retry.
        """
        refreshed = refresh_access_token()
        if refreshed and refreshed.get('access_token'):
            Logger.warn(
                "Access token expired; refreshed token, retrying once."
            )
            self._apply_token(refreshed['access_token'])
            return True

        if get_token_count() > 1 and remove_first_token():
            token = get_active_token()
            if token:
                Logger.warn(
                    "Access token expired and refresh failed; rotated to the "
                    "next token, retrying once."
                )
                self._apply_token(token)
                return True
        return False

    def _set_session_cookie(self, name: str, value: str) -> None:
        """Set a session cookie, domain-scoped when the jar supports it.

        ``requests`` jars keep the domain so the credential is only sent to
        *.qwen.ai; plain-dict stand-ins used by tests fall back to item access.
        """
        jar = self.session.cookies
        setter = getattr(jar, 'set', None)
        if callable(setter):
            setter(name, value, domain=X5SEC_DOMAIN)
        else:
            jar[name] = value

    def _drop_session_cookie(self, name: str) -> None:
        """Remove a session cookie, tolerating both jar and dict stand-ins."""
        jar = self.session.cookies
        try:
            jar.clear(domain=X5SEC_DOMAIN, path="/", name=name)
        except (TypeError, KeyError, AttributeError):
            try:
                jar.pop(name, None)
            except (TypeError, AttributeError):
                pass

    def _apply_token(self, token: Optional[str]) -> None:
        """Adopt a (possibly refreshed) access token on the live session."""
        if not token:
            return
        self._token = token
        self.session.headers.update(build_headers(self._token))
        refresh = get_active_refresh_token()
        self._set_session_cookie('token', token)
        if refresh:
            self._set_session_cookie('refresh_token', refresh)
        else:
            # Drop a stale refresh cookie left over from a rotated token.
            self._drop_session_cookie('refresh_token')
        # Keep the snapshot used by the "no token loaded" guards accurate.
        if isinstance(self._cookies, dict):
            self._cookies['token'] = token
            if refresh:
                self._cookies['refresh_token'] = refresh
            else:
                self._cookies.pop('refresh_token', None)

    def _ensure_token(self) -> Optional[str]:
        """Refresh the access token if it is expired, and adopt it on the session.

        Cheap when the token is still valid (local JWT expiry check only).
        """
        token = ensure_valid_access_token()
        if token:
            self._apply_token(token)
        return self._token

    def create_chat(self):
        timestamp_ms = int(time.time() * 1000)

        json_data = {
            'title': 'New Chat',
            'models': [
                self.model,
            ],
            'chat_mode': 'normal',
            'chat_type': 't2t',
            'timestamp': timestamp_ms,
            'project_id': '',
        }

        response = self._request("POST", self.new_chat_url, json=json_data)
        
        chat_id = response.json()['data']['id']
        return chat_id

    def fetch_chats(self):
        """Fetches a list of chat sessions."""
        Logger.info("Fetching chat sessions...")
        params = {
            'page': '1',
            'exclude_project': 'true',
        }
        response = self._request(
            "GET",
            "https://chat.qwen.ai/api/v2/chats/",
            params=params
        )
        chats = response.json()["data"]
        Logger.success(f"Fetched {len(chats)} chat sessions.")
        return chats

    def fetch_all_chats(self):
        """Fetches all chat sessions with full history and messages in a single request.

        Calls the /api/v2/chats/all endpoint which returns every chat belonging to the
        authenticated user, including the complete message history (both user and assistant
        messages, content_list, feature_config, usage stats, etc.) embedded in each chat
        object.  Unlike `fetch_chats`, this endpoint is not paginated and returns the full
        dataset in one response.

        Returns:
            dict: The full JSON response payload from the server, containing:
                - success (bool): Whether the request succeeded
                - request_id (str): Server-side request identifier
                - data (list[dict]): List of chat objects, each containing:
                    - id (str): Chat UUID
                    - user_id (str): Owner UUID
                    - title (str): Chat title
                    - chat (dict): Full chat payload with 'history', 'models', 'messages'
                    - updated_at / created_at (int): Unix timestamps
                    - archived, pinned (bool)
                    - currentId, currentResponseIds, chat_type, etc.

        Raises:
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        Logger.info("Fetching all chats with full history...")
        response = self._request(
            "GET",
            "https://chat.qwen.ai/api/v2/chats/all",
        )
        data = response.json()
        if not data.get("success", False):
            Logger.error(f"fetch_all_chats returned unsuccessful response: {data}")
            raise RuntimeError(
                f"Server returned success=false for /api/v2/chats/all: {data}"
            )
        chats = data.get("data", [])
        Logger.success(
            f"Fetched {len(chats)} chat(s) with full history "
            f"(request_id={data.get('request_id', 'n/a')})."
        )
        return data

    def get_chat_parent_Id(self, chat_session_id):
        """Gets the history messages for a given chat session."""
        Logger.info(f"Fetching chat history for session: {chat_session_id}")
        response = self._request(
            "GET",
           f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
        )
        id= response.json()['data']['currentId']
        Logger.success(f"Fetched history for session: {chat_session_id}")
        return id

    def get_chat_history(self, chat_session_id):
        """Gets the full chat history for a given chat session."""
        Logger.info(f"Fetching chat history for session: {chat_session_id}")
        response = self._request(
            "GET",
            f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
            
        )
        data = response.json()
        Logger.success(f"Fetched history for session: {chat_session_id}")
        return data

    def get_chat_messages(self, chat_session_id):
            """Gets the full chat history for a given chat session."""
            Logger.info(f"Fetching chat history for session: {chat_session_id}")
            response = self._request(
                "GET",
                f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
                
            )
            data = dict(response.json())
            Logger.success(f"Fetched history for session: {chat_session_id}")

            messages=data.get("data")

            data['data']=[messages]

            return data

            
    def delete_chat(self, chat_session_id):
        """Deletes a chat session."""
        Logger.info(f"Deleting chat session: {chat_session_id}")
        response = self._request(
            "DELETE",
            f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
        )
        data = response.json()
        Logger.success(f"Deleted chat session: {chat_session_id}")
        return data

    def delete_all_chats(self) -> dict:
        """Delete all chats belonging to the authenticated user.

        Calls ``DELETE https://chat.qwen.ai/api/v2/chats/`` with no body.
        Expected success response::

            {
              "success": True,
              "request_id": "<uuid>",
              "data": {"status": True},
            }

        Returns:
            dict: The full JSON response payload from the server.

        Raises:
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        Logger.info("Deleting all chat sessions...")
        response = self._request(
            "DELETE",
            "https://chat.qwen.ai/api/v2/chats/",
        )
        data = response.json()
        Logger.success(f"Deleted all chat sessions: {data}")
        return data

    def upload_chat(self, file_or_data) -> dict:
        """Upload a chat to the server.

        Accepts either:
            - file_or_data (str): Path to a JSON file on disk (legacy behavior).
            - file_or_data (dict): In-memory JSON payload (e.g. the full response from
              fetch_all_chats).  The dict is serialized to bytes in memory and uploaded
              without touching the filesystem.

        Raises:
            FileNotFoundError: If a path is provided and the file does not exist.
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        import io

        if isinstance(file_or_data, dict):
            Logger.info("Uploading chat from in-memory JSON data...")
            json_bytes = json.dumps(file_or_data, ensure_ascii=False).encode('utf-8')
            file_obj = io.BytesIO(json_bytes)
            file_name = 'upload.json'
            files = {'file': (file_name, file_obj, 'application/json')}
            owns_file = True
        else:
            file_path = file_or_data
            Logger.info(f"Uploading chat from: {file_path}")
            file_name = os.path.basename(file_path)
            file_obj = open(file_path, 'rb')
            files = {'file': (file_name, file_obj, 'application/json')}
            owns_file = True

        try:
            # Refresh per-request headers (unique X-Request-Id, current Timezone)
            # and renew the access token first if it has expired.
            self._ensure_token()
            self.session.headers.update(build_headers(self._token))
            # Set Content-Type to None to override the session-level default
            # and let requests auto-set the multipart/form-data boundary
            headers = {'Content-Type': None}
            response = self.session.post(
                'https://chat.qwen.ai/api/v2/chats/import',
                files=files,
                headers=headers,
            )
            response.raise_for_status()
        finally:
            if owns_file:
                file_obj.close()

        data = response.json()
        Logger.success(f"Chat uploaded: {data}")
        return data

    def upload_image(self, file_path: str) -> dict:
        """
        Upload an image via the OSS file-upload pipeline (STS token) and
        return a file object compatible with the `files` array in
        send_prompt messages.  The image is uploaded with filetype='image'
        so the server treats it as a vision attachment.

        Raises:
            FileNotFoundError: If the image file does not exist.
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        if not os.path.isfile(file_path):
            raise FileNotFoundError(f"Image file not found: {file_path}")

        filename = os.path.basename(file_path)
        filesize = os.path.getsize(file_path)

        with open(file_path, 'rb') as f:
            file_data = f.read()

        # Determine MIME type from file extension
        ext = os.path.splitext(filename)[1].lower()
        content_type = IMAGE_CONTENT_TYPES.get(ext, 'image/jpeg')

        Logger.info(f"Uploading image for chat: {file_path} ({filesize} bytes, {content_type})")

        # Get STS token with filetype='image'
        sts_data = _get_sts_token(filename, filesize, filetype='image')

        # Upload binary data to OSS
        _upload_to_oss(sts_data, file_data, content_type=content_type)

        # Extract file_id from object_path: {user_id}/{file_id}_{filename}
        object_path = sts_data['file_path']
        path_filename = object_path.split('/')[-1]
        file_id = path_filename.replace(f"_{filename}", "")

        item_id = str(uuid.uuid4())
        upload_task_id = str(uuid.uuid4())[:16]
        now_ms = int(time.time() * 1000)
        url = sts_data.get('file_url', '')

        file_obj = {
            "type": "image",
            "file": {
                "created_at": now_ms,
                "data": {},
                "filename": filename,
                "hash": None,
                "id": file_id,
                "user_id": sts_data.get('user_id', ''),
                "meta": {
                    "name": filename,
                    "size": filesize,
                    "content_type": content_type,
                },
                "update_at": now_ms,
                "lastModified": now_ms,
                "name": filename,
                "webkitRelativePath": "",
                "size": filesize,
                "type": content_type,
            },
            "id": file_id,
            "url": url,
            "name": filename,
            "collection_name": "",
            "progress": 0,
            "status": "uploaded",
            "greenNet": "success",
            "size": filesize,
            "error": "",
            "itemId": item_id,
            "file_type": content_type,
            "showType": "image",
            "file_class": "vision",
            "uploadTaskId": upload_task_id,
        }

        Logger.success(f"Image uploaded: {filename} -> {url}")
        return file_obj
    
    def close(self):
        """Close the underlying HTTP session to release resources."""
        if self.session:
            self.session.close()

    def StopSendingPrompt(self,chat_id,parent_message_id):
        params = {
            'chat_id': chat_id,
        }

        json_data = {
            'chat_id': chat_id,
            'response_id': parent_message_id,
        }

        response = self._request("POST",'https://chat.qwen.ai/api/v2/chat/completions/stop',
            params=params,
            json=json_data)
        
        # Logger.error(json.dumps(response.json())+f"\n {chat_id} ; {parent_message_id}")
        
        # return response.json()['success']


    def send_prompt(self, prompt, chat_id, parent_message_id=None, files=None):
        if files:
            Logger.info(f"send_prompt: attaching {len(files)} file(s) to message payload")

        if self.Mode=="thinking":
            feature_config = {
                'thinking_enabled': True,
                'output_schema': 'phase',
                'research_mode': 'normal',
                'auto_thinking': True,
                'thinking_mode': 'Thinking',
                'thinking_format': 'summary',
                'auto_search': True,
            }
        else:
            feature_config = {
                "thinking_enabled": False,
                "output_schema": "phase",
                "research_mode": "normal",
                "auto_thinking": False,
                "thinking_mode": "Fast",
                "auto_search": True
            }

        params = {
            'chat_id': chat_id,
            
        }
        timestamp = int(time.time())



        json_data = {
            'stream': True,
            'version': '2.1',
            'incremental_output': True,
            'chat_id': chat_id,
            'chat_mode': 'normal',
            'model': self.model,
            'parent_id': parent_message_id,
            'messages': [
                {
                    'fid': str(uuid.uuid4()),
                    'parentId': parent_message_id,
                    'childrenIds': [
                        str(uuid.uuid4()),
                    ],
                    'role': 'user',
                    'content': prompt,
                    'user_action': 'chat',
                    'files': files if files else [],
                    'timestamp': timestamp,
                    'models': [
                        self.model,
                    ],
                    'chat_type': 't2t',
                    'feature_config': feature_config,
                    'extra': {
                        'meta': {
                            'subChatType': 't2t',
                        },
                    },
                    'sub_chat_type': 't2t',
                },
            ],
            'timestamp': timestamp+1,
        }

        def _post_stream():
            return self.session.post(
                'https://chat.qwen.ai/api/v2/chat/completions',
                params=params,
                json=json_data,
                stream=True,
            )

        self._ensure_token()
        self.session.headers.update(build_headers(self._token))
        stream = _post_stream()

        renewed = False
        if stream.status_code == 401 and self._renew_or_rotate_token():
            # Expired/invalid access token: renew once and resend the same payload.
            renewed = True
            stream = _post_stream()

        content_type = stream.headers.get("Content-Type", "")

        if "application/json" in content_type:
            data = stream.json()
            if _is_unauthorized_payload(data):
                # Qwen can report an expired token as HTTP 200 + success=false.
                if not renewed and self._renew_or_rotate_token():
                    renewed = True
                    stream = _post_stream()
                    content_type = stream.headers.get("Content-Type", "")
                    if "application/json" not in content_type:
                        return stream
                    data = stream.json()
                if _is_unauthorized_payload(data):
                    data_block = (
                        data.get("data") if isinstance(data.get("data"), dict) else {}
                    )
                    return {
                        "error": "unauthorized",
                        "code": data_block.get("code", "unauthorized"),
                        "details": data_block.get("details", ""),
                        "raw": data,
                    }
            Logger.error(f"send_prompt error: {json.dumps(data)}")
            if 'ret' in data:
                return {"error":"captcha","url":data.get("data").get("url")}
            # Any other JSON body is an error envelope, not a stream. Returning the
            # raw Response here made the caller parse an error payload as SSE and
            # silently finish with "0 answer char(s)".
            code = (data.get("data") or {}).get("code", "unknown_error")
            details = (data.get("data") or {}).get("details", "")
            return {"error": "api", "code": code, "details": details, "raw": data}
        return stream
    
    def Me(self):
        response = self._request("GET",'https://chat.qwen.ai/api/v1/auths/')

        jsonD=response.json()

        return jsonD

    def update_system_prompt(self, instruction: str) -> dict:
        """Update the user's system prompt / personalization instruction."""
        json_data = {
            'personalization': {
                'name': '',
                'description': '',
                'instruction': instruction,
            },
        }
        response = self._request(
            "POST",
            'https://chat.qwen.ai/api/v2/users/user/settings/update',
            json=json_data,
        )
        return response.json()

    def update_settings(self) -> dict:
            
        json_data = {
            'tools_enabled': {
                'web_extractor': False,
                'web_search_image': False,
                'web_search': False,
                'image_gen_tool': False,
                'code_interpreter': False,
                'history_retriever': False,
                'image_edit_tool': False,
                'bio': False,
                'image_zoom_in_tool': False,
            },
        }
        response = self._request(
            "POST",
            'https://chat.qwen.ai/api/v2/users/user/settings/update',
            json=json_data,
        )
        return response.json()
        


def create_client(mode="normal", model="qwen3.8-max") -> QwenClient:
    """Creates and configures a QwenClient using cookies from JSON and constant headers."""
    return QwenClient(model=model, mode=mode)
