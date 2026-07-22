import sys
import os
import json
import asyncio
import requests,traceback
from pathlib import Path
from typing import Callable, Dict, Any, Optional

# Import agent modules
from app.agent.module import execute_tool, create_client, EXPECTED_TOOLS, QuenClient, FullParseStream
from app.agent.logger import Logger


def full_stream_events(response):
    """
    High-level generator using FullParseStream for complete answer accumulation.
    Yields parsed final JSON directly without incremental action parsing.
    """
    yield from FullParseStream(response)


class AgentWrapper:
    """
    Wraps the autonomous agent for integration with the Textual UI.
    
    The agent runs as an asyncio task and communicates with the UI via callbacks.
    Uses async/await for better concurrency control instead of threading.
    """
    
    def __init__(self, app, response_timeout=300):
        self.app = app
        self.client = None
        self.session_id = None
        self.parent_message_id = None
        self._running = False
        self._task: Optional[asyncio.Task] = None
        self.system_prompt = None
        self.callbacks = {}
        self.pending_response = None
        self.response_event = asyncio.Event()
        self.response_timeout = response_timeout
        # Tool permission tracking
        # Pre-allowed tools that don't require permission (read-only operations)
        self.allowed_tools_session = {'current_path', 'list_directory', 'read_file'}
        self.pending_tool_permission = None
        self.tool_permission_event = asyncio.Event()
        # Permission mode: "auto" (all tools allowed) or "read-only" (only read-only tools allowed, others ask permission)
        self.permission_mode = "auto"
        # Token tracking: accumulated total across all loop iterations
        self.total_tokens = 0
    
    def _get_allowed_tools(self):
        """Getter for allowed_tools_session."""
        return set(self.allowed_tools_session)
    
    def _add_allowed_tool(self, tool: str):
        """Adder for allowed_tools_session."""
        self.allowed_tools_session.add(tool)
    
    @property
    def running(self):
        return self._running
    
    @running.setter
    def running(self, value):
        self._running = value
        
    def initialize(self):
        """Initialize the agent client (without creating a chat session)."""
        try:
            # Step 1: Create client
            Logger.info("Creating agent client...")
            self.client = create_client()
            
            Logger.success("Agent client initialized successfully")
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
    
    def _ensure_chat_session(self):
        """Create a new chat session if one doesn't exist yet."""
        if self.session_id is None and self.client:
            Logger.info("Creating chat session...")
            self._call_callback("on_status","Creating chat session...")
            self.session_id = self.client.create_chat()
            
            if not self.session_id:
                Logger.error("Failed to create chat session - no session ID returned")
                return False
            
            Logger.success(f"Chat session created: {self.session_id}")
        return True
    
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
        """Run the agent with the given prompt using asyncio."""
        if self.running:
            Logger.warn("Agent is already running")
            return
        
        if not self.client:
            Logger.error("Agent not initialized")
            return
        
        self.running = True
        # Create asyncio task instead of thread
        self._task = asyncio.create_task(self._run_agent_task(user_prompt))
    
    async def _run_agent_task(self, user_prompt: str):
        """Run the agent as an async task."""
        try:
            # Ensure chat session exists before sending first prompt
            if not await asyncio.to_thread(self._ensure_chat_session):
                Logger.error("Failed to create chat session")
                self._call_callback('on_error', 'Failed to create chat session')
                return
            
            # Run the agent loop
            await self._run_agent_loop(user_prompt)
            
        except asyncio.CancelledError:
            self.client.StopSendingPrompt(self.session_id,self.parent_message_id)
            Logger.info("Agent task cancelled")
        except Exception as e:
            Logger.error(f"Agent task error: {e}")
            Logger.error(traceback.format_exc())
            self._call_callback('on_error', str(e))
        finally:
            self.running = False
            self._call_callback('on_status', 'finished')
    
    async def _run_agent_loop(self, initial_prompt: str):
        """Main agent loop - async version using asyncio for concurrency."""
        prompt = initial_prompt
        
        while True:
            try:
                # Send prompt to API using asyncio.to_thread to avoid blocking
                if prompt!=initial_prompt:
                    # self._call_callback('on_status', 'Sending Results .....')
                    pass
                else:
                    self._call_callback('on_status', 'running')
                response = await asyncio.to_thread(
                    self.client.send_prompt,
                    prompt,
                    self.session_id,
                    self.parent_message_id,
                )
                # self._call_callback('on_status', 'Sent ......')
            except Exception as e:
                Logger.error(f"Failed to send prompt: {e}")
                Logger.error(traceback.format_exc())
                self._call_callback('on_error', f"Failed to send prompt: {e}")
                return
            
            status = None
            results = []
            current_tokens = 0
            last_display_status = 'running'
            
            # Stream actions one-by-one from a background thread via asyncio.Queue
            # This avoids blocking the event loop while processing incrementally
            queue: asyncio.Queue = asyncio.Queue()
            
            def _stream_worker():
                try:
                    for act in full_stream_events(response):
                        queue.put_nowait(act)
                except Exception as stream_err:
                    Logger.error(f"Stream worker error: {stream_err}")
                    Logger.error(traceback.format_exc())
                    queue.put_nowait({'type': 'error', 'value': str(stream_err)})
                finally:
                    queue.put_nowait(None)  # Sentinel to signal completion
            
            import threading as _threading
            _stream_thread = _threading.Thread(target=_stream_worker, daemon=True)
            _stream_thread.start()
            
            while True:
                action = await queue.get()
                if action is None:
                    break

                try:
                    if action['type']=="error":

                        if action['value']=='The chat is in progress!':
                            continue
                        self._call_callback('on_error', f"{action['value']}")
                        if action['code']=="Bad_Request":
                            continue
                        elif action['code']=="RateLimited":
                            return
                        
                        else:
                            return
                        
                    if action['type']=="function":
                        self._call_callback('on_error', f"The Model Is hallucinating => {action['name']}")
                        prompt=f"you should request tool from these \n{json.dumps(EXPECTED_TOOLS)}"
                        break
                    
                    if action['type']=="tokens":
                        self.total_tokens = action['value']
                        self._call_callback('on_status', {'tokens': self.total_tokens})
                        continue

                    

                    if action['type'] == 'response_id':
                        self.parent_message_id = action['value']
                        continue
                    
                    if action['type']=='final':

                        respAction=action['value']

                        if respAction==None:
                            prompt="you should request the tools"
                            break

                        status = respAction['status']
                            
                    
                        
                        
                        if status == 'finished':
                            try:
                                desc = respAction['actions'][0]['arguments'].get('description', '')
                            except KeyError as ex:
                                Logger.error(json.dumps(respAction))
                                raise ex
                        
                            self._call_callback('on_finish', desc)
                            
                            return
                        

                        ToolActions=respAction['actions']
                        
                        for toolAction in ToolActions:
                            if status == 'running' and toolAction['tool'] == 'user_response':
                                user_response = toolAction['arguments'].get('description', '')
                                self._call_callback('on_message', user_response)
                                continue
                            
                            elif status == 'running':
                                tool = toolAction['tool']
                                args = toolAction['arguments']
                                
                                # Check permission mode
                                if self.permission_mode == "auto":
                                    # Auto mode: allow all tools without permission
                                    Logger.tool(tool, args)
                                    self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                                    result = await asyncio.to_thread(execute_tool, tool, args)
                                    Logger.tool_result(tool, result)
                                    results.append(result)
                                    prompt = f"Tool output:\n{json.dumps(results)}"
                                elif tool not in self._get_allowed_tools():
                                    # Read-only mode: ask for permission for non-read-only tools
                                    self._call_callback('on_tool_permission', {'tool': tool, 'arguments': args})
                                    
                                    # Wait for user response asynchronously
                                    permission = await self._wait_for_tool_permission()
                                    
                                    # Validate permission value
                                    valid_permissions = ['allow_once', 'allow_session', 'deny']
                                    if permission not in valid_permissions:
                                        Logger.warn(f"Invalid permission value '{permission}', defaulting to 'deny'")
                                        permission = 'deny'
                                    
                                    if permission == 'allow_once':
                                        # Execute the tool
                                        Logger.tool(tool, args)
                                        self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                                        result = await asyncio.to_thread(execute_tool, tool, args)
                                        Logger.tool_result(tool, result)
                                        prompt = f"Tool output:\n{json.dumps(results)}"
                                    elif permission == 'allow_session':
                                        # Add to allowed tools and execute
                                        self._add_allowed_tool(tool)
                                        Logger.tool(tool, args)
                                        self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                                        result = await asyncio.to_thread(execute_tool, tool, args)
                                        Logger.tool_result(tool, result)
                                        prompt = f"Tool output:\n{json.dumps(results)}"
                                    elif permission == 'deny':
                                        # Show the tool was denied in the UI
                                        self._call_callback('on_tool', {'tool': tool, 'arguments': args, 'denied': True})
                                        result = {'error': 'Tool execution denied by user'}
                                        prompt = f"Tool output:\n{json.dumps(results)}"
                                else:
                                    # Tool is already allowed for this session
                                    Logger.tool(tool, args)
                                    self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                                    result = await asyncio.to_thread(execute_tool, tool, args)
                                    Logger.tool_result(tool, result)
                                    prompt = f"Tool output:\n{json.dumps(results)}"
                                
                                # Prepare the next prompt with ONLY the latest tool output
                                
                                continue
                            
                            elif status == 'waiting':
                                if toolAction['tool'] == 'ask_user':
                                    question = toolAction['arguments'].get('question', '')
                                    
                                    # Ask the user via callback
                                    self._call_callback('on_finish', question)
                                    self._call_callback('on_status', 'finished')
                                    
                                    
                                    return
                                else:
                                    # Unknown waiting state - log and exit to prevent infinite loop
                                    Logger.warn(f"Unknown waiting state with tool: {toolAction['tool']}")
                                    self._call_callback('on_error', f"Unexpected agent state: {status}")
                                    return
                            else:
                                # Unknown status - log and exit to prevent infinite loop
                                Logger.warn(f"Unknown status received: {status}")
                                self._call_callback('on_error', f"Unexpected agent status: {status}")
                                return
                    
                except Exception as ex:
                    Logger.error(traceback.format_exc())



    
    async def _wait_for_response(self) -> Optional[str]:
        """Wait asynchronously for the user to provide a response to the agent's question."""
        self.response_event.clear()
        self.pending_response = None
        
        # Wait for response asynchronously (with timeout)
        try:
            await asyncio.wait_for(self.response_event.wait(), timeout=self.response_timeout)
        except asyncio.TimeoutError:
            self._call_callback('on_error', f'Timeout waiting for user response ({self.response_timeout}s)')
            return None
        
        return self.pending_response
    
    def provide_response(self, response: str):
        """Provide a response to the agent's question from the UI."""
        self.pending_response = response
        self.response_event.set()
    
    async def _wait_for_tool_permission(self) -> Optional[str]:
        """Wait asynchronously for the user to provide permission for tool execution."""
        self.tool_permission_event.clear()
        self.pending_tool_permission = None
        
        # Wait for permission asynchronously (with timeout)
        try:
            await asyncio.wait_for(self.tool_permission_event.wait(), timeout=self.response_timeout)
        except asyncio.TimeoutError:
            self._call_callback('on_error', f'Timeout waiting for tool permission ({self.response_timeout}s)')
            return 'deny'
        
        return self.pending_tool_permission
    
    def provide_tool_permission(self, permission: str):
        """Provide permission decision for tool execution from the UI."""
        self.pending_tool_permission = permission
        self.tool_permission_event.set()
    
    def _call_callback(self, name: str, data: Any):
        """Call a registered callback safely from async context."""
        if name in self.callbacks:
            callback = self.callbacks[name]
            try:
                # In async context, use call_later to schedule on the event loop
                # This ensures UI updates happen safely from async tasks
                self.app.call_later(callback, data)
            except Exception as e:
                Logger.error(f"Callback error '{name}': {e}")
                Logger.error(traceback.format_exc())
    
    def cancel(self):
        """Cancel the running agent task."""
        if self.running:
            # Cancel the asyncio task
            if self._task and not self._task.done():
                self._task.cancel()
            self.running = False
            Logger.info("Agent cancelled")
    
    def update_model(self, model_name: str):
        """Update the model used by the agent."""
        if self.client:
            self.client.model = model_name
            Logger.info(f"Agent model updated to: {model_name}")
            return True
        return False
