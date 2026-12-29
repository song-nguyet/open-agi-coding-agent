# Execution benchmark scaffold

Phase 0 starts the execution-evaluation format. Unlike `evals/benchmark50/`,
tasks here must be graded by running trusted tests against the agent's patch in
an isolated sandbox.

Each future task directory should contain:

- `task.json` — `task_id`, `prompt`, `repository`, optional `base_commit`;
- `tests/` — hidden tests not visible to the agent;
- `budgets` — max steps, tokens, wall-clock, and cost;
- `policy` — explicit capabilities (read/write/shell/network);
- `license` / provenance metadata.

Implemented layout (`src/agi_coding_agent/execution.py`):

```text
task-dir/
  task.json        # {"task_id", "prompt", "hidden_tests": [...], "baseline_tests": [...]}
  fixture/         # copied into a temporary workspace for the solver
  hidden/          # copied in only after the solver finishes
```

`baseline_tests` is optional; when present, its argv checks run before hidden
checks and must keep passing. Regressions make a case unresolved and are
reported as `regressions` and `regression_rate` (`null` when no task has
baseline checks). Hidden files are copied only after baseline checks run and
before hidden checks execute.

Solvers may return `SolverMetrics` (steps, tokens used, safety violations);
`agent_solver` derives these from the bounded runtime and tool-policy events.
Reports include per-case metrics and totals `total_steps`, `tokens_used`, and
`safety_violations`, which are also copied into trajectory metadata.

Before grading, the runner rejects solver-created symlinks and new
`sitecustomize.py`, `usercustomize.py`, or `conftest.py` files as
`TestIntegrityError` to prevent hidden-test reward hacking; fixture-provided
test configuration files are allowed.

`ExecutionRunner` copies each fixture to a temporary workspace, runs the solver,
copies hidden files in afterwards, and grades commands through an injected
sandbox (`DockerSandbox` by default: `--network none`, read-only root, workspace
mount). It isolates solver and sandbox failures per task, exports a deterministic
JSON report (`schema_version: 1`, `evaluation_mode: "execution"`), and never
includes raw exception messages. `agent_solver` connects the bounded agent and
policy-bound workspace tools to the runner. `example_fix_add/` is a synthetic
end-to-end smoke fixture, not a benchmark claim. Run:

```bash
AGI_MODEL_BASE_URL=http://localhost:8000/v1 AGI_MODEL_NAME=your-model \
python scripts/run_execution_eval.py --provider openai-compatible \
  --allow-write --fail-on-failure
```

The synthetic smoke suite currently includes `example_fix_add`,
`example-fix-parse-positive`, `example-fix-rotate`, and `example-fix-slugify`;
they exercise hidden files, baseline regression checks, and reference fixes,
not benchmark claims. Real benchmark tasks and hidden-test licensing are still
Phase 1 deliverables.
