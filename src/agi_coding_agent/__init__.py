"""Open AGI Coding Agent runtime foundation."""

__version__ = "0.1.0.dev0"

from .agent import Agent, AgentResult
from .benchmark import BenchmarkCase, BenchmarkReport, BenchmarkRunner
from .best_of_n import BestOfNError, BestOfNResult, BestOfNRunner, SampleOutcome
from .checkpoint import Checkpoint, CheckpointError, WorkspaceCheckpoint
from .coding_tools import workspace_registry
from .config import Settings
from .context import ContextAssembler, ContextPacket
from .execution import (
    ExecutionCase,
    ExecutionCheck,
    ExecutionReport,
    ExecutionRunner,
    ExecutionTask,
    SolverMetrics,
    load_execution_tasks,
)
from .github_draft import (
    Approval,
    DraftPreview,
    IssueInput,
    preview_from_issue,
    submit_approved_draft,
)
from .improvement import ImprovementCycle, ImprovementCycleResult
from .index import IndexedChunk, RepositoryIndex, RepositoryIndexError, SearchSnippet
from .memory import MemoryRecord, MemoryStore, new_memory
from .memory_approval import (
    MemoryApproval,
    MemoryApprovalError,
    approve_memory_candidate,
    load_memory_candidates,
    memory_candidate_fingerprint,
)
from .memory_mining import (
    MemoryCandidate,
    MemoryMiningError,
    export_memory_candidates,
    mine_memory_candidates,
)
from .models import Task
from .multi_agent import (
    SequentialWorkflow,
    WorkflowBudget,
    WorkflowResult,
    acceptance_coverage,
    compare_runs,
)
from .patch import (
    FilePatch,
    Hunk,
    PatchError,
    PatchFileStat,
    PatchResult,
    apply_unified_patch,
    parse_unified_patch,
)
from .pipeline import DraftFixPipeline, FixPipelineResult
from .provider import (
    PROVIDER_PRESETS,
    AnthropicProvider,
    ConversationProvider,
    DryRunProvider,
    GeminiProvider,
    ModelProvider,
    OpenAICompatibleProvider,
    ProviderError,
    ProviderMessage,
    ProviderPreset,
    ProviderResponse,
    create_provider_from_env,
)
from .repository import FileContent, PatchTool, RepositoryReader, SearchHit
from .research import ExperimentResult, ExperimentRunner, Strategy
from .reviewer import DiffReviewer, ReviewDecision, ReviewerError
from .roles import ProviderRoleRunner, RoleRunnerError
from .routing import FallbackProvider, RetryProvider, RoutingProvider
from .runtime import BoundedRuntime, Pricing, RuntimeConfig
from .sandbox import DockerSandbox, SandboxConfig, SandboxedWorkspaceTools, SandboxResult
from .self_improve import (
    ABResult,
    ABRunner,
    ExperimentError,
    PromotionApproval,
    PromotionCandidate,
    mcnemar_exact_p,
    promote_skill,
    promotion_fingerprint,
)
from .skills import SkillCatalog, SkillManifest
from .trajectory import (
    FailureCluster,
    FailureMiningReport,
    SkillCandidate,
    TrajectoryError,
    TrajectoryRecord,
    TrajectoryStore,
    create_record,
    mine_failures,
    records_from_execution_report,
)
from .verified_runner import (
    AttemptRecord,
    VerificationCheck,
    VerifiedCodingRunner,
    VerifiedRunError,
    VerifiedRunResult,
    VerifyCommand,
)

__all__ = [
    "PROVIDER_PRESETS",
    "ABResult",
    "ABRunner",
    "Agent",
    "AgentResult",
    "AnthropicProvider",
    "Approval",
    "AttemptRecord",
    "BenchmarkCase",
    "BenchmarkReport",
    "BenchmarkRunner",
    "BestOfNError",
    "BestOfNResult",
    "BestOfNRunner",
    "BoundedRuntime",
    "Checkpoint",
    "CheckpointError",
    "ContextAssembler",
    "ContextPacket",
    "ConversationProvider",
    "DiffReviewer",
    "DockerSandbox",
    "DraftFixPipeline",
    "DraftPreview",
    "DryRunProvider",
    "ExecutionCase",
    "ExecutionCheck",
    "ExecutionReport",
    "ExecutionRunner",
    "ExecutionTask",
    "ExperimentError",
    "ExperimentResult",
    "ExperimentRunner",
    "FailureCluster",
    "FailureMiningReport",
    "FallbackProvider",
    "FileContent",
    "FilePatch",
    "FixPipelineResult",
    "GeminiProvider",
    "Hunk",
    "ImprovementCycle",
    "ImprovementCycleResult",
    "IndexedChunk",
    "IssueInput",
    "MemoryApproval",
    "MemoryApprovalError",
    "MemoryCandidate",
    "MemoryMiningError",
    "MemoryRecord",
    "MemoryStore",
    "ModelProvider",
    "OpenAICompatibleProvider",
    "PatchError",
    "PatchFileStat",
    "PatchResult",
    "PatchTool",
    "Pricing",
    "PromotionApproval",
    "PromotionCandidate",
    "ProviderError",
    "ProviderMessage",
    "ProviderPreset",
    "ProviderResponse",
    "ProviderRoleRunner",
    "RepositoryIndex",
    "RepositoryIndexError",
    "RepositoryReader",
    "RetryProvider",
    "ReviewDecision",
    "ReviewerError",
    "RoleRunnerError",
    "RoutingProvider",
    "RuntimeConfig",
    "SampleOutcome",
    "SandboxConfig",
    "SandboxResult",
    "SandboxedWorkspaceTools",
    "SearchHit",
    "SearchSnippet",
    "SequentialWorkflow",
    "Settings",
    "SkillCandidate",
    "SkillCatalog",
    "SkillManifest",
    "SolverMetrics",
    "Strategy",
    "Task",
    "TrajectoryError",
    "TrajectoryRecord",
    "TrajectoryStore",
    "VerificationCheck",
    "VerifiedCodingRunner",
    "VerifiedRunError",
    "VerifiedRunResult",
    "VerifyCommand",
    "WorkflowBudget",
    "WorkflowResult",
    "WorkspaceCheckpoint",
    "__version__",
    "acceptance_coverage",
    "apply_unified_patch",
    "approve_memory_candidate",
    "compare_runs",
    "create_provider_from_env",
    "create_record",
    "export_memory_candidates",
    "load_execution_tasks",
    "load_memory_candidates",
    "mcnemar_exact_p",
    "memory_candidate_fingerprint",
    "mine_failures",
    "mine_memory_candidates",
    "new_memory",
    "parse_unified_patch",
    "preview_from_issue",
    "promote_skill",
    "promotion_fingerprint",
    "records_from_execution_report",
    "submit_approved_draft",
    "workspace_registry",
]
