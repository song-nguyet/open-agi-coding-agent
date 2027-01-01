# Changelog

## Unreleased

- Added deterministic planning-smoke benchmark metrics with versioned JSON reports.
- Added a canonical 50-task synthetic benchmark suite and generator.
- Added draft GitHub transport contract tests and branch-reference validation.
- Added a security review checklist and release evidence workflow notes.
- Added `agi_coding_agent.release` manifest, checksum, reproducibility, and
  approval verification plus `scripts/build_release.py` and
  `scripts/verify_release.py`.
- Added deterministic double-build CI packaging job, Sigstore keyless signing,
  and approval-bound PyPI trusted-publishing release workflow.
- Added release process, migration/rollback plan, and approval template under
  `docs/release/`.
- Hardened benchmark CI gating (`--fail-on-failure` + artifact upload), evaluation payload validation, generator cleanup, and branch/repository ref validation.
- Added Phase 0 execution foundation: OpenAI-compatible provider with tool-call parsing, bounded tool loop, Docker sandbox adapter, policy-bound workspace registry, CLI provider config, execution-eval scaffold, and Super AGI strategy roadmap.
- Added `ExecutionRunner` and `ExecutionTask`: isolated fixture copy, hidden-test grading through an injected sandbox, per-task failure isolation, and deterministic execution reports.
- Added `agent_solver`, an end-to-end example execution fixture, and `scripts/run_execution_eval.py` with `--fail-on-failure`.
- Added multi-provider support: native Anthropic and Gemini adapters, OpenAI-compatible presets for 25+ providers/local runtimes, vendor API-key env fallbacks, Azure `api-key` auth, and `create_provider_from_env`.
- Added policy-gated `search_files` and `replace_in_file` workspace tools and advertised registry tool specs to tool-aware providers.
- Added JSON argument schemas for workspace tools and serialized them to OpenAI-compatible, Anthropic, and Gemini provider payloads.
- Added optional execution benchmark `baseline_tests` with regression checks and deterministic `regressions` / `regression_rate` report metrics.
- Added `SolverMetrics` and per-case/report step, token, and safety-denial metrics wired from `AgentResult` and runtime events into execution reports and trajectory metadata.
- Added CLI `run --allow-write` and `--allow-shell` flags that wire policy-checked workspace tools into the bounded agent loop.
- Added execution test-integrity guards that reject solver-created symlinks and new Python/pytest startup hooks (`sitecustomize.py`, `usercustomize.py`, `conftest.py`) as `TestIntegrityError`.
- Added `agi-coding-agent trace` viewer for redacted JSONL traces with event limits and JSON output, and fixed `scripts/run_verified_task.py` to use an external temporary checkpoint directory by default.
- Expanded the synthetic execution smoke suite with parse-positive, rotate, and slugify fixtures covering hidden files and baseline regression checks.
- Wired approved memory and repository-index context options (`--memory-file`, `--index-file`, `--build-index`) into `scripts/run_fix_pipeline.py`.
- Redacted secret values from checkpoint unified diffs and from approved-memory, skill, and code-snippet context assembly.
- Added structured multi-turn `ProviderMessage` conversations so runtime tool calls/results are serialized natively for OpenAI-compatible, Anthropic, and Gemini providers.
- Added CLI `run --memory-file`, `--index-file`, and `--build-index` options that inject bounded approved memory and repository-index context into the task prompt.
- Centralized tool-spec advertisement in `Agent.run` so CLI and direct API tool grants expose schemas to tool-aware providers consistently.
- Added `SandboxedWorkspaceTools` and `agent_solver(..., sandbox_factory=...)` so agent shell calls run inside the container sandbox; execution eval script enables it by default.
- Added privacy-minimized trajectory store (`TrajectoryStore`), execution-report recorder, deterministic failure mining with approval-gated skill candidates, and `scripts/mine_trajectories.py`.
- Added `ABRunner` deterministic A/B experiments and approval-fingerprinted `promote_skill` manifest promotion.
- Added repository tools (`search_repo`, `list_files`, sha256-guarded `patch_file`, fixed-command `run_verification`) and CLI `run --allow-write/--allow-shell` flags.
- Added `WorkspaceCheckpoint` (snapshot/diff/restore with cache cleanup) and `VerifiedCodingRunner` (bounded retry with verification feedback and rollback on failure), plus `scripts/run_verified_task.py`.
- Added `ContextAssembler`/`ContextPacket` for deterministic bounded context from approved memory, skills, and workspace map; integrated via `VerifiedCodingRunner(context_provider=...)` and `--memory-file`.
- Added deterministic `RepositoryIndex` (chunked lexical search, redacted snippets, validated JSON persistence), context snippet retrieval, `--build-index`/`--index-file`, and `scripts/build_repo_index.py`.
- Added bounded unified diff generation in checkpoints and `DraftFixPipeline` (issue -> verified fix -> offline draft PR preview with verification summary, changed files, and diff), plus `scripts/run_fix_pipeline.py`.
- Added paired McNemar statistics (`wins`/`losses`/`ties`, exact p-value) and `require_significance`/`alpha` gating to `ABRunner`.
- Added approval-gated `ImprovementCycle` orchestration, `scripts/run_improvement_cycle.py`, and sandboxed CLI `run --allow-shell` via Docker with `--sandbox-image`.
- Added deterministic approval-gated memory candidate mining from failures and `--memory-output` in `scripts/mine_trajectories.py`.
- Added optional cost budgets (`Pricing`, `RuntimeConfig.max_cost_usd`) and provider input/output token split reporting.
- Added `--memory-file`, `--index-file`, and `--build-index` context options to `scripts/run_best_of_n.py`.
- Redacted secret values in execution and verified-runner check outputs/argv and retry feedback, preventing credential leakage into reports or prompts.
- Bounded structured provider conversation history by `RuntimeConfig.max_context_chars`, trimming older messages and long tool observations while preserving the initial task prompt.
- Added `ProviderRoleRunner` for bounded provider-backed `SequentialWorkflow` roles.
- Added `BestOfNRunner` independent verified sampling with deterministic reports and `scripts/run_best_of_n.py`.
- Added bounded runtime context windows (`max_context_chars`), cost reporting in `AgentResult`/CLI/`result_to_dict`, CLI pricing/cost flags, and Docker integration tests.
- Added fail-closed redacted `DiffReviewer` gate and optional `DraftFixPipeline(reviewer=...)` rollback on rejected review.
- Added cost propagation through `agent_solver`/`SolverMetrics`/execution reports/trajectory metadata, pricing flags in execution eval and reviewer flags in fix pipeline script.
- Added operator-fingerprinted memory candidate approval and `scripts/approve_memory_candidate.py`.
- Allowed memory-approval listing without a memory file and added validated optional `--expires-at` expiry support.
- Added tool-spec advertisement routing so `RoutingProvider` forwards advertised schemas to both cheap and strong providers.
- Made unified multi-file patch application roll back already-applied files and clean temporary files if a later write fails.
- Hardened Docker sandbox commands with `--cap-drop ALL` and `no-new-privileges`.
- Added CLI `review --title` support and inferred changed-file status/paths from unified diffs for the diff reviewer.
- Fixed `RetryProvider` to forward advertised tool schemas to its wrapped provider.
- Rejected symlink targets in `JsonlTraceSink` to prevent trace writes escaping through symlinks.
- Added CLI `--skills-dir` context option for `run` and `context` so declarative skill manifests can enter assembled context.
- Added `--skills-dir` context support to verified-task, fix-pipeline, and best-of-N scripts.
- Added input/output token split reporting to runtime state and `ReviewDecision` cost metrics.
- Validated memory `expires_at`/`created_at` timestamps on write and converted corrupt memory-file entries into clear `ValueError`s.
- Added context-provider injection to `agent_solver` and memory/skills/index context flags to `scripts/run_execution_eval.py`.
- Wired approved memory, skill catalog, and repository-index context into both solvers used by `scripts/run_improvement_cycle.py`.
- Added CLI `run --scan-injection` warnings for prompt-injection patterns found in assembled context and workspace files.
- Hardened CLI text-file inputs to reject symlinks and files over 5 MB for scan, review, and patch commands.
- Added `--trace` audit logging to execution-eval and improvement-cycle scripts.
- Added pricing and max-cost budget enforcement options to `DiffReviewer`, with fix-pipeline review sharing configured pricing.
- Added CLI `review` pricing and max-cost flags.
- Fixed CLI `run --scan-injection` to scan workspace files even when no memory/skills/index context sources are configured.
- Added strict atomic unified-diff parser/applier (`apply_patch` tool, dry-run, workspace-safe paths) with checkpoint roundtrip tests.
- Added provider fallback chains, deterministic context-length routing, and comma-separated provider:model factory chains.
- Added reference solution patches and `scripts/run_execution_smoke.py` end-to-end Docker grading smoke in CI.
- Added CLI `review` and `apply-patch` subcommands with JSON output and policy/dry-run handling.
- Added redacted JSONL trace-path support through `agent_solver`, `VerifiedCodingRunner`, `BestOfNRunner`, `DraftFixPipeline`, CLI `run --trace`, and runner scripts.
- Added `RetryProvider` bounded exponential backoff and `AGI_MODEL_RETRIES` factory wrapping.
- Added CLI `context` preview subcommand, `ContextPacket.to_dict()`, and `scripts/run_roles.py` multi-role workflow runner.
- Added factory `route` provider configuration (`AGI_MODEL_CHEAP`/`AGI_MODEL_STRONG`/`AGI_MODEL_ROUTE_THRESHOLD`).
- Added CLI `skills` listing and `--skills-dir` context integration.
- Added CLI `memory list/delete` subcommands and `MemoryStore.records()`.
- Added CLI `checkpoint create/list/diff/patch/restore` subcommands.
- Added validated execution report loading, deterministic baseline comparisons, and CLI `compare-reports`.
- Added `docker_sandbox_factory`, `--sandbox-image` script flags, and `Dockerfile.sandbox` verification image.
- Captured solver step/token/cost metrics in verified-runner attempts/results and propagated pricing/context budgets through runners and scripts.
- Added checkpoint deletion and CLI `validate-suite` for execution suites.
- Added CLI `doctor` environment checks and `providers` preset listing.
- Added trace filtering (`--event-type`, `--contains`) and `--summary` output.
- Added repeatable CLI `run --allow-command` shell allowlist extension with validation.
- Added Python AST `SymbolIndex`, `find_symbol` tool, and CLI `symbols` query command.
- Integrated symbol search into `ContextAssembler` and CLI `run`/`context` via `--symbols`, including return annotations in signatures.
- Added heuristic prompt-injection scanner, CLI `scan-injection`, and `context --scan-injection` findings.
- Added AST reference lookup (`find_references`), extended tool, and CLI `symbols --references`.
- Added Python import graph (`ImportGraph`), cycle detection, validated persistence, and CLI `imports`.
- Integrated internal import edges into `ContextAssembler` and CLI context/run via `--imports`.
- Added deterministic repository overview analysis and CLI `overview`.
- Added extended `find_imports` tool for import edges and cycles.
- Added verified-result trajectory recording and `run_verified_task.py --trajectory`.
- Added secret token scanner/redaction across tracing and CLI `scan-secrets`.
- Extended repository overview with optional bounded secret scanning (`--scan-secrets`).
- Added `ContextAssembler(scan_for_secrets=True)` / `context --scan-secrets` findings.
- Added `run --scan-secrets` context warnings.
- Fixed `run --imports` to actually build and include the import graph; added `--imports` to verified-task script.
- Added optional line-range reads to the `read_file` tool with argument validation.

## 0.1.0-dev0

- Added bounded runtime, policy-gated workspace tools, verifier interfaces, offline evaluation tasks, memory, skills, multi-agent harness, draft preview, and research experiment foundations.
