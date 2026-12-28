"""Open AGI Coding Agent runtime foundation."""

__version__ = "0.1.0.dev0"

from .agent import Agent, AgentResult
from .config import Settings
from .models import Task
from .provider import DryRunProvider, ModelProvider, ProviderResponse
from .repository import FileContent, PatchTool, RepositoryReader, SearchHit
from .runtime import BoundedRuntime, RuntimeConfig

__all__ = [
    "Agent", "AgentResult", "BoundedRuntime", "DryRunProvider", "ModelProvider",
    "ProviderResponse", "RepositoryReader", "PatchTool", "FileContent", "SearchHit",
    "RuntimeConfig", "Settings", "Task", "__version__",
]
