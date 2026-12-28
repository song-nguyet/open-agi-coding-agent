"""Open AGI Coding Agent runtime foundation."""

__version__ = "0.1.0.dev0"

from .agent import Agent, AgentResult
from .config import Settings
from .models import Task

__all__ = ["Agent", "AgentResult", "Settings", "Task", "__version__"]
