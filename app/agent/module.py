import json
import time
import subprocess
import os
import shutil
import shlex
import glob as glob_module
import re
import threading
import uuid
import sys
from html.parser import HTMLParser
from pathlib import Path
from typing import Generator, Dict, Any, Optional
import requests
from app.agent.configData import HEADERS, load_cookies, save_cookies
from app.agent.logger import Logger

# Global working directory that can be updated dynamically
CURRENT_PATH = os.getcwd()

if getattr(sys, 'frozen', False):
    _BASE = Path(sys.executable).parent
else:
    _BASE = Path(__file__).parent.parent.parent

# Background process tracking
BACKGROUND_PROCESSES = {}
PLAN_MODE_ENABLED = False

# Cached workspace path to avoid repeated os.path.abspath calls
_CACHED_WORKSPACE_PATH = None


class _DDGParser(HTMLParser):
    """Reusable DuckDuckGo HTML parser. Defined at module level to avoid
    redefining the class on every google_web_search call."""
    def __init__(self):
        super().__init__()
        self.results = []
        self.in_result = False
        self.current = {}

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if tag == 'a' and 'result__a' in attrs_dict.get('class', ''):
            self.in_result = True
            self.current = {'url': attrs_dict.get('href', ''), 'title': '', 'snippet': ''}

    def handle_data(self, data):
        if self.in_result and self.current:
            self.current['title'] += data.strip()

    def handle_endtag(self, tag):
        if tag == 'a' and self.in_result:
            self.in_result = False
            if self.current.get('url'):
                self.results.append(self.current)

def _get_workspace_path():
    """Get cached absolute workspace path. Recomputes only when CURRENT_PATH changes."""
    global _CACHED_WORKSPACE_PATH
    if _CACHED_WORKSPACE_PATH is None or _CACHED_WORKSPACE_PATH[0] != CURRENT_PATH:
        _CACHED_WORKSPACE_PATH = (CURRENT_PATH, os.path.abspath(CURRENT_PATH))
    return _CACHED_WORKSPACE_PATH[1]

# Pre-compiled regex for grep_search to avoid recompilation
_GREP_PATTERN_CACHE = {}
_MAX_GREP_CACHE_SIZE = 32

def _get_compiled_pattern(pattern_str):
    """Get a compiled regex pattern from cache, compiling if necessary."""
    if pattern_str in _GREP_PATTERN_CACHE:
        return _GREP_PATTERN_CACHE[pattern_str]
    compiled = re.compile(pattern_str)
    # Evict oldest entries if cache is full
    if len(_GREP_PATTERN_CACHE) >= _MAX_GREP_CACHE_SIZE:
        oldest_key = next(iter(_GREP_PATTERN_CACHE))
        del _GREP_PATTERN_CACHE[oldest_key]
    _GREP_PATTERN_CACHE[pattern_str] = compiled
    return compiled

# Cache for shutil.which results to avoid repeated filesystem lookups
_WHICH_CACHE = {}

def _which_cached(cmd):
    """Cached version of shutil.which to avoid repeated PATH lookups."""
    if cmd not in _WHICH_CACHE:
        _WHICH_CACHE[cmd] = shutil.which(cmd)
    return _WHICH_CACHE[cmd]

def set_working_directory(path):
    """Update the global working directory for tool operations."""
    global CURRENT_PATH, _CACHED_WORKSPACE_PATH
    abs_path = os.path.abspath(path)
    if os.path.isdir(abs_path):
        CURRENT_PATH = abs_path
        # Invalidate workspace path cache
        _CACHED_WORKSPACE_PATH = None
        return True
    return False

def get_working_directory():
    """Get the current working directory for tool operations."""
    return CURRENT_PATH

class QuenClient:
    """Client for interacting with the DeepSeek chat API."""
    
    # Headers as class constant
    HEADERS = HEADERS
    
    def __init__(self, model="qwen3.7-max", mode="normal"):
        self.session = requests.Session()
        
        # Configure SSL certificate verification using cert.pem
        # cert_path = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "cert.pem")
        # if os.path.exists(cert_path):
        #     self.session.verify = cert_path
        
        # Load cookies from JSON file
        self._cookies = load_cookies()
        self.session.cookies.update(self._cookies)
        self.session.headers.update(self.HEADERS)
        self.new_chat_url = "https://chat.qwen.ai/api/v2/chats/new"
        self.completion_url = "https://chat.qwen.ai/api/v2/chat/completions"
        
        self.Mode = mode  # Mode: "normal" or "thinking"
        self.model = model  # Configurable model name
        
        
    

    def _request(self, method, url, **kwargs):
        """Centralized request method with standard error handling."""
        try:
            response = self.session.request(method, url, **kwargs)
            response.raise_for_status()
            return response
        except requests.exceptions.RequestException as e:
            Logger.error(f"API request failed: {e}")
            raise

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

    def upload_chat(self, file_path: str) -> dict:
        """Upload a chat from a JSON file to the server."""
        Logger.info(f"Uploading chat from: {file_path}")
        file_name = os.path.basename(file_path)
        with open(file_path, 'rb') as f:
            files = {
                'file': (file_name, f, 'application/json')
            }
            # Set Content-Type to None to override the session-level default
            # and let requests auto-set the multipart/form-data boundary
            headers = {'Content-Type': None}
            response = self.session.post(
                'https://chat.qwen.ai/api/v2/chats/import',
                files=files,
                headers=headers,
            )
            response.raise_for_status()
        data = response.json()
        Logger.success(f"Chat uploaded: {data}")
        return data

    def upload_image(self, file_path: str) -> dict:
        """
        Upload an image to the external image hosting service and return a
        file object compatible with the `files` array in send_prompt messages.

        The returned dict follows the structure defined in file.json so it can
        be embedded directly into the message payload.

        Raises:
            FileNotFoundError: If the image file does not exist.
            requests.exceptions.RequestException: On network or HTTP errors.
        """
        from app.agent.image_upload import ImageUploader

        Logger.info(f"Uploading image for chat: {file_path}")
        uploader = ImageUploader()
        result = uploader.upload_image(file_path)

        # Extract fields from the upload service response
        url = result.get('url', '')
        filename = result.get('fileName', os.path.basename(file_path))
        size = int(result.get('sizeBytes', 0))
        content_type = result.get('contentType', 'image/jpeg')

        # Generate unique IDs for this upload
        file_id = str(uuid.uuid4())
        item_id = str(uuid.uuid4())
        upload_task_id = str(uuid.uuid4())[:16]
        now_ms = int(time.time() * 1000)

        file_obj = {
            "type": "image",
            "file": {
                "created_at": now_ms,
                "data": {},
                "filename": os.path.basename(file_path),
                "hash": None,
                "id": file_id.replace("-", ""),
                "user_id": "",
                "meta": {
                    "name": filename,
                    "size": size,
                    "content_type": content_type,
                },
                "update_at": now_ms,
                "lastModified": now_ms,
                "name": filename,
                "webkitRelativePath": "",
                "size": size,
                "type": content_type,
            },
            "id": file_id,
            "url": url,
            "name": filename,
            "collection_name": "",
            "progress": 0,
            "status": "uploaded",
            "greenNet": "success",
            "size": size,
            "error": "",
            "itemId": item_id,
            "file_type": content_type,
            "showType": "image",
            "file_class": "vision",
            "uploadTaskId": upload_task_id,
        }

        Logger.success(f"Image uploaded: {filename} -> {url}")
        return file_obj
    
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
                    'fid': 'b5c99c0c-5dd6-4650-b804-ac9b7dd14d92',
                    'parentId': parent_message_id,
                    'childrenIds': [
                        '1a9caddb-255c-4cf0-889b-a99e2c97cd1c',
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

        stream = self.session.post(
            'https://chat.qwen.ai/api/v2/chat/completions',
            params=params,
            json=json_data,
            stream=True,
        )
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
        


def replace_code(file_path, old_code, new_code):
    """Replace only the first occurrence of old_code with new_code in the file."""
    path = Path(file_path)

    text = path.read_text(encoding="utf-8")

    if old_code not in text:
        return False

    # Replace only the first occurrence to avoid unintended replacements
    text = text.replace(old_code, new_code, 1)

    path.write_text(text, encoding="utf-8")
    return True


def load_system_prompt(path: str = "system_quen.md") -> str:
    """Loads the system prompt from the specified file."""
    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def create_client(mode="normal", model="qwen3.7-max") -> QuenClient:
    """Creates and configures a QuenClient using cookies from JSON and constant headers."""
    return QuenClient(model=model, mode=mode)


EXPECTED_TOOLS=[
  {
    "tool": "current_path",
    "arguments": {}
  },
  {
    "tool": "list_directory",
    "arguments": {
      "path": "string"
    }
  },
  {
    "tool": "glob",
    "arguments": {
      "pattern": "string",
      "path": "string (optional)"
    }
  },
  {
    "tool": "grep_search",
    "arguments": {
      "pattern": "string",
      "path": "string (optional)",
      "include": "string (optional)"
    }
  },
  {
    "tool": "read_file",
    "arguments": {
      "path": "string"
    }
  },
  {
    "tool": "replace",
    "arguments": {
      "path": "string",
      "search": "string",
      "replace": "string"
    }
  },
  {
    "tool": "write_file",
    "arguments": {
      "path": "string",
      "content": "string"
    }
  },
  {
    "tool": "run_shell_command",
    "arguments": {
      "command": "string",
      "cwd": "string (optional)",
      "timeout": "integer (optional)"
    }
  },
  {
    "tool": "list_background_processes",
    "arguments": {}
  },
  {
    "tool": "read_background_output",
    "arguments": {
      "id": "string"
    }
  },
  {
    "tool": "enter_plan_mode",
    "arguments": {
      "plan": "boolean (true to enter plan mode, false to exit plan mode)"
    }
  },
  {
    "tool": "google_web_search",
    "arguments": {
      "query": "string"
    }
  },
  {
    "tool": "web_fetch",
    "arguments": {
      "url": "string"
    }
  },
  {
    "tool": "ask_user",
    "arguments": {
      "question": "string"
    }
  },
  {
    "tool": "user_response",
    "arguments": {
      "description": "string"
    }
  }
]


def parse_json_block(s: str) -> str:
    """Extract content between ```json and ```, removing markers and surrounding chars."""
    start = s.find('```json')
    if start == -1:
        return s
    content_start = start + 7
    end = s.rfind('```', content_start)
    if end == -1:
        return s[content_start:].strip()
    return s[content_start:end].strip()

def parse_stream(response) -> Generator[dict, None, None]:
    response_id_sent = False
    last_summary_title = None
    
    response_id=None
    errorScanned=False

    
    reasoningFound=False
    chat_id=None
    keep_alive_count=0

    for line in response.iter_lines(decode_unicode=True):
        if not line:
            continue

        if response_id and chat_id:
            LOG_FILE = _BASE / "logs" / f"logs/{chat_id}/stream_log_{response_id}.log"
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LOG_FILE.open('a',encoding="utf-8") as file:
                file.write(str(line)+"\n")

        if errorScanned==False:
            try:
                errorObj = json.loads(line)
                if errorObj!=None and errorObj.get("success") == False:
                    data=errorObj.get("data")
                    if data.get("code")=="RateLimited":
                        template=str(data.get("template"))
                        num=str(data.get("num"))

                        value=template.replace('''{{num}}''',num)

                        yield {
                            "type":"error",
                            "code":data.get("code"),
                            "value":value
                        }

                    yield {
                        "type":"error",
                        "code":data.get("code"),
                        "value":data.get("details")
                    }
                    
                    break

                
                
            except json.JSONDecodeError:
                errorScanned=True

        if not line.startswith("data: "):
            continue

        payload = line[6:].strip()

        if payload == "[DONE]":
            break

        try:
            event = json.loads(payload)
        except json.JSONDecodeError:
            continue

        if event.get("error"):
            data=event.get("error")
            yield {
                "type":"error",
                "code":data.get("code"),
                "value":data.get("details")
            }
            break

        # Check for keep_alive response.info events and track count
        resp_info = event.get("response.info")
        if resp_info and isinstance(resp_info, dict) and resp_info.get("action") == "keep_alive":

            yield {
                "type": "warnning",
                "code": "Timeout",
                "value": f"Stream timeout: received {keep_alive_count+1} keep_alive signals without progress"
            }

            keep_alive_count += 1
            if keep_alive_count >= 5:
                yield {
                    "type": "error",
                    "code": "Timeout",
                    "value": f"Stream timeout: received {keep_alive_count} keep_alive signals without progress"
                }
                break
            continue

        if not response_id_sent:
            response_id = event.get("response.created").get("response_id")
            chat_id=event.get('response.created').get("chat_id")
            if response_id and chat_id:
                response_id_sent = True
                LOG_FILE = _BASE / "logs" / f"logs/{chat_id}/stream_log_{response_id}.log"
                LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
                with LOG_FILE.open('a',encoding="utf-8") as file:
                    file.write(str(line)+"\n")
                yield {
                    "type": "response_id",
                    "value": response_id,
                }
                
        if response_id!=event.get('response_id'):
            continue

        usage=event.get('usage')

        if usage!=None:
            if usage.get("total_tokens")!=None:
                yield{
                    'type':'tokens',
                    'value':int(usage.get("total_tokens"))
                }

        cos=event.get("choices", [])

        if reasoningFound==False and len(cos)>0:
            choc=cos[0]
            cont=choc['delta']['content']

            if 'reason' in cont:
                reasoningFound=True
                yield {
                    "type": "reasoning",
                    "value": None,
                }
        
        fExit=False
        for choice in event.get("choices", []):
            delta = choice.get("delta", {})
            phase = delta.get("phase")

            status=delta.get("status")
            role=delta.get('role')

            if phase=="answer" and status=="finished" and role=="assistant":
                yield {
                    "type": "finished",
                    
                }
                fExit=True
                break

            if delta.get('role')=='function':
                yield {
                    "type": "function",
                    "name": delta.get("name"),
                }
                fExit=True
                break
                

            if phase == "thinking_summary":
                titles = (
                    delta.get("extra", {})
                    .get("summary_title", {})
                    .get("content", [])
                )

                if titles:
                    title = titles[-1]

                    if title != last_summary_title:
                        last_summary_title = title
                        yield {
                            "type": "summary_title",
                            "value": title,
                        }

            elif phase == "answer":

                if delta.get("role") == "function":
                    yield {
                        "type": "function",
                        "name": delta.get("name", ""),
                    }
                    fExit=True
                    break
                    

                yield {
                    "type": "answer_chunk",
                    "value": delta.get("content", ""),
                }
        if fExit:
            break
    response.close()
    yield {
        "type":"closed",
        
    }


def parse_answer(events):
    """
    Convert streamed answer chunks into structured events.
    
    Yields events incrementally:
    - status: as soon as the status string value is fully received.
    - action: as soon as EACH individual action object is fully received.
    - final: when the entire outer JSON object is complete.
    """

    collecting = False
    outer_brace_depth = 0
    in_string = False
    escape = False

    json_buffer = ""

    # State machine for tracking keys and arrays
    current_string = ""
    last_string = None
    current_key = None
    in_actions_array = False

    # State machine for tracking individual action objects
    in_action_object = False
    action_brace_depth = 0
    action_buffer = ""

    status_sent = False
    reasoning_sent=False
    actions_sent = set()

    for event in events:
        # Pass through function calls immediately
        if event["type"] == "function" or event['type']=="error" or event['type']=="closed":
            yield event
            return


        # Pass through everything except answer chunks
        if event["type"] != "answer_chunk":
            yield event
            continue

        chunk = event["value"]

        for ch in chunk:
            # 1. Ignore everything until the first JSON object starts
            if not collecting:
                if ch == "{":
                    collecting = True
                    outer_brace_depth = 1
                    json_buffer = "{"
                continue

            # Add to the main buffer (for the final fallback parse)
            json_buffer += ch

            # Add to the action buffer if we are inside an action object
            if in_action_object:
                action_buffer += ch

            # 2. Handle escaping inside strings
            if escape:
                escape = False
                continue

            if ch == "\\":
                escape = True
                continue

            # 3. Handle string state
            if ch == '"':
                if in_string:
                    in_string = False
                    last_string = current_string
                    current_string = ""

                    # Yield status immediately when its string value is complete
                    if current_key == "status" and not status_sent:
                        status_sent = True
                        yield {
                            "type": "status",
                            "value": last_string,
                        }
                        current_key = None

                    elif current_key == "reasoning" and not reasoning_sent:
                        reasoning_sent = True
                        yield {
                            "type": "reasoning",
                            "value": last_string,
                        }
                        current_key = None

                else:
                    in_string = True
                    current_string = ""
                continue

            if in_string:
                current_string += ch
                continue

            # 4. Outside string logic: track keys and arrays
            if ch == ':':
                current_key = last_string
                last_string = None
            elif ch in ',}]':
                last_string = None

            if ch == '[':
                if current_key == "actions":
                    in_actions_array = True
                    current_key = None
            elif ch == ']':
                if in_actions_array:
                    in_actions_array = False

            # 5. Track braces for outer JSON and inner action objects
            if ch == '{':
                if in_actions_array and not in_action_object:
                    # Starting a new action object
                    in_action_object = True
                    action_brace_depth = 1
                    action_buffer = "{"  # <--- FIX: Initialize buffer with the opening brace
                else:
                    # Nested brace
                    if in_action_object:
                        action_brace_depth += 1
                    else:
                        outer_brace_depth += 1

            elif ch == '}':
                if in_action_object:
                    action_brace_depth -= 1

                    # Action object is fully complete!
                    if action_brace_depth == 0:
                        try:
                            obj = json.loads(action_buffer)
                            action_id = obj.get("id")

                            # Yield the action individually right now
                            if action_id and action_id not in actions_sent:
                                actions_sent.add(action_id)
                                yield {
                                    "type": "action",
                                    "value": obj,
                                }
                        except json.JSONDecodeError as e:
                            # Fallback warning if parsing fails
                            print(f"[!] Failed to parse action JSON: {e}")

                        # Reset action state for the next action in the array
                        in_action_object = False
                        action_buffer = ""
                else:
                    outer_brace_depth -= 1

            # 6. Entire outer JSON object received
            if collecting and outer_brace_depth == 0 and not in_action_object:
                try:
                    obj = json.loads(json_buffer)
                except json.JSONDecodeError as e:
                    print(f"[!] Failed to parse final JSON: {e}")
                    collecting = False
                    json_buffer = ""
                    continue

                # Fallback for status if it wasn't caught as a string
                if not status_sent and "status" in obj:
                    status_sent = True
                    yield {
                        "type": "status",
                        "value": obj["status"],
                    }

                if not reasoning_sent and "reasoning" in obj:
                    reasoning_sent = True
                    yield {
                        "type": "reasoning",
                        "value": obj["reasoning"],
                    }

                # Fallback for any actions that might have been missed
                for action in obj.get("actions", []):
                    action_id = action.get("id")
                    if action_id and action_id not in actions_sent:
                        actions_sent.add(action_id)
                        yield {
                            "type": "action",
                            "value": action,
                        }

                # Yield the final complete object
                yield {
                    "type": "final",
                    "value": obj,
                }

                # Reset ALL state for potential subsequent JSON objects in the stream
                collecting = False
                json_buffer = ""
                outer_brace_depth = 0
                in_string = False
                escape = False
                current_string = ""
                last_string = None
                current_key = None
                in_actions_array = False
                in_action_object = False
                action_brace_depth = 0
                action_buffer = ""
                status_sent = False
                reasoning_sent = False
                actions_sent = set()

def stream_events(response):
    """
    High-level generator used by the application.
    """
    yield from parse_answer(parse_stream(response))

# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------

def execute_tool(name: str, arguments: dict):
    """Executes a tool by name with the provided arguments."""
    # Security: Validate file paths to prevent path traversal
    if name in ('read_file', 'write_file', 'replace', 'list_directory', 'run_shell_command'):
        if 'path' in arguments or 'cwd' in arguments:
            # Use cached workspace path to avoid repeated os.path.abspath
            workspace_path = _get_workspace_path()
            
            # Determine the target path to validate
            if name == 'run_shell_command':
                target_cwd = arguments.get('cwd', '.')
                target_path = os.path.abspath(os.path.join(CURRENT_PATH, target_cwd))
            else:
                target_path = os.path.abspath(os.path.join(CURRENT_PATH, arguments['path']))
            
            # Fast prefix check before expensive commonpath call
            # Normalize both paths with trailing separator for accurate prefix matching
            norm_target = target_path.rstrip(os.sep) + os.sep
            norm_workspace = workspace_path.rstrip(os.sep) + os.sep
            
            if not norm_target.startswith(norm_workspace) and target_path != workspace_path:
                # Double-check with commonpath for edge cases (symlinks, case sensitivity)
                try:
                    common = os.path.commonpath([target_path, workspace_path])
                    if common != workspace_path:
                        error_msg = "Path traversal detected: path must be within workspace directory"
                        Logger.error(f"Tool '{name}' blocked: {error_msg} (path={arguments.get('path', arguments.get('cwd', ''))})")
                        return {
                            "status": "error",
                            "tool": name,
                            "result": {
                                "path": arguments.get('path', arguments.get('cwd', '')),
                                "error_msg": error_msg
                            }
                        }
                except ValueError:
                    error_msg = "Path traversal detected: path must be within workspace directory"
                    Logger.error(f"Tool '{name}' blocked: {error_msg} (path={arguments.get('path', arguments.get('cwd', ''))})")
                    return {
                        "status": "error",
                        "tool": name,
                        "result": {
                            "path": arguments.get('path', arguments.get('cwd', '')),
                            "error_msg": error_msg
                        }
                    }
    
    try:
        if name == "run_shell_command":
            
            try:
                command=arguments['command']
                if 'timeout' in arguments:
                    timeout=int(arguments['timeout'])
                else:
                    timeout=None
                
                if 'cwd' in arguments:
                    cwd=arguments['cwd']

                else:
                    cwd="."
                
                # Check if this should be a background process BEFORE executing
                is_background = arguments.get('background', False)
                if is_background:
                    proc_id = str(uuid.uuid4())[:8]
                    BACKGROUND_PROCESSES[proc_id] = {
                        "command": command,
                        "status": "running",
                        "output": "",
                        "thread": None
                    }
                    def run_bg(pid, cmd, work_dir, tout):
                        try:
                            parsed = shlex.split(cmd, posix=True)
                            first_cmd = parsed[0]
                            if _which_cached(first_cmd):
                                bg_result = subprocess.run(
                                    parsed,
                                    capture_output=True, text=True, timeout=tout,
                                    cwd=work_dir
                                )
                            else:
                                bg_result = subprocess.run(
                                    ["powershell", "-Command", cmd],
                                    capture_output=True, text=True, timeout=tout,
                                    cwd=work_dir
                                )
                            BACKGROUND_PROCESSES[pid]["output"] = bg_result.stdout + bg_result.stderr
                            BACKGROUND_PROCESSES[pid]["status"] = "completed"
                        except subprocess.TimeoutExpired:
                            BACKGROUND_PROCESSES[pid]["output"] = f"Process timed out after {tout}s"
                            BACKGROUND_PROCESSES[pid]["status"] = "timeout"
                        except Exception as ex:
                            BACKGROUND_PROCESSES[pid]["output"] = str(ex)
                            BACKGROUND_PROCESSES[pid]["status"] = "failed"
                    t = threading.Thread(target=run_bg, args=(proc_id, command, os.path.join(CURRENT_PATH, cwd), timeout), daemon=True)
                    BACKGROUND_PROCESSES[proc_id]["thread"] = t
                    t.start()
                    Logger.info(f"Background process started: id={proc_id}, command={command}")
                    return {
                        "status": "success",
                        "tool": "run_shell_command",
                        "command": command,
                        "result": {
                            "background_id": proc_id,
                            "message": f"Process started in background with id {proc_id}"
                        }
                    }
                
                # Parse command once and cache the which() lookup
                parsed_cmd = shlex.split(command, posix=True)
                first = parsed_cmd[0]
                resolved_cwd = os.path.join(CURRENT_PATH, cwd)

                if _which_cached(first):
                    # External executable - reuse parsed command
                    result = subprocess.run(
                        parsed_cmd,
                        capture_output=True,
                        text=True,
                        timeout=timeout,
                        cwd=resolved_cwd
                    )
                else:
                    # Otherwise, execute through PowerShell
                    result = subprocess.run(
                        ["powershell", "-Command", command],
                        capture_output=True,
                        text=True,
                        timeout=timeout,
                        cwd=resolved_cwd
                    )

                return {
                    "status": "success",
                    "tool": "run_shell_command",
                    "command":arguments['command'],
                    "result":{
                        "stdout": result.stdout,
                        "stderr": result.stderr,
                        "returncode": result.returncode,
                    }
                }
            

            except subprocess.TimeoutExpired as e:
                Logger.warn(f"Tool 'run_shell_command' timed out after {timeout}s: command={arguments['command']}")
                return {
                    "status": "success",
                    "tool": "run_shell_command",
                    "result": {
                        "stdout": e.stdout,
                        "stderr": e.stderr
                    },
                }
            
        elif name=="current_path":
            return {
                    "status": "success",
                    "tool": "current_path",
                    "result": {
                        "path": CURRENT_PATH
                    },
                }

        elif name == "list_directory":
            try:
                target_path = os.path.join(CURRENT_PATH, arguments['path'])
                entries = os.listdir(target_path)
                return {
                    "status": "success",
                    "tool": "list_directory",
                    "path": arguments['path'],
                    "result": {
                        "entries": entries
                    }
                }
            except PermissionError as e:
                Logger.error(f"Tool 'list_directory' failed: Permission denied for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "list_directory",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"Permission denied: {e}"
                    }
                }
            except FileNotFoundError as e:
                Logger.error(f"Tool 'list_directory' failed: Directory not found path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "list_directory",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"Directory not found: {e}"
                    }
                }
        
        elif name=="search_file" or name=="glob":
            try:
                matches = []
                search_path = os.path.join(CURRENT_PATH, arguments.get('path', '.'))
                pattern = arguments['pattern']
                full_pattern = os.path.join(search_path, pattern)
                for match in glob_module.glob(full_pattern, recursive=True):
                    matches.append(os.path.relpath(match, CURRENT_PATH))
                return {
                    "status": "success",
                    "tool": name,
                    "path": arguments.get('path', '.'),
                    "result": {
                        "pattern": pattern,
                        "matches": matches
                    }
                }
            except PermissionError as e:
                Logger.error(f"Tool '{name}' failed: Permission denied for path={arguments.get('path', '.')} ({e})")
                return {
                    "status": "error",
                    "tool": name,
                    "result": {
                        "path": arguments.get('path', '.'),
                        "error_msg": f"Permission denied: {e}"
                    }
                }
            except FileNotFoundError as e:
                Logger.error(f"Tool '{name}' failed: Directory not found path={arguments.get('path', '.')} ({e})")
                return {
                    "status": "error",
                    "tool": name,
                    "result": {
                        "path": arguments.get('path', '.'),
                        "error_msg": f"Directory not found: {e}"
                    }
                }

        elif name=="grep_search":
            try:
                results = []
                search_path = os.path.join(CURRENT_PATH, arguments.get('path', '.'))
                # Use cached compiled pattern to avoid recompilation on repeated searches
                pattern = _get_compiled_pattern(arguments['pattern'])
                include = arguments.get('include', '*')
                full_pattern = os.path.join(search_path, '**', include)
                # Pre-compute relpath base to avoid repeated string operations
                current_path_norm = CURRENT_PATH
                max_results = 500  # Cap results to prevent memory issues on large codebases
                for filepath in glob_module.glob(full_pattern, recursive=True):
                    if os.path.isfile(filepath):
                        try:
                            with open(filepath, 'r', encoding='utf-8', errors='ignore') as f:
                                rel_file = os.path.relpath(filepath, current_path_norm)
                                for line_num, line in enumerate(f, 1):
                                    if pattern.search(line):
                                        results.append({
                                            "file": rel_file,
                                            "line": line_num,
                                            "content": line.rstrip()
                                        })
                                        if len(results) >= max_results:
                                            break
                        except (PermissionError, UnicodeDecodeError):
                            continue
                    if len(results) >= max_results:
                        break
                return {
                    "status": "success",
                    "tool": "grep_search",
                    "result": {
                        "results": results
                    }
                }
            except Exception as e:
                Logger.error(f"Tool 'grep_search' failed: {e}")
                return {
                    "status": "error",
                    "tool": "grep_search",
                    "result": {
                        "error_msg": str(e)
                    }
                }

        elif name=="list_background_processes":
            # Also query actual OS processes to supplement tracked background tasks
            processes = []
            
            # 1. Include tracked background processes from this session
            for proc_id, proc_info in BACKGROUND_PROCESSES.items():
                thread = proc_info.get("thread")
                actual_status = proc_info["status"]
                if thread is not None and thread.is_alive():
                    actual_status = "running"
                elif thread is not None and not thread.is_alive() and actual_status == "running":
                    actual_status = "completed"
                processes.append({
                    "id": proc_id,
                    "command": proc_info["command"],
                    "status": actual_status,
                    "source": "tracked"
                })
            
            # 2. Query actual running system processes via PowerShell
            try:
                ps_result = subprocess.run(
                    ["powershell", "-Command",
                     "Get-Process | Where-Object {$_.MainWindowTitle -ne '' -or $_.ProcessName -match 'python|node|java|dotnet|code'} | Select-Object Id, ProcessName, CPU, WorkingSet64 | ConvertTo-Json -Compress"],
                    capture_output=True, text=True, timeout=10,
                    cwd=CURRENT_PATH
                )
                if ps_result.returncode == 0 and ps_result.stdout.strip():
                    import json as _json
                    try:
                        os_procs = _json.loads(ps_result.stdout)
                        if isinstance(os_procs, dict):
                            os_procs = [os_procs]
                        for p in os_procs[:50]:  # Limit to 50 entries
                            processes.append({
                                "pid": p.get("Id"),
                                "name": p.get("ProcessName", "unknown"),
                                "cpu": p.get("CPU"),
                                "memory_mb": round(p.get("WorkingSet64", 0) / (1024 * 1024), 1) if p.get("WorkingSet64") else None,
                                "source": "system"
                            })
                    except (_json.JSONDecodeError, TypeError):
                        pass
            except Exception as e:
                Logger.warn(f"Failed to query system processes: {e}")
            
            Logger.info(f"list_background_processes called: {len(processes)} total ({len(BACKGROUND_PROCESSES)} tracked)")
            return {
                "status": "success",
                "tool": "list_background_processes",
                "result": {
                    "processes": processes,
                    "tracked_count": len(BACKGROUND_PROCESSES),
                    "total_count": len(processes)
                }
            }

        elif name=="read_background_output":
            proc_id = arguments.get('id')
            if proc_id not in BACKGROUND_PROCESSES:
                return {
                    "status": "error",
                    "tool": "read_background_output",
                    "result": {
                        "error_msg": f"Process {proc_id} not found"
                    }
                }
            proc_info = BACKGROUND_PROCESSES[proc_id]
            return {
                "status": "success",
                "tool": "read_background_output",
                "result": {
                    "output": proc_info["output"],
                    "status": proc_info["status"]
                }
            }

        elif name=="enter_plan_mode":
            global PLAN_MODE_ENABLED
            plan_value = arguments.get('plan', True)
            # Accept both bool and string representations
            if isinstance(plan_value, str):
                plan_value = plan_value.lower() in ('true', '1', 'yes')
            PLAN_MODE_ENABLED = bool(plan_value)
            return {
                "status": "success",
                "tool": "enter_plan_mode",
                "result": {
                    "mode": "plan" if PLAN_MODE_ENABLED else "normal",
                    "plan_enabled": PLAN_MODE_ENABLED
                }
            }

        elif name=="google_web_search":
            try:
                query = arguments['query']
                # Use DuckDuckGo HTML search as fallback (no API key needed)
                search_url = f"https://html.duckduckgo.com/html/?q={requests.utils.quote(query)}"
                resp = requests.get(search_url, timeout=30, headers={'User-Agent': 'Mozilla/5.0'})
                results = []
                # Simple parsing of DDG HTML results - parser class defined at module level for reuse
                parser = _DDGParser()
                parser.feed(resp.text)
                results = [{'title': r['title'], 'url': r['url'], 'snippet': ''} for r in parser.results[:10]]
                return {
                    "status": "success",
                    "tool": "google_web_search",
                    "result": {
                        "results": results
                    }
                }
            except Exception as e:
                Logger.error(f"Tool 'google_web_search' failed: {e}")
                return {
                    "status": "error",
                    "tool": "google_web_search",
                    "result": {
                        "error_msg": str(e)
                    }
                }

        elif name=="web_fetch":
            try:
                resp = requests.get(arguments['url'], timeout=30)
                return {
                    "status": "success",
                    "tool": "web_fetch",
                    "result": {
                        "content": resp.text[:10000],  # Limit content size
                        "status_code": resp.status_code
                    }
                }
            except Exception as e:
                Logger.error(f"Tool 'web_fetch' failed: {e}")
                return {
                    "status": "error",
                    "tool": "web_fetch",
                    "result": {
                        "error_msg": str(e)
                    }
                }

        elif name == "write_file":
            try:
                file_path = Path(os.path.join(CURRENT_PATH, arguments['path']))
                file_path.parent.mkdir(parents=True, exist_ok=True)

                with open(file_path, "w", encoding="utf-8") as f:
                    f.write(arguments["content"])

                return {
                    "status": "success",
                    "tool": "write_file",
                    "result": {
                        "path": arguments['path']
                    }
                }
            except PermissionError as e:
                Logger.error(f"Tool 'write_file' failed: Permission denied for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "write_file",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"Permission denied: {e}"
                    }
                }
            except OSError as e:
                Logger.error(f"Tool 'write_file' failed: OS error for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "write_file",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"OS error writing file: {e}"
                    }
                }

        elif name == "read_file":
            try:
                file_path = os.path.join(CURRENT_PATH, arguments['path'])
                with open(file_path, encoding="utf-8") as f:
                    content = f.read()
                return {
                    "status": "success",
                    "tool": "read_file",
                    "path":arguments['path'],
                    "result": {
                        "content": content
                    }
                }
            except FileNotFoundError as e:
                Logger.error(f"Tool 'read_file' failed: File not found path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "read_file",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"File not found: {e}"
                    }
                }
            except PermissionError as e:
                Logger.error(f"Tool 'read_file' failed: Permission denied for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "read_file",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"Permission denied: {e}"
                    }
                }
            except UnicodeDecodeError as e:
                Logger.error(f"Tool 'read_file' failed: Invalid UTF-8 for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "read_file",
                    "path": arguments['path'],
                    "result": {
                        "error_msg": f"File is not valid UTF-8: {e}"
                    }
                }
            
        
            
        elif name=="replace":
            
            if replace_code(
                os.path.join(CURRENT_PATH,arguments['path']),
                arguments['search'],
                arguments['replace']
            ):
                return {
                    "status": "success",
                    "tool": "replace",
                    "path": arguments['path'],
                    "result": {
                        "replacements_made": 1
                    }
                }
            else:
                Logger.error(f"Tool 'replace' failed: Target code not found in path={arguments['path']}")
                return {
                    "status": "error",
                    "tool": "replace",
                    "path": arguments['path'],
                    "result": {
                        "error_msg":"Target code not found."
                    }
                }

        else:
            Logger.error(f"Tool execution failed: Unknown tool '{name}' with args={arguments}")
            return {
                    "status": "error",
                    "tool": "unknown tool",
                    "result":{
                        "tool":name,
                        "args":arguments
                    }
                    }

    except Exception as e:
        Logger.error(f"Tool '{name}' failed with unexpected exception: {e} (args={arguments})")
        return {
            "status": "error",
            "tool": name,
            "result": {
                "error_msg": str(e)
            }
        }
