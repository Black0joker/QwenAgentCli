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
        
        permission_mode = "auto"
        mode = "normal"
        if agent and agent.client:
            permission_mode = getattr(agent, 'permission_mode', 'read-only')
            mode = getattr(agent, 'mode', 'normal')
        
        if state:
            parts = [f"[dim]Workspace:[/dim] {state.workspace}"]
            # Only show Branch field if a git repo was detected
            if state.branch is not None:
                parts.append(f"[dim]Branch:[/dim] {state.branch}")
            parts.append(f"[dim]Model:[/dim] {state.model}")
            parts.append(f"[dim]Mode:[/dim] {mode}")
            parts.append(f"[dim]Permission:[/dim] {permission_mode}")
            return "  ".join(parts)
        parts = ["[dim]Workspace:[/dim] .", "[dim]Model:[/dim] Qwen3.8-Max", f"[dim]Mode:[/dim] {mode}", f"[dim]Permission:[/dim] {permission_mode}"]
        return "  ".join(parts)