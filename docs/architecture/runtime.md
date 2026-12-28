# Runtime architecture

The initial runtime is intentionally provider-neutral and planning-only. `Task` enters `Agent`, the planner emits bounded `PlanStep` objects, and `AgentResult` records safe events. Future executors must sit behind `Policy` and `WorkspaceTools`; they must not call shell, network, Git, or model APIs directly from orchestration code.

## Extension points

- model provider adapter;
- executor and verifier interfaces;
- repository index and approved memory store;
- sandbox backend;
- OpenTelemetry-compatible tracing adapter;
- benchmark runner.
