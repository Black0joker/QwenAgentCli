from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

@dataclass
class AppState:
    """Application state container for UI metadata."""
    model: str = "qwen3.7-plus"
    workspace: str = "."
    branch: str = "main"
    settings: dict = field(default_factory=dict)

    def set_model(self, model: str) -> None:
        """Change the current model."""
        self.model = model

    def set_workspace(self, path: str) -> None:
        """Set workspace directory."""
        self.workspace = path

    def set_branch(self, branch: str) -> None:
        """Set git branch."""
        self.branch = branch
