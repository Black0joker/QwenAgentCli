from textual.widgets import Static

class CustomFooter(Static):
    """Footer with metadata."""
    def render(self) -> str:
        state = self.app.state if hasattr(self.app, 'state') else None
        if state:
            return f"Workspace: {state.workspace} | Branch: {state.branch} | Model: {state.model} "
        return "Workspace: . | Branch: main | Model: gemini-3.1 "