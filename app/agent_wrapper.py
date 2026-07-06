import sys
import os
import json
import asyncio
import threading,requests
from pathlib import Path
from typing import Callable, Dict, Any, Optional

# Import agent modules
from app.agent.module import  execute_tool, create_client, load_system_prompt,stream_events,QuenClient
from app.agent.logger import Logger


class AgentWrapper:
    """
    Wraps the autonomous agent for integration with the Textual UI.
    
    The agent runs in a separate thread and communicates with the UI via callbacks.
    """
    
    def __init__(self, app, response_timeout=300):
        self.app = app
        self.client = None
        self.session_id = None
        self.parent_message_id = None
        self._lock = threading.Lock()
        self._running = False
        self.thread = None
        self.system_prompt = None
        self.callbacks = {}
        self.pending_response = None
        self.response_event = threading.Event()
        self.response_timeout = response_timeout
        # Tool permission tracking
        # Pre-allowed tools that don't require permission (read-only operations)
        self.allowed_tools_session = {'current_path', 'list_directory', 'read_file'}
        self._allowed_tools_lock = threading.Lock()  # Lock for thread-safe access to allowed_tools_session
        self.pending_tool_permission = None
        self.tool_permission_event = threading.Event()
        # Permission mode: "auto" (all tools allowed) or "read-only" (only read-only tools allowed, others ask permission)
        self.permission_mode = "auto"
        # Additional lock for pending data to ensure thread safety
        self._pending_lock = threading.Lock()
    
    def _get_allowed_tools(self):
        """Thread-safe getter for allowed_tools_session."""
        with self._allowed_tools_lock:
            return set(self.allowed_tools_session)
    
    def _add_allowed_tool(self, tool: str):
        """Thread-safe adder for allowed_tools_session."""
        with self._allowed_tools_lock:
            self.allowed_tools_session.add(tool)
    
    @property
    def running(self):
        with self._lock:
            return self._running
    
    @running.setter
    def running(self, value):
        with self._lock:
            self._running = value
        
    def initialize(self):
        """Initialize the agent client and session."""
        try:
            # Step 1: Create client
            Logger.info("Creating agent client...")
            self.client = create_client()
            
            # Step 2: Load system prompt
            # Logger.info("Loading system prompt...")
            # agent_dir = Path(__file__).parent / 'agent'
            # system_prompt_path = agent_dir / 'system_quen.md'
            
            # if not system_prompt_path.exists():
            #     Logger.error(f"System prompt not found at: {system_prompt_path}")
            #     return False
            
            # self.system_prompt = load_system_prompt(str(system_prompt_path))
            
            # Step 3: Create chat session
            Logger.info("Creating chat session...")
            self.session_id = self.client.create_chat()
            
            if not self.session_id:
                Logger.error("Failed to create chat session - no session ID returned")
                return False
            
            # Step 4: Send system prompt
            # Logger.info("Sending system prompt...")
            # response = self.client.send_prompt(self.system_prompt, self.session_id)
            
            # if not response:
            #     Logger.error("No response received from system prompt")
            #     return False
            
            # actions = stream_events(response)

            # for action in actions:
            #     if action['type'] == 'response_id':
            #         self.parent_message_id = action['value']
            #         break

            Logger.success(f"Agent initialized with session: {self.session_id}")
            return True
            
        except requests.exceptions.RequestException as e:
            Logger.error(f"Network error during initialization: {e}")
            return False
        except FileNotFoundError as e:
            Logger.error(f"File not found during initialization: {e}")
            return False
        except KeyError as e:
            Logger.error(f"Missing expected data in API response: {e}")
            return False
        except Exception as e:
            Logger.error(f"Unexpected error during initialization: {e}")
            import traceback
            Logger.error(traceback.format_exc())
            return False
    
    def register_callbacks(self, callbacks: Dict[str, Callable]):
        """
        Register callbacks for UI updates.
        
        Expected callbacks:
        - on_message: Called when agent sends a message
        - on_tool: Called when agent executes a tool
        - on_status: Called when agent status changes
        - on_question: Called when agent asks a question
        - on_finish: Called when agent finishes
        - on_error: Called on error
        - on_thinking_title: Called when thinking title is updated (in thinking mode)
        - on_tool_permission: Called when tool permission is needed
        """
        self.callbacks = callbacks
    
    def run(self, user_prompt: str):
        """Run the agent with the given prompt."""
        if self.running:
            Logger.warn("Agent is already running")
            return
        
        if not self.client:
            Logger.error("Agent not initialized")
            return
        
        self.running = True
        self.thread = threading.Thread(target=self._run_agent_thread, args=(user_prompt,), daemon=True)
        self.thread.start()
    
    def _run_agent_thread(self, user_prompt: str):
        """Run the agent in a separate thread."""
        try:
            # Update status
            
            
            # Run the agent loop
            self._run_agent_loop(user_prompt)
            
        except Exception as e:
            Logger.error(f"Agent thread error: {e}")
            self._call_callback('on_error', str(e))
        finally:
            self.running = False
            self._call_callback('on_status', 'finished')
    
    def _run_agent_loop(self, initial_prompt: str):
        """Main agent loop - uses iteration instead of recursion to avoid stack overflow."""
        prompt = initial_prompt
        
        while True:
            try:
                if prompt!=initial_prompt:
                    self._call_callback('on_status', 'Sending Results .....')
                else:
                    self._call_callback('on_status', 'running')
                # Send prompt to DeepSeek API
                response = self.client.send_prompt(
                    prompt,
                    self.session_id,
                    parent_message_id=self.parent_message_id,
                )
                self._call_callback('on_status', 'Sent ......')
            except Exception as e:
                self._call_callback('on_error', f"Failed to send prompt: {e}")
                return
            
            status = None
            actions = stream_events(response)
            results = []
            
            for action in actions:

                # with open("file.log",'a') as file:
                #     file.write(json.dumps(action))
                # self._call_callback('on_status', json.dumps(action))
                if action['type']=="error":
                    self._call_callback('on_error', f"{action['value']}")
                    return
                
                if action['type']=="reasoning":
                    self._call_callback('on_status', "Reasoning...")
                    continue

                if action['type'] == 'response_id':
                    self.parent_message_id = action['value']
                    continue
                
                elif action['type'] == 'status':
                    status = action['value']
                    self._call_callback('on_status', "Agent is Responding ...")
                    continue
                
                elif action['type'] == 'summary_title':
                    # Handle thinking title updates in thinking mode
                    if hasattr(self.client, 'Mode') and self.client.Mode == 'thinking':
                        title = action.get('value', '')
                        self._call_callback('on_thinking_title', title)
                    continue
                
                elif status == 'finished':
                    desc = action['value']['arguments'].get('description', '')
                    
                    self._call_callback('on_status', status)
                    self._call_callback('on_finish', desc)
                    return
                
                elif action['type']=="final":
                    Logger.success(f"\n\nPrompt ==> {json.dumps(action['value'])}\n\n Response {json.dumps(results)}  \n\n")
                
                elif action['type'] == 'action':
                    if status == 'running' and action['value']['tool'] == 'user_response':
                        user_response = action['value']['arguments'].get('description', '')
                        self._call_callback('on_message', user_response)
                        continue
                    
                    elif status == 'running':
                        tool = action['value']['tool']
                        args = action['value']['arguments']
                        
                        # Check permission mode
                        if self.permission_mode == "auto":
                            # Auto mode: allow all tools without permission
                            self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                            result = execute_tool(tool, args)
                            results.append(result)
                            prompt = f"Tool output:\n{json.dumps(results)}"
                        elif tool not in self._get_allowed_tools():
                            # Read-only mode: ask for permission for non-read-only tools
                            self._call_callback('on_tool_permission', {'tool': tool, 'arguments': args})
                            
                            # Wait for user response
                            permission = self._wait_for_tool_permission()
                            
                            # Validate permission value
                            valid_permissions = ['allow_once', 'allow_session', 'deny']
                            if permission not in valid_permissions:
                                Logger.warn(f"Invalid permission value '{permission}', defaulting to 'deny'")
                                permission = 'deny'
                            
                            if permission == 'allow_once':
                                # Execute the tool
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                                result = execute_tool(tool, args)
                                prompt = f"Tool output:\n{json.dumps(results)}"
                            elif permission == 'allow_session':
                                # Add to allowed tools and execute (thread-safe)
                                self._add_allowed_tool(tool)
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                                result = execute_tool(tool, args)
                                prompt = f"Tool output:\n{json.dumps(results)}"
                            elif permission == 'deny':
                                # Show the tool was denied in the UI
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'denied': True})
                                result = {'error': 'Tool execution denied by user'}
                                prompt = f"Tool output:\n{json.dumps(results)}"
                        else:
                            # Tool is already allowed for this session
                            self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                            result = execute_tool(tool, args)
                            prompt = f"Tool output:\n{json.dumps(results)}"
                        
                        # Prepare the next prompt with ONLY the latest tool output
                        
                        continue
                    
                    elif status == 'waiting':
                        if action['value']['tool'] == 'ask_user':
                            question = action['value']['arguments'].get('question', '')
                            
                            # Ask the user via callback
                            self._call_callback('on_finish', question)
                            self._call_callback('on_status', 'finished')
                            
                            # Wait for user response
                            # user_response = self._wait_for_response()
                            
                            # if user_response is None:
                            #     # User canceled or error
                            #     self._call_callback('on_finish', 'Agent cancelled')
                            #     return
                            
                            # # Continue with user response (loop back instead of recursing)
                            # prompt = user_response
                            # results = []  # Reset results for new conversation turn
                            return
                        else:
                            # Unknown waiting state - log and exit to prevent infinite loop
                            Logger.warn(f"Unknown waiting state with tool: {action['value']['tool']}")
                            self._call_callback('on_error', f"Unexpected agent state: {status}")
                            return
                    else:
                        # Unknown status - log and exit to prevent infinite loop
                        Logger.warn(f"Unknown status received: {status}")
                        self._call_callback('on_error', f"Unexpected agent status: {status}")
                        return
            
    
    def _wait_for_response(self) -> Optional[str]:
        """Wait for the user to provide a response to the agent's question."""
        with self._pending_lock:
            self.response_event.clear()
            self.pending_response = None
        
        # Wait for response (with timeout)
        if not self.response_event.wait(timeout=self.response_timeout):
            self._call_callback('on_error', f'Timeout waiting for user response ({self.response_timeout}s)')
            return None
        
        with self._pending_lock:
            return self.pending_response
    
    def provide_response(self, response: str):
        """Provide a response to the agent's question from the UI."""
        with self._pending_lock:
            self.pending_response = response
        self.response_event.set()
    
    def _wait_for_tool_permission(self) -> Optional[str]:
        """Wait for the user to provide permission for tool execution."""
        with self._pending_lock:
            self.tool_permission_event.clear()
            self.pending_tool_permission = None
        
        # Wait for response (with timeout)
        if not self.tool_permission_event.wait(timeout=self.response_timeout):
            self._call_callback('on_error', f'Timeout waiting for tool permission ({self.response_timeout}s)')
            return 'deny'
        
        with self._pending_lock:
            return self.pending_tool_permission
    
    def provide_tool_permission(self, permission: str):
        """Provide permission decision for tool execution from the UI."""
        with self._pending_lock:
            self.pending_tool_permission = permission
        self.tool_permission_event.set()
    
    def _call_callback(self, name: str, data: Any):
        """Call a registered callback safely from the thread."""
        if name in self.callbacks:
            callback = self.callbacks[name]
            try:
                # Use call_from_thread to safely update UI from another thread
                self.app.call_from_thread(callback, data)
            except Exception as e:
                Logger.error(f"Callback error '{name}': {e}")
    
    def cancel(self):
        """Cancel the running agent."""
        if self.running:
            # Signal cancellation by providing a None response
            with self._pending_lock:
                self.pending_response = None
            self.response_event.set()
            self.running = False
            Logger.info("Agent cancelled")
    
    def update_model(self, model_name: str):
        """Update the model used by the agent."""
        if self.client:
            self.client.model = model_name
            Logger.info(f"Agent model updated to: {model_name}")
            return True
        return False
