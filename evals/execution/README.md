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

Grading is planned through `DockerSandbox` (`--network none`, read-only root,
workspace mount) and trusted task verifiers. No real task is claimed as passing
until this runner and hidden-test grading are implemented in Phase 1.
