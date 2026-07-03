from textual.widgets import Static

class CustomFooter(Static):
    """Footer with metadata."""
    def render(self) -> str:
        state = self.app.state if hasattr(self.app, 'state') else None
        agent = self.app.agent if hasattr(self.app, 'agent') else None
        
        # Get mode from agent client if available
        mode = "normal"
        if agent and agent.client:
            mode = getattr(agent.client, 'Mode', 'normal')
        
        if state:
            return f"Workspace: {state.workspace} | Branch: {state.branch} | Model: {state.model} | Mode: {mode} "
        return f"Workspace: . | Branch: main | Model: gemini-3.1 | Mode: {mode} "