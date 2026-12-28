"""Open AGI Coding Agent runtime foundation."""

__version__ = "0.1.0.dev0"

from .agent import Agent, AgentResult
from .config import Settings
from .models import Task
from .provider import DryRunProvider, ModelProvider, ProviderResponse
from .github_draft import Approval, DraftPreview, IssueInput, preview_from_issue, submit_approved_draft
from .memory import MemoryRecord, MemoryStore, new_memory
from .multi_agent import SequentialWorkflow, WorkflowBudget, WorkflowResult, acceptance_coverage, compare_runs
from .repository import FileContent, PatchTool, RepositoryReader, SearchHit
from .research import ExperimentResult, ExperimentRunner, Strategy
from .runtime import BoundedRuntime, RuntimeConfig
from .skills import SkillCatalog, SkillManifest

__all__ = [
    "Agent", "AgentResult", "BoundedRuntime", "DryRunProvider", "ModelProvider",
    "ProviderResponse", "RepositoryReader", "PatchTool", "FileContent", "SearchHit",
    "RuntimeConfig", "Settings", "Task", "MemoryRecord", "MemoryStore", "new_memory",
    "SkillManifest", "SkillCatalog", "SequentialWorkflow", "WorkflowBudget", "WorkflowResult",
    "acceptance_coverage", "compare_runs",
    "Approval", "DraftPreview", "IssueInput", "preview_from_issue", "submit_approved_draft",
    "ExperimentResult", "ExperimentRunner", "Strategy", "__version__",
]
