# Open AGI Coding Agent

Open-source foundation for a reliable, safety-first coding agent that can plan, edit, test, and verify software changes in a sandbox.

> This project is an engineering platform for measurable agent capabilities. It does not claim to be artificial general intelligence.

## Status

**Alpha / v0.1.0-dev** — runtime foundation and a deterministic dry-run mode are available. Model providers and privileged tools are intentionally pluggable.

## Quick start

Requires Python 3.11+.

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
agi-coding-agent --help
agi-coding-agent plan "Fix the failing test in src/example.py"
agi-coding-agent run "Review the repository safely" --json
agi-coding-agent trace path/to/trace.jsonl
```

The CLI defaults to a safe, model-free dry run. No shell commands, network calls, or file writes are performed unless an explicitly approved executor is configured. For provider-backed runs, pass `--allow-write` and/or `--allow-shell` to expose the policy-checked workspace tools to the bounded agent loop; `--memory-file`, `--index-file`, and `--build-index` inject bounded approved-memory and repository-index context.

## Architecture

```text
Task -> Planner -> Executor -> Verifier -> Evaluation
              \-> Memory / Tools / Policy / Tracing
```

- **Planner:** turns a request into bounded, inspectable steps.
- **Executor:** invokes registered tools under policy controls.
- **Verifier:** records checks and their outcomes.
- **Policy:** denies unsafe capabilities by default.
- **Memory:** stores explicitly approved facts with provenance.

## Project map

- `src/agi_coding_agent/` — runtime packages
- `evals/` — benchmark task format and evaluation notes
- `docs/` — architecture and contributor documentation
- `COMPATIBILITY.md` — API/CLI compatibility and release gates
- `SECURITY_REVIEW_CHECKLIST.md` — evidence-linked security gate
- `RELEASE_CANDIDATE.md` — current release evidence and procedure
- `CHANGELOG.md` — release history
- `.github/` — CI, issue templates, and pull-request guidance

## M4–M8 foundations

- `MemoryStore` only returns approved, unexpired records; memory is not enabled implicitly.
- `SkillCatalog` loads versioned declarative JSON manifests; skill text is data, never executable authority.
- `SequentialWorkflow` is an injected role harness with shared output/time/role bounds. It does not assume multi-agent quality gains.
- `draft-preview` produces a local GitHub draft payload and fingerprint without network access. Submission requires an operator approval and network policy; no push, merge, or ready-for-review endpoint exists.
- `ExperimentRunner` exports hashes and aggregate metadata, not prompts or raw outputs.
- `OpenAICompatibleProvider` calls a chat-completions endpoint with timeout, retries, token accounting, split input/output usage, and tool-call parsing; `AnthropicProvider` and `GeminiProvider` implement native Messages and generateContent APIs with structured multi-turn tool-call/tool-result messages via `ProviderMessage`; `RuntimeConfig` supports optional `Pricing` and `max_cost_usd` cost budgets; `DockerSandbox` provides a no-network, read-only container boundary; `workspace_registry` binds read/write/search/replace/shell tools to policy grants and advertises their schemas to tool-aware providers.
- `create_provider_from_env` supports preset providers: OpenAI, Anthropic, Gemini, DeepSeek, Groq, Mistral, OpenRouter, Together, Fireworks, Perplexity, xAI, Ollama, LM Studio, vLLM, llama.cpp, Azure OpenAI, GitHub Models, Cerebras, SambaNova, Nebius, Novita, Moonshot/Kimi, Zhipu/GLM, DashScope/Qwen, MiniMax, Hugging Face, plus generic `openai-compatible`. Set `AGI_MODEL_PROVIDER`, `AGI_MODEL_NAME`, and either `AGI_MODEL_API_KEY` or the vendor key (e.g. `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, `DEEPSEEK_API_KEY`); `AGI_MODEL_BASE_URL` overrides the endpoint.
- `ExecutionRunner` grades isolated fixtures with hidden tests run in a sandbox and exports deterministic execution reports; `agent_solver` wires the bounded agent/tool loop as the solver, and `scripts/run_execution_eval.py` runs the suite with a configured provider.
- `SandboxedWorkspaceTools` keeps file read/write workspace-scoped on the host while routing allowlisted shell calls through `DockerSandbox`; host `WorkspaceTools.run_shell` strips inherited environment variables to a minimal allowlist; `agent_solver(..., sandbox_factory=...)` uses it and the execution eval script enables it by default.
- `TrajectoryStore` persists append-only, privacy-minimized records (content hashes + redacted metadata, never raw prompts/outputs); `mine_failures` produces deterministic failure clusters and approval-required skill candidates. Use `scripts/mine_trajectories.py` or `run_execution_eval.py --trajectory ... --mine-failures ...`.
- `ABRunner` compares baseline/candidate solvers on the same execution suite with paired wins/losses/ties and exact McNemar p-values (`require_significance=True` gates acceptance on statistical advantage), exporting deterministic results; `promote_skill` writes a declarative skill manifest only after an accepted improvement and a matching operator approval fingerprint.
- `workspace_registry` exposes `read_file` (with optional `start_line`/`end_line`), `write_file`, `search_files` (optional `path_prefix`), `replace_in_file`, `run_shell` (plus extended `search_repo` (optional `path_prefix`), `list_files` (optional glob `pattern`), sha256-guarded `patch_file`, atomic strict unified-diff `apply_patch`, `delete_file`, `find_symbol`, `find_imports`, `find_references`, fixed-command `run_verification`). CLI `run` gains opt-in `--allow-write` and `--allow-shell`; default remains tool-less dry-run.
- `patch.py` parses strict unified diffs (add/modify/delete), validates relative workspace paths and rejects renames/traversal/symlinks; `apply_unified_patch(..., dry_run=True)` previews atomically and all-or-nothing writes preserve line endings.
- `FallbackProvider` tries providers in order with sanitized failure-type reporting (including structured conversations); `RoutingProvider` picks cheap/strong by deterministic context length. `AGI_MODEL_PROVIDER` accepts comma-separated chains with per-entry models, e.g. `deepseek:deepseek-chat,openrouter:qwen/qwen-2.5-coder`.
- `scripts/run_execution_smoke.py` grades the synthetic example suite with reference `solution.patch` files through the real sandbox (Docker in CI) to verify workspace mount, hidden tests, and baseline regression reporting end-to-end.
- CLI subcommands: `review <diff> [--json] [--output FILE]` runs the fail-closed `DiffReviewer` (exit 0 approve / 1 otherwise); `apply-patch <diff> --workspace ... --allow-write [--dry-run] [--deny-path PATTERN]` applies strict unified diffs atomically while honoring denied paths.
- Redacted JSONL audit traces: `agi-coding-agent run --trace FILE` and `--trace` on verified-task, best-of-N, fix-pipeline, and role scripts append `JsonlTraceSink` events (provider/tool/task lifecycle) without secrets; `BoundedRuntime.run(..., sink=...)` now streams events to a sink.
- `RetryProvider` retries transient provider failures with deterministic exponential backoff (structured-conversation aware); `AGI_MODEL_RETRIES` (0–10) wraps configured providers in the factory with retries + 1 total attempts.
- CLI `context <prompt> [--memory-file ...] [--index-file/--build-index] [--symbols] [--imports] [--scan-injection] [--scan-secrets] [--max-chars N] [--output FILE] [--json]` previews/saves assembled context; `scripts/run_roles.py` runs a bounded multi-role `SequentialWorkflow` over a provider with JSON output including per-role `steps`/`tokens_used`/`cost_usd`, optional workspace context (`--symbols`, `--imports`, memory/skills/index/scan flags), and `--compare-single` literal acceptance comparison.
- `AGI_MODEL_PROVIDER=route` enables deterministic cheap/strong routing via `AGI_MODEL_CHEAP`, `AGI_MODEL_STRONG`, and `AGI_MODEL_ROUTE_THRESHOLD` (default 4000 chars); `AGI_MODEL_RETRIES` wraps the router once.
- CLI `skills <dir> [--json]` lists validated skill manifests; `--skills-dir` feeds skill selection into `context`/`run` and verified-task context assembly.
- CLI `memory list --memory-file FILE [--approved-only] [--query TEXT] [--json]` inspects records; `memory search --memory-file FILE --query TEXT [--limit N] [--include-unapproved]` ranks records via `MemoryStore.search`; `memory prune --memory-file FILE [--json]` removes expired records; `memory stats --memory-file FILE [--json]` reports total/approved/pending/expired; `memory delete --memory-file FILE --record-id ID` removes one record.
- CLI `checkpoint create|list|diff|patch|restore|delete --workspace ... --store ...` manages hashed workspace snapshots/diffs/patches outside the workspace (`restore --dry-run` previews changes, `verify` validates stored hashes); `validate-suite <dir> [--json]` validates execution suite task fixtures.
- `run_execution_eval.py --baseline-report OLD --comparison-output FILE --fail-on-regression` gates new runs against a prior report.
- `load_execution_report` / `compare_execution_reports` validate report JSON and compute deterministic per-task transitions (`fixed`/`regressed`/`new`/`removed`) plus resolve-rate, cost, token, step, and safety deltas; CLI `compare-reports A B [--json] [--output FILE]`.
- `docker_sandbox_factory(image)` and `--sandbox-image` flags select the container image across verification/execution scripts; `Dockerfile.sandbox` provides Python with pytest/ruff/mypy for full verification inside the sandbox (`docker build -f Dockerfile.sandbox -t agi-sandbox:local .`).
- Execution eval and improvement-cycle scripts accept `--extended-tools/--no-extended-tools` (default enabled).
- `VerifiedCodingRunner`/`BestOfNRunner`/`DraftFixPipeline` default to the extended toolset (patch/symbol/import/reference/delete/read-range/verification tools) via `extended_tools=True`; `agent_solver(extended_tools=True)` opts in directly. They capture per-attempt solver metrics (`steps`, `tokens_used`, `cost_usd`) and enforce optional pricing/cost/context budgets including cumulative retry caps (`max_total_cost_usd`); scripts expose `--max-cost-usd`, `--max-total-cost-usd`, `--price-input/output-per-million`, and `--max-context-chars`.
- CLI `doctor [--workspace PATH] [--json]` checks Python, workspace, provider configuration, and Docker availability; `providers [--json]` lists built-in provider presets with `configured` key availability.
- CLI `files [--workspace PATH] [--pattern GLOB] [--limit N] [--deny-path PATTERN] [--json]` lists workspace files.
- CLI `search QUERY [--workspace PATH] [--path-prefix P] [--max-hits N] [--deny-path PATTERN] [--json]` searches workspace text with redacted output.
- CLI `trace FILE [--event-type TYPE]... [--contains TEXT] [--summary] [--json]` renders or summarizes redacted JSONL traces.
- CLI `run ... --output FILE` and `plan ... --output FILE` write final result JSON/summary to a file.
- CLI `run --allow-shell --allow-command NAME` extends the explicit shell allowlist (executable names only; paths rejected); `--deny-path PATTERN` blocks matching workspace paths (glob) for reads/writes across CLI and verified/best-of-N/fix/execution/improvement scripts.
- `SymbolIndex` builds a deterministic Python AST symbol index (classes/functions/methods, nested qualified names, signatures/lines, validated JSON persistence); extended tool `find_symbol` and CLI `symbols <dir> [--query] [--kind] [--path-prefix] [--references NAME] [--output FILE] [--json]` query/save definitions; `ContextAssembler(symbol_index=...)` / `--symbols` injects matching symbol signatures into context.
- `WorkspaceCheckpoint` snapshots/restores workspace files outside the workspace with hashed manifests; `VerifiedCodingRunner` runs bounded attempts, verifies with independent sandboxed commands, feeds failures into retries, and restores the initial checkpoint when attempts are exhausted (`scripts/run_verified_task.py`). Both verified-runner and fix-pipeline scripts accept approved memory / repository-index context flags (`--memory-file`, `--index-file`, `--build-index`).
- `ContextAssembler` builds deterministic, bounded context from approved memory, declarative skill manifests, a workspace file map, and optional indexed code snippets, marked as untrusted data; `VerifiedCodingRunner(context_provider=...)` injects it per attempt (`run_verified_task.py --memory-file ... --build-index/--index-file ...`).
- `RepositoryIndex` builds deterministic chunked lexical indexes with redacted snippets, bounded files/chunks, TF-IDF-style ranking, validated JSON save/load, and safe relative paths (`scripts/build_repo_index.py`).
- `DraftFixPipeline` connects issue input to `VerifiedCodingRunner`, produces a bounded unified diff from workspace checkpoints, and builds an offline draft PR preview with verification results and changed files on success (`scripts/run_fix_pipeline.py`); failed attempts leave the workspace restored and produce no preview.
- `ImprovementCycle` orchestrates trajectory mining -> A/B experiment -> operator-approved promotion, returning `no_candidate`/`rejected`/`awaiting_approval`/`promoted` with deterministic reports (`scripts/run_improvement_cycle.py`).
- `mine_memory_candidates` derives deterministic, unapproved memory candidates from failure clusters without raw prompts/outputs (`scripts/mine_trajectories.py --memory-output ...`); `approve_memory_candidate` promotes a selected candidate into `MemoryStore` only with a matching operator fingerprint (`scripts/approve_memory_candidate.py --list`, then `--candidate-id --operator --fingerprint`).
- `Settings` reads `AGI_MAX_STEPS`, `AGI_MAX_TOKENS`, `AGI_TIMEOUT_SECONDS`, `AGI_MAX_CONTEXT_CHARS`, `AGI_MAX_COST_USD`, and pricing env vars (CLI flags override); `RuntimeConfig(pricing=Pricing(...), max_cost_usd=...)` enforces optional USD cost budgets using provider-reported input/output token splits; providers expose `input_tokens`/`output_tokens` without assuming prices.
- `ProviderRoleRunner` wires bounded, tool-less, redacted provider calls into `SequentialWorkflow` roles with isolated role prompts, cost/pricing budgets (including cumulative `max_total_cost_usd`), event sinks, and metrics callbacks.
- `BestOfNRunner` runs independent verified samples, keeps the first passing workspace, restores on total failure, and exports deterministic per-sample/total `steps`/`tokens_used`/`cost_usd` outcomes (`scripts/run_best_of_n.py`).
- `DiffReviewer` adds a bounded, redacted, fail-closed reviewer gate over diffs; `DraftFixPipeline(reviewer=...)` rejects and restores the workspace when review requests changes. Runtime enforces `max_context_chars` and reports `cost_usd` in CLI/Agent/execution reports; CLI and scripts accept pricing/cost/context budget flags.
- `docs/strategy/super-agi-roadmap.md` documents the measurable path from harness to evaluation-driven, supervised self-improvement.
- `COMPATIBILITY.md` documents API expectations and the evidence required before v1.0.

Example offline draft preview:

```bash
agi-coding-agent draft-preview owner/repo 42 "Investigate issue" agent/issue-42 --body "Context supplied by the maintainer"
python scripts/run_benchmark.py --suite evals/benchmark50 --no-timing
```

## Release pipeline

Release artifacts are built reproducibly twice, checksummed, verified, and
signed with Sigstore in GitHub Actions. Publishing uses PyPI trusted publishing
in a protected `release` environment and requires a matching approval record.

```bash
python scripts/build_release.py --output-dir dist
python scripts/verify_release.py --dist dist --expected-commit "$(git rev-parse HEAD)"
```

See [docs/release/process.md](docs/release/process.md) for the full procedure
and [docs/release/migration-and-rollback.md](docs/release/migration-and-rollback.md)
for compatibility and rollback rules. The package remains pre-1.0 until human
review and approval gates pass.

See [M4–M8 architecture notes](docs/architecture/m4-m8.md) for boundaries and current limitations.

## Safety defaults

- read-only planning mode;
- bounded step count and timeout;
- workspace path enforcement;
- secret values are redacted from events;
- shell/network/write tools require explicit policy grants;
- no automatic Git push, merge, deploy, or credential access.

Read [THREAT_MODEL.md](THREAT_MODEL.md) and [SECURITY.md](SECURITY.md) before enabling tools.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md), [GOVERNANCE.md](GOVERNANCE.md), and [ROADMAP.md](ROADMAP.md). Contributions should include tests and, where relevant, an evaluation task or regression case.

## License

Apache-2.0. See [LICENSE](LICENSE).
