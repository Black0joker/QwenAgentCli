from textual.widgets import Static

class CustomFooter(Static):
    """Footer with metadata."""
    DEFAULT_CSS = """
    CustomFooter {
        color: #8b949e;
        background: #0d1117;
    }
    """
    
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
            return f"[dim]Workspace:[/dim] {state.workspace} | [dim]Branch:[/dim] {state.branch} | [dim]Model:[/dim] {state.model} | [dim]Mode:[/dim] {mode} | [dim]Permission:[/dim] {permission_mode}"
        return f"[dim]Workspace:[/dim] . | [dim]Branch:[/dim] main | [dim]Model:[/dim] Qwen3.7-Plus | [dim]Mode:[/dim] {mode} | [dim]Permission:[/dim] {permission_mode}"