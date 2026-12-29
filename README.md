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
