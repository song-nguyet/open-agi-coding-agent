# Contributing

Thanks for helping build a measurable, safety-first coding agent.

## Development setup

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e '.[dev]'
pytest
ruff check .
mypy src
```

## Pull requests

- keep changes focused;
- add or update tests;
- add an evaluation task for behavior changes;
- document new capabilities and permissions;
- never include credentials, private data, or generated build artifacts;
- describe cost, latency, and safety impact when relevant.

All PRs require CI. Features that add a capability must include a policy test and a clear default-deny behavior.

## Design changes

Open an issue or ADR in `docs/adr/` for architecture, data, model, or policy changes. Experimental research belongs behind an explicit flag until it has regression coverage.

## Commit style

Use concise, imperative commits such as `Add workspace path policy` or `Document verifier contract`.
