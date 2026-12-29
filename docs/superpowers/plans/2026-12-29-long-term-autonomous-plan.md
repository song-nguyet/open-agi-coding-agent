# Long-Term Autonomous Hardening Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Move the safety-first coding agent from isolated foundations to a coherent, measured self-improvement loop with sandboxed execution by default.

**Architecture:** Keep default-deny policy and offline dry-run defaults. Compose existing modules (`sandbox`, `provider`, `execution`, `trajectory`, `self_improve`, `verified_runner`, `github_draft`) through narrow orchestration APIs, each with deterministic JSON exports and explicit approval gates.

**Tech Stack:** Python 3.11+ standard library only; pytest, ruff, mypy strict; Docker sandbox contract tested through injected fakes.

**Spec:** `docs/strategy/super-agi-roadmap.md`, `THREAT_MODEL.md`, `COMPATIBILITY.md`.

## Global Constraints

- No new runtime dependencies in `pyproject.toml`.
- Untrusted repository/model content is data, never policy authority.
- Network denied by default; writes/shell require explicit policy grants.
- Every artifact export is deterministic and bounded; never include raw secrets or exception text.
- `ruff check .`, `mypy src`, and `pytest` must pass after every task.
- Commit and push to `origin/main` after each completed task.

## Review Focus

- Shell commands through CLI must not silently fall back to the host when Docker is unavailable.
- Re-running an improvement cycle with identical inputs must produce identical reports and no duplicate trajectory records.
- Approval fingerprints must change if experiment metrics or candidate metadata change.
- A failed promotion must not write partial skill manifests.
- Unknown/unsupported provider or sandbox configuration must fail closed with actionable errors.

---

### Task 1: Sandboxed CLI shell by default

**Files:**
- Modify: `src/agi_coding_agent/cli.py`
- Test: `tests/test_cli.py`

**Interfaces:**
- Consumes: `Policy`, `SandboxedWorkspaceTools(workspace, policy, DockerSandbox(workspace))`, `workspace_registry(tools, extended=True)`
- Produces: CLI `run --allow-shell` routes shell tool calls through `DockerSandbox`; `--sandbox-image IMAGE` selects image; no host-shell path.

- [x] **Step 1: Write the failing test** — monkeypatch `agi_coding_agent.cli.SandboxedWorkspaceTools` to a recorder and assert `--allow-shell --sandbox-image custom:tag` constructs it with a logger whose command includes `docker run --network none`; also assert provider receives sandbox tool output.
- [x] **Step 2: Run test to verify it fails** — `pytest tests/test_cli.py -q` fails with unexpected keyword `--sandbox-image`.
- [x] **Step 3: Implement** — add `--sandbox-image`; when `args.allow_shell`, build `SandboxedWorkspaceTools(Path(workspace), policy, DockerSandbox(Path(workspace), SandboxConfig(image=args.sandbox_image)))`.
- [x] **Step 4: Verify** — `pytest tests/test_cli.py -q` passes; `ruff`, `mypy` clean.
- [x] **Step 5: Commit** — `feat: route CLI shell tools through Docker sandbox`

### Task 2: Improvement cycle orchestration

**Files:**
- Create: `src/agi_coding_agent/improvement.py`
- Create: `scripts/run_improvement_cycle.py`
- Test: `tests/test_improvement.py`

**Interfaces:**
- Consumes: `TrajectoryStore.records()`, `mine_failures(records, min_support)`, `ABRunner.run(tasks, baseline_solver=..., candidate_solver=..., ...)`, `PromotionCandidate`, `PromotionApproval`, `promotion_fingerprint`, `promote_skill`.
- Produces:
  - `@dataclass(frozen=True) ImprovementCycleResult(schema_version, status, mining, experiment, candidate, promoted_path, reason)`
  - `ImprovementCycle(trajectory_store, tasks, *, min_support=2, max_candidates=1).run(*, baseline_solver, candidate_solver, baseline_id, candidate_id, experiment_id, min_delta=0.05, require_significance=False, alpha=0.05, approval=None, skills_dir=None) -> ImprovementCycleResult`
  - If no candidate cluster meets support → `status="no_candidate"`, no experiment.
  - If experiment not accepted → `status="rejected"`, reason from `ABResult.reason`.
  - If accepted and approval matches fingerprint and `skills_dir` set → write manifest via `promote_skill`, `status="promoted"`.
  - If accepted but approval missing/mismatch → `status="awaiting_approval"`, no write.
  - Deterministic `to_dict()`/`write(path)` with redacted/bounded data.

- [x] **Step 1: Write failing tests** — no-candidate path; rejected path; awaiting-approval path with fingerprint; promoted path writes loadable manifest; mismatched approval cannot write; deterministic export.
- [x] **Step 2: Run tests and confirm failure** — module missing.
- [x] **Step 3: Implement** `improvement.py`, script, exports, README/CHANGELOG.
- [x] **Step 4: Verify** — full suite, ruff, mypy.
- [x] **Step 5: Commit** — `feat: add approval-gated improvement cycle`

### Task 3: Trajectory-to-memory candidate mining

**Files:** Create `src/agi_coding_agent/memory_mining.py`, `tests/test_memory_mining.py`; extend `scripts/mine_trajectories.py`.

**Interfaces:**
- `mine_memory_candidates(records, min_support=2) -> tuple[MemoryCandidate,...]` where `MemoryCandidate(candidate_id, content, source, confidence, support, task_ids, approved=False)`.
- Content derived only from failure keys/counts, never raw prompts/outputs; approved default False; deterministic IDs.
- `MemoryStore` accepts explicit approval later; script exports candidates without writing memory.

- [x] Write failing tests for support filtering, deterministic output, no raw text leakage.
- [x] Implement module/script export; verify; commit `feat: mine approval-gated memory candidates`.

### Task 4: Cost-aware provider budgets

**Files:** Extend `src/agi_coding_agent/runtime.py`, `provider.py`; tests `tests/test_cost_budget.py`.

**Interfaces:**
- `@dataclass Pricing(input_per_million: float, output_per_million: float)` validated non-negative.
- `ProviderResponse` gains optional `input_tokens`/`output_tokens`; `OpenAICompatibleProvider` parses `prompt_tokens`/`completion_tokens`; `BoundedRuntime` accepts optional `max_cost_usd` + pricing, raises `RuntimeLimitError` before exceeding.
- Unknown pricing keeps legacy token-only behavior (no silent cost assumptions).

- [x] Write failing tests for cost calculation/exhaustion/legacy behavior.
- [x] Implement; verify; commit `feat: add optional cost budgets to runtime`.

### Task 5: Multi-agent provider role runner

**Files:** Create `src/agi_coding_agent/roles.py`, `tests/test_roles.py`; integrate `SequentialWorkflow`.

**Interfaces:**
- `ProviderRoleRunner(provider, *, max_steps=4, max_tokens=1024, timeout_seconds=60).run(role, context) -> str` using `BoundedRuntime` and a role-specific system prompt; no tools/network.
- Output bounded by workflow budget; secrets redacted; errors mapped to role failure.

- [x] Write failing tests for role prompt isolation, token budget enforcement, provider error redaction.
- [x] Implement; verify; commit `feat: add bounded provider role runner`.

### Task 6: Release evidence refresh + end-to-end verification

**Files:** Update `RELEASE_CANDIDATE.md`, `CHANGELOG.md`, `README.md`, `.github/workflows/ci.yml`.

**Interfaces:** CI runs `scripts/run_verified_task.py --help`, `scripts/build_repo_index.py --help`, benchmark gate, and execution example under injected local sandbox test.

- [x] Add CI smoke commands for new scripts.
- [x] Update release evidence to match exact CI steps.
- [x] Verify full suite + all smoke commands; commit `docs: refresh release evidence for agent loop`.
