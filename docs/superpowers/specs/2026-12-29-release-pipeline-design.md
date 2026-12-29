# Release pipeline and v1.0 gate design

## Intent

M8 currently documents v1.0 release gates without executable checks or release
tooling. The package stays pre-1.0 (`0.1.0.dev0`) and no v1.0 claim is made
until maintainers complete human review and sign a release approval record.

This work adds a reproducible packaging pipeline, artifact checksums, Sigstore
signing in GitHub Actions, approval-bound publishing, tests, and release
documentation. The pipeline must fail closed when evidence or approval is
missing or when a build is not reproducible.

## Goals

- Build wheel and sdist twice in isolated temporary directories and prove the
  two builds have identical file sets and SHA-256 digests.
- Write deterministic `SHA256SUMS` and `release-manifest.json` alongside
  distributions.
- Verify distribution files, checksums, manifest metadata, optional expected
  commit, and a human release approval record before publishing.
- Sign built artifacts with Sigstore keyless signing in the release workflow.
- Publish only through a protected GitHub `release` environment using PyPI
  trusted publishing, and only when an approval record matches the exact
  package version and commit and lists every required gate as passed with
  evidence.
- Keep normal CI offline and deterministic, plus one packaging job that runs
  the reproducible build and verifier.
- Document the release procedure, migration notes, rollback steps, approval
  format, and current limitation that the pipeline verifies same-environment
  reproducibility rather than cross-toolchain bit-for-bit builds.

## Non-goals

- No automatic version bump to `1.0.0`, tag creation, PyPI publication, or
  marking M8 complete in this change.
- No private signing keys or long-lived PyPI tokens in repository secrets.
- No custom binary transparency service or cross-platform reproducible-build
  proof.
- No changes to agent runtime capabilities, policies, or model/provider code.

## Anti-goals

- A release check that reports success when files are missing, extra, or
  modified.
- Publishing triggered automatically on push or without a human approval
  record.
- Treating an approval JSON file as cryptographic proof of a human identity;
  human gating comes from the protected GitHub environment and review process.
- Committing generated `dist/` artifacts.

## Constraints

- Runtime code uses Python standard library only; release extras may add build
  and verification tooling.
- Existing safety boundaries and tests stay intact.
- Python 3.11+ syntax and strict mypy/ruff checks.
- Local tests for release logic must be fast and offline; real packaging is
  exercised in CI and can be smoke-tested manually.

## Approaches considered

1. Docs-only checklists and templates: fast, but gates remain unenforced.
2. Executable gate with checksums and docs, no packaging automation.
3. Full packaging pipeline: reproducible double-build, checksums, Sigstore
   signing, approval-bound PyPI publishing, docs, and tests. **Chosen.**

## Design

### Release library (`src/agi_coding_agent/release.py`)

Standard-library module with explicit failure type `ReleaseGateError`:

- artifact collection and SHA-256 digests;
- deterministic manifest and `SHA256SUMS` generation;
- comparison of two build directories (same non-empty artifact names and
  digests);
- manifest verification: schema, package/version, artifact names, sizes,
  hashes, exact expected file set, manifest/checksum consistency, optional
  expected source commit;
- approval verification: schema, package/version/commit match, every required
  gate present with `status == "passed"` and non-empty evidence, non-empty
  known risks and rollback/migration references.

Manifest schema v1 fields:

```json
{
  "schema_version": 1,
  "package": "open-agi-coding-agent",
  "version": "0.1.0.dev0",
  "source_commit": "<40-char git sha>",
  "source_date_epoch": 1700000000,
  "reproducible": true,
  "artifacts": [
    {"name": "open_agi_coding_agent-0.1.0.dev0-py3-none-any.whl", "sha256": "...", "size": 123}
  ]
}
```

`dist/` contains exactly one wheel, one sdist, `SHA256SUMS`, and
`release-manifest.json`. Verification tolerates only Sigstore bundle companion
files (`.sigstore.json`) for expected files after signing.

Required approval gates: `lint`, `type_check`, `tests`, `cli_smoke`,
`benchmark`, `reproducible_build`, `security_review`, `dependency_review`,
`capability_review`.

### Scripts

- `scripts/build_release.py`: determine commit and deterministic build env
  (`SOURCE_DATE_EPOCH`, `TZ=UTC`, `LC_ALL=C`, `PYTHONHASHSEED=0`), refuse a
  dirty Git worktree unless explicitly running with an injected test builder,
  run `python -m build --no-isolation` twice into temp dirs, compare builds,
  fail on mismatch, copy distributions to `--output-dir`, write `SHA256SUMS`
  and manifest. Refuses a non-empty output directory.
- `scripts/verify_release.py`: verify `--dist` and manifest; optional
  `--expected-commit`; `--approval PATH` and `--require-approval`; print concise
  success or `error: ...` and non-zero exit.

### GitHub workflows

`ci.yml` adds a Python 3.12 packaging job: install `.[dev,release]`, run
`scripts/build_release.py --output-dir build/dist`, then verify it. Existing
lint/type/test/smoke/benchmark matrix remains.

`release.yml` uses `workflow_dispatch` with inputs `source_commit` (40-char Git
SHA to build, default empty meaning the dispatched commit) and boolean `publish`
default false. Because an approval record cannot contain the SHA of the commit
that adds it, build and approval read different refs:

1. `verify`: checkout `inputs.source_commit` (or `github.sha`) into a fresh
   workspace, install `.[dev,release]`, run ruff, mypy, pytest, CLI smoke,
   benchmark, reproducible build, and verification with `--expected-commit`;
   upload `dist` artifact.
2. `sign`: needs verify, `id-token: write`; download `dist`; run
   `sigstore/gh-action-sigstore-python@v3.4.0` on build outputs, producing
   `.sigstore.json` bundles; upload signed artifact directory.
3. `publish`: only when `publish == true`, needs verify and sign, protected
   `release` environment, `id-token: write`; checkout the approval ref (default
   `main`) to read `docs/release/approvals/<version>.json`, verify the approval
   commit is a descendant of the source commit, download signed artifacts, run
   `verify_release.py --require-approval --approval
   docs/release/approvals/<version>.json --expected-commit <source_commit>`,
   copy only wheel/sdist into a publish directory, and use
   `pypa/gh-action-pypi-publish@release/v1` with trusted publishing.

Workflow does not create tags or GitHub releases and does not store tokens.

### Documentation and templates

- `docs/release/process.md`: build, verify, sign, approve, publish, and
  rollback procedure; PyPI trusted publisher + protected environment setup.
- `docs/release/migration-and-rollback.md`: pre-1.0 to v1.0 compatibility
  promises, deprecation path, rollback by yanking, patch release, and reverting
  tags/artifacts; never overwrite published files.
- `docs/release/approval-template.json`: copy to
  `docs/release/approvals/<version>.json`; gate entries and known risks.
- Update `RELEASE_CANDIDATE.md`, `COMPATIBILITY.md`, `SECURITY_REVIEW_CHECKLIST.md`,
  `ROADMAP.md`, `CHANGELOG.md`, `README.md`, `.gitignore` if needed.

### Tests

`tests/test_release.py` covers deterministic manifest/checksum writes, tamper
and missing/extra file detection, Sigstore companion handling, reproducible
build compare pass/fail with injected builder, build script output with fake
builder, approval required/missing/mismatch/incomplete checks, expected commit
mismatch, and verifier CLI exit codes. CI packaging job covers real builds.

## Left to builder

Exact helper signatures and test fixtures, wording of release docs, and
workflow YAML formatting, while preserving the schemas and fail-closed rules
above.
