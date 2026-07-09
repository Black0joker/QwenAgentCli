import json
import time
import subprocess
import os
import shutil
import shlex
from pathlib import Path
from typing import Generator, Dict, Any, Optional
import requests

from app.agent.configData import cookies, headers
from app.agent.logger import Logger

# Global working directory that can be updated dynamically
CURRENT_PATH = os.getcwd()

def set_working_directory(path):
    """Update the global working directory for tool operations."""
    global CURRENT_PATH
    abs_path = os.path.abspath(path)
    if os.path.isdir(abs_path):
        CURRENT_PATH = abs_path
        return True
    return False

def get_working_directory():
    """Get the current working directory for tool operations."""
    return CURRENT_PATH

class QuenClient:
    """Client for interacting with the DeepSeek chat API."""
    def __init__(self, cookies, headers, model="qwen3.7-max"):
        self.session = requests.Session()

        self.session.cookies.update(cookies)
        self.session.headers.update(headers)
        self.new_chat_url = "https://chat.qwen.ai/api/v2/chats/new"
        self.completion_url = "https://chat.qwen.ai/api/v2/chat/completions"
        
        self.Mode="normal"  # Default mode is "normal"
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

        response = self._request("POST", self.new_chat_url, cookies=cookies, headers=headers, json=json_data)


        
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
            params=params,cookies=cookies, headers=headers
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
            cookies=cookies,
            headers=headers,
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
            cookies=cookies,
            headers=headers,
        )
        data = response.json()
        Logger.success(f"Fetched history for session: {chat_session_id}")
        return data
    def delete_chat(self, chat_session_id):
        """Deletes a chat session."""
        Logger.info(f"Deleting chat session: {chat_session_id}")
        response = self._request(
            "DELETE",
            f'https://chat.qwen.ai/api/v2/chats/{chat_session_id}',
            cookies=cookies,
            headers=headers,
        )
        data = response.json()
        Logger.success(f"Deleted chat session: {chat_session_id}")
        return data
    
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
            cookies=cookies,
            headers=headers,
            json=json_data)
        
        return response.json()['success']


    def send_prompt(self, prompt, chat_id, parent_message_id=None):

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
            'u_atoken': 'ef5ed7360072540cb85a115ad12bcbcc',
            'u_asig': '0a03e58a17832715177924924e4253',
            'u_aref': 'undefined',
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
                    'files': [],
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

        stream = requests.post(
            'https://chat.qwen.ai/api/v2/chat/completions',
            params=params,
            cookies=cookies,
            headers=headers,
            json=json_data,
            stream=True,
        )
        return stream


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


def create_client() -> QuenClient:
    """Creates and configures a DeepSeekClient using validated configuration."""
    return QuenClient(cookies=cookies, headers=headers)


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
    "tool": "search",
    "arguments": {
      "query": "string",
      "path": "string"
    }
  },
  {
    "tool": "read_file",
    "arguments": {
      "path": "string"
    }
  },
  {
    "tool": "edit_file",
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
    "tool": "run_command",
    "arguments": {
      "command": "string",
      "cwd": "string (optional)",
      "timeout": "integer (optional)"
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


def parse_stream(response) -> Generator[dict, None, None]:
    response_id_sent = False
    last_summary_title = None

    response_id=None
    errorScanned=False

    reasoningFound=False


    for line in response.iter_lines(decode_unicode=True):
        if not line:
            continue

        if response_id:
            LOG_FILE = Path(__file__).parent.parent.parent / "logs" / f"logs/stream_log_{response_id}.log"
            LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with LOG_FILE.open('a',encoding="utf-8") as file:
                file.write(str(line)+"\n")

        if errorScanned==False:
            try:
                errorObj = json.loads(line)
                if errorObj!=None and errorObj.get("success") == False:
                    data=errorObj.get("data")
                    
                    # if data.get("code")=="RateLimited":
                    #     Logger.error(json.dumps({
                    #         "type":"error",
                    #         "value":data.get("details")
                    #     }))
                    #     yield {
                    #         "type":"error",
                    #         "value":data.get("details")
                    #     }
                        
                        
                    #     return
                    
                    # if data.get("code")=="Bad_Request":
                    Logger.error(json.dumps(errorObj))
                    yield {
                        "type":"error",
                        "code":data.get("code"),
                        "value":data.get("details")
                    }
                    
                    return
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

        if not response_id_sent:
            response_id = event.get("response_id")
            if response_id:
                response_id_sent = True
                yield {
                    "type": "response_id",
                    "value": response_id,
                }
                
        if response_id!=event.get('response_id'):
            continue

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
        

        for choice in event.get("choices", []):
            
            delta = choice.get("delta", {})
            phase = delta.get("phase")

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
                    return

                yield {
                    "type": "answer_chunk",
                    "value": delta.get("content", ""),
                }

                if delta.get("status") == "finished":
                    yield {
                        "type": "answer_finished",
                    }
                    return


import json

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
        if event["type"] == "function":
            yield event
            return
        
        if event['type']=="error":
            yield event
            return
        
        if event['type']=="reasoning":
            yield event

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
    if name in ['read_file', 'write_file', 'edit_file', 'list_directory', 'run_command']:
        if 'path' in arguments or 'cwd' in arguments:
            # Determine the target path to validate
            if name == 'run_command':
                target_cwd = arguments.get('cwd', '.')
                target_path = os.path.abspath(os.path.join(CURRENT_PATH, target_cwd))
            else:
                target_path = os.path.abspath(os.path.join(CURRENT_PATH, arguments['path']))
            
            workspace_path = os.path.abspath(CURRENT_PATH)
            
            # Check if path is within workspace using commonpath for security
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
                # commonpath raises ValueError if paths are on different drives (Windows)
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
        if name == "run_command" or name=="code_interpreter":
            if name=="code_interpreter":
                arguments['command']=f"python -c {arguments['code']}"
            try:
                command=arguments['command']
                if 'timeout' in arguments:
                    timeout=int(arguments['timeout'])
                else:
                    timeout=10
                
                if 'cwd' in arguments:
                    cwd=arguments['cwd']

                else:
                    cwd="."
                
                first = shlex.split(command, posix=False)[0]

                if shutil.which(first):
                    # External executable
                    result= subprocess.run(
                        shlex.split(command, posix=False),
                        capture_output=True,
                        text=True,
                        timeout=timeout,cwd=os.path.join(CURRENT_PATH,cwd)
                    )

                else:
                    # Otherwise, execute through cmd.exe
                    result= subprocess.run(
                        ["powershell", "-Command", command],
                        capture_output=True,
                        text=True,
                        timeout=timeout,cwd=os.path.join(CURRENT_PATH,cwd)
                    )

                return {
                    "status": "success",
                    "tool": "run_command",
                    "command":arguments['command'],
                    "result":{
                        "stdout": result.stdout,
                        "stderr": result.stderr,
                        "returncode": result.returncode,
                    }
                }
            

            except subprocess.TimeoutExpired as e:
                Logger.warn(f"Tool 'run_command' timed out after {timeout}s: command={arguments['command']}")
                return {
                    "status": "success",
                    "tool": "run_command",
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
        
        elif name=="search_file":
            try:
                matches = []
                search_path = os.path.join(CURRENT_PATH, arguments['path'])
                for root, dirs, files in os.walk(search_path):
                    for file in files:
                        if arguments['pattern'] in file:
                            matches.append(os.path.relpath(os.path.join(root, file), CURRENT_PATH))
                return {
                    "status": "success",
                    "tool": "search_file",
                    "path": arguments['path'],
                    "result": {
                        "pattern": arguments['pattern'],
                        "matches": matches
                    }
                }
            except PermissionError as e:
                Logger.error(f"Tool 'search_file' failed: Permission denied for path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "search_file",
                    "result": {
                        "path": arguments['path'],
                        "error_msg": f"Permission denied: {e}"
                    }
                }
            except FileNotFoundError as e:
                Logger.error(f"Tool 'search_file' failed: Directory not found path={arguments['path']} ({e})")
                return {
                    "status": "error",
                    "tool": "search_file",
                    "result": {
                        "path": arguments['path'],
                        "error_msg": f"Directory not found: {e}"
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
            
        
            
        elif name=="edit_file":
            
            if replace_code(
                os.path.join(CURRENT_PATH,arguments['path']),
                arguments['search'],
                arguments['replace']
            ):
                return {
                    "status": "success",
                    "tool": "edit_file",
                    "path": arguments['path'],
                    "result": {
                        "replacements_made": 1
                    }
                }
            else:
                Logger.error(f"Tool 'edit_file' failed: Target code not found in path={arguments['path']}")
                return {
                    "status": "error",
                    "tool": "edit_file",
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
