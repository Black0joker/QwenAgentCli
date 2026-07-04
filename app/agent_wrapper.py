import sys
import os
import json
import asyncio
import threading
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
        self.callbacks = {}
        self.pending_response = None
        self.response_event = threading.Event()
        self.response_timeout = response_timeout
        # Tool permission tracking
        # Pre-allowed tools that don't require permission (read-only operations)
        self.allowed_tools_session = {'current_path', 'list_directory', 'read_file'}
        self.pending_tool_permission = None
        self.tool_permission_event = threading.Event()
    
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
            self.client = create_client()
            # Use the system.md from the agent directory
            self.session_id = self.client.create_chat()
            
            
            
            Logger.success(f"Agent initialized with session: {self.session_id}")
            return True
        except Exception as e:
            Logger.error(f"Agent initialization failed: {e}")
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
            self._call_callback('on_status', 'running')
            
            # Run the agent loop
            self._run_agent_loop(user_prompt)
            
        except Exception as e:
            Logger.error(f"Agent thread error: {e}")
            self._call_callback('on_error', str(e))
        finally:
            self.running = False
            self._call_callback('on_status', 'finished')
    
    def _run_agent_loop(self, prompt: str):
        """Main agent loop - adapted from agent/main.py"""
        
        while True:
            try:
                # Send prompt to DeepSeek API
                response = self.client.send_prompt(
                    prompt,
                    self.session_id,
                    parent_message_id=self.parent_message_id,
                )
            except Exception as e:
                self._call_callback('on_error', f"Failed to send prompt: {e}")
                return
            
            status = None
            actions = stream_events(response)
            results = []
            
            for action in actions:
                if action['type'] == 'response_id':
                    self.parent_message_id = action['value']
                    continue
                
                elif action['type'] == 'status':
                    status = action['value']
                    # if status not in ['finished','waiting']:
                        
                    self._call_callback('on_status', status)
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
                
                elif action['type'] == 'action':
                    if status == 'running' and action['value']['tool'] == 'user_response':
                        user_response = action['value']['arguments'].get('description', '')
                        self._call_callback('on_message', user_response)
                        continue
                    
                    elif status == 'running':
                        tool = action['value']['tool']
                        args = action['value']['arguments']
                        
                        # Check if tool needs permission
                        if tool not in self.allowed_tools_session:
                            # Ask for permission
                            self._call_callback('on_tool_permission', {'tool': tool, 'arguments': args})
                            
                            # Wait for user response
                            permission = self._wait_for_tool_permission()
                            
                            if permission == 'allow_once':
                                # Execute the tool
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                                result = execute_tool(tool, args)
                                results.append(result)
                            elif permission == 'allow_session':
                                # Add to allowed tools and execute
                                self.allowed_tools_session.add(tool)
                                self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                                result = execute_tool(tool, args)
                                results.append(result)
                            elif permission == 'deny':
                                # Don't execute, return error message
                                result = {'error': 'Tool execution denied by user'}
                                results.append(result)
                        else:
                            # Tool is already allowed for this session
                            self._call_callback('on_tool', {'tool': tool, 'arguments': args})
                            result = execute_tool(tool, args)
                            results.append(result)
                        
                        # Prepare the next prompt with tool output
                        prompt = f"Tool output:\n{json.dumps(results)}"
                        continue
                    
                    elif status == 'waiting':
                        if action['value']['tool'] == 'ask_user':
                            question = action['value']['arguments'].get('question', '')
                            
                            # Ask the user via callback
                            self._call_callback('on_question', question)
                            self._call_callback('on_status', status)
                            
                            # Wait for user response
                            user_response = self._wait_for_response()
                            
                            if user_response is None:
                                # User canceled or error
                                self._call_callback('on_finish', 'Agent cancelled')
                                return
                            
                            # Continue with user response
                            self._run_agent_loop(user_response)
                            return
                        
                
    
    def _wait_for_response(self) -> Optional[str]:
        """Wait for the user to provide a response to the agent's question."""
        self.response_event.clear()
        self.pending_response = None
        
        # Wait for response (with timeout)
        if not self.response_event.wait(timeout=self.response_timeout):
            self._call_callback('on_error', f'Timeout waiting for user response ({self.response_timeout}s)')
            return None
        
        return self.pending_response
    
    def provide_response(self, response: str):
        """Provide a response to the agent's question from the UI."""
        self.pending_response = response
        self.response_event.set()
    
    def _wait_for_tool_permission(self) -> Optional[str]:
        """Wait for the user to provide permission for tool execution."""
        self.tool_permission_event.clear()
        self.pending_tool_permission = None
        
        # Wait for response (with timeout)
        if not self.tool_permission_event.wait(timeout=self.response_timeout):
            self._call_callback('on_error', f'Timeout waiting for tool permission ({self.response_timeout}s)')
            return 'deny'
        
        return self.pending_tool_permission
    
    def provide_tool_permission(self, permission: str):
        """Provide permission decision for tool execution from the UI."""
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
            self.pending_response = None
            self.response_event.set()
            self.running = False
            Logger.info("Agent cancelled")
