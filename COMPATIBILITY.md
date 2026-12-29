# Compatibility and release policy

## Current status

The package is pre-1.0 (`0.1.0.dev0`). Public APIs may change between minor releases, but changes should be documented and tested. This document is a policy proposal and does not claim that a v1.0 security review or release has occurred.

## Supported interfaces

- Python: 3.11 and newer; CI currently exercises 3.11, 3.12, and 3.13.
- CLI: `agi-coding-agent --help`, `--version`, `plan`, and offline `run`.
- Python imports: `agi_coding_agent.Agent`, `AgentResult`, `Task`, `Settings`, `BoundedRuntime`, `RuntimeConfig`, `DryRunProvider`, `ProviderResponse`, `RepositoryReader`, `PatchTool`, `FileContent`, and `SearchHit`.
- Serialized task and result payloads: JSON objects as emitted by `to_dict()`; field additions should remain additive where practical.

## Deprecation

After v1.0, public API removals require a deprecation notice in a minor release and removal only in a later major release. Security fixes may require immediate behavior changes. CLI output is not a stable machine interface unless `--json` is selected.

## Release gates

A v1.0 release requires all of the following:

- passing supported-Python CI;
- clean benchmark and regression report with failures included;
- dependency and security review by maintainers;
- permission and prompt-injection review for every enabled capability;
- reproducible double-build and verified `SHA256SUMS` / `release-manifest.json`
  via `scripts/build_release.py` and `scripts/verify_release.py`;
- signed artifacts and an approval record in `docs/release/approvals/<version>.json`
  matching the exact package version and source commit, with every required
  gate linked to evidence, recorded known risks, and rollback/migration refs;
- changelog, migration notes, and rollback plan (see
  `docs/release/migration-and-rollback.md`);
- maintainer approval of remaining known risks through the protected GitHub
  `release` environment.

See `docs/release/process.md` for the procedure. Passing tests or publishing
this policy alone does not satisfy the security-review gate.
