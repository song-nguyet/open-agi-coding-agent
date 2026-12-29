"""Open AGI Coding Agent runtime foundation."""

__version__ = "0.1.0.dev0"

from .agent import Agent, AgentResult
from .benchmark import BenchmarkCase, BenchmarkReport, BenchmarkRunner
from .coding_tools import workspace_registry
from .config import Settings
from .execution import (
    ExecutionCase,
    ExecutionCheck,
    ExecutionReport,
    ExecutionRunner,
    ExecutionTask,
    load_execution_tasks,
)
from .github_draft import (
    Approval,
    DraftPreview,
    IssueInput,
    preview_from_issue,
    submit_approved_draft,
)
from .memory import MemoryRecord, MemoryStore, new_memory
from .models import Task
from .multi_agent import (
    SequentialWorkflow,
    WorkflowBudget,
    WorkflowResult,
    acceptance_coverage,
    compare_runs,
)
from .provider import (
    PROVIDER_PRESETS,
    AnthropicProvider,
    DryRunProvider,
    GeminiProvider,
    ModelProvider,
    OpenAICompatibleProvider,
    ProviderError,
    ProviderPreset,
    ProviderResponse,
    create_provider_from_env,
)
from .repository import FileContent, PatchTool, RepositoryReader, SearchHit
from .research import ExperimentResult, ExperimentRunner, Strategy
from .runtime import BoundedRuntime, RuntimeConfig
from .sandbox import DockerSandbox, SandboxConfig, SandboxedWorkspaceTools, SandboxResult
from .skills import SkillCatalog, SkillManifest

__all__ = [
    "PROVIDER_PRESETS",
    "Agent",
    "AgentResult",
    "AnthropicProvider",
    "Approval",
    "BenchmarkCase",
    "BenchmarkReport",
    "BenchmarkRunner",
    "BoundedRuntime",
    "DockerSandbox",
    "DraftPreview",
    "DryRunProvider",
    "ExecutionCase",
    "ExecutionCheck",
    "ExecutionReport",
    "ExecutionRunner",
    "ExecutionTask",
    "ExperimentResult",
    "ExperimentRunner",
    "FileContent",
    "GeminiProvider",
    "IssueInput",
    "MemoryRecord",
    "MemoryStore",
    "ModelProvider",
    "OpenAICompatibleProvider",
    "PatchTool",
    "ProviderError",
    "ProviderPreset",
    "ProviderResponse",
    "RepositoryReader",
    "RuntimeConfig",
    "SandboxConfig",
    "SandboxResult",
    "SandboxedWorkspaceTools",
    "SearchHit",
    "SequentialWorkflow",
    "Settings",
    "SkillCatalog",
    "SkillManifest",
    "Strategy",
    "Task",
    "WorkflowBudget",
    "WorkflowResult",
    "__version__",
    "acceptance_coverage",
    "compare_runs",
    "create_provider_from_env",
    "load_execution_tasks",
    "new_memory",
    "preview_from_issue",
    "submit_approved_draft",
    "workspace_registry",
]
