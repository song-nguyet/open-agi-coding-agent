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
```

The CLI defaults to a safe, model-free dry run. No shell commands, network calls, or file writes are performed unless an explicitly approved executor is configured.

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
- `.github/` — CI, issue templates, and pull-request guidance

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
