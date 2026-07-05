from textual.widgets import Static

class CustomFooter(Static):
    """Footer with metadata."""
    def render(self) -> str:
        state = self.app.state if hasattr(self.app, 'state') else None
        agent = self.app.agent if hasattr(self.app, 'agent') else None
        
        # Get mode from agent client if available
        mode = "normal"
        permission_mode = "read-only"
        if agent and agent.client:
            mode = getattr(agent.client, 'Mode', 'normal')
            permission_mode = getattr(agent, 'permission_mode', 'read-only')
        
        if state:
            return f"Workspace: {state.workspace} | Branch: {state.branch} | Model: {state.model} | Mode: {mode} | Permission: {permission_mode}"
        return f"Workspace: . | Branch: main | Model: Qwen3.7-Plus | Mode: {mode} | Permission: {permission_mode}"