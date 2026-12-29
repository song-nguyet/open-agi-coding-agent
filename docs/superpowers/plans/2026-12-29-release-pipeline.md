# Release Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a fail-closed, reproducible, signed, approval-gated Python release pipeline for the package without claiming v1.0 completion.

**Architecture:** A standard-library `agi_coding_agent.release` module owns manifest, checksum, reproducibility, and approval validation. Two scripts wrap it: `build_release.py` performs a deterministic double-build; `verify_release.py` verifies artifacts/approval. GitHub Actions runs CI packaging checks, Sigstore keyless signing, and protected-environment PyPI trusted publishing. Docs and an approval template describe the human gate.

**Tech Stack:** Python 3.11+, standard library, `build`/`setuptools`/`wheel`, pytest, ruff, mypy, GitHub Actions, Sigstore, PyPI trusted publishing.

**Spec:** `docs/superpowers/specs/2026-12-29-release-pipeline-design.md`

## Global Constraints

- Package version remains `0.1.0.dev0`; do not tag, publish, or mark M8 complete.
- Do not add private signing keys, PyPI tokens, or other long-lived credentials.
- Runtime package code uses Python standard library only.
- All existing tests, lint, strict mypy, CLI smoke, and offline benchmark behavior must keep passing.
- Fail closed on missing, extra, symlinked, malformed, tampered, or mismatched release data.
- Generated `dist/`, `build/`, and temporary build directories stay untracked.

## Review Focus

- Malformed JSON, wrong field types, or non-object payloads in manifest/approval files: must raise `ReleaseGateError`, never a raw `TypeError`/`JSONDecodeError`.
- Symlinks or hidden/unexpected files inside the distribution directory: must be rejected rather than followed or ignored.
- Whitespace-only approver, evidence, risk entries, or rollback/migration references: must be treated as missing.
- Artifact names containing path separators or traversal segments in a manifest: must be rejected before touching paths.
- Invalid commit SHA or negative/non-integer `SOURCE_DATE_EPOCH`: must fail clearly before building.

---

### Task 1: Release manifest, checksum, and approval library

**Files:**
- Create: `src/agi_coding_agent/release.py`
- Test: `tests/test_release.py`

**Interfaces:**
- Consumes: nothing.
- Produces:
  - constants `PACKAGE_NAME = "open-agi-coding-agent"`, `MANIFEST_FILENAME = "release-manifest.json"`, `CHECKSUMS_FILENAME = "SHA256SUMS"`, `SIGSTORE_SUFFIX = ".sigstore.json"`, `REQUIRED_GATES = ("lint", "type_check", "tests", "cli_smoke", "benchmark", "reproducible_build", "security_review", "dependency_review", "capability_review")`.
  - `class ReleaseGateError(ValueError)`
  - `@dataclass(frozen=True) class Artifact: name: str; sha256: str; size: int`
  - `@dataclass(frozen=True) class ReleaseManifest: schema_version: int; package: str; version: str; source_commit: str; source_date_epoch: int; reproducible: bool; artifacts: tuple[Artifact, ...]` with `to_dict() -> dict[str, object]` and `from_dict(payload: object) -> ReleaseManifest`.
  - `sha256_file(path: Path) -> str`
  - `validate_git_commit(value: str) -> str` (exactly 40 lowercase hex chars, returns value, else `ReleaseGateError`)
  - `collect_artifacts(directory: Path) -> tuple[Artifact, ...]` (exactly one `.whl` and one `.tar.gz`, sorted by name, rejects symlinks/directories/other artifacts)
  - `write_checksums(artifacts: tuple[Artifact, ...], path: Path) -> None`
  - `write_manifest(manifest: ReleaseManifest, path: Path) -> None`
  - `compare_builds(first: Path, second: Path) -> tuple[Artifact, ...]`
  - `verify_manifest(manifest_path: Path, dist_dir: Path, expected_commit: str | None = None) -> ReleaseManifest`
  - `verify_approval(path: Path, manifest: ReleaseManifest) -> None`

- [ ] **Step 1: Write failing tests in `tests/test_release.py`**

Create fixture helper `make_dist(tmp_path, version="0.1.0.dev0")` that writes fake wheel/sdist files plus manifest/checksums using the public writers. Cover:
  - deterministic manifest JSON bytes and sorted `SHA256SUMS` lines; `from_dict(to_dict())` round-trip; invalid commit, negative epoch, wrong schema, duplicate/traversal artifact names, and malformed JSON raise `ReleaseGateError`.
  - `verify_manifest` passes valid dist; detects tampered artifact bytes, missing file, extra hidden/unexpected file, symlink in dist, tampered `SHA256SUMS`, and `expected_commit` mismatch.
  - `verify_manifest` accepts `<expected>.sigstore.json` companions and rejects a bundle whose base is unexpected.
  - `compare_builds` returns artifacts on identical dirs and raises on changed bytes or different filenames.
  - `verify_approval` accepts a complete record; rejects missing/extra/wrong-typed fields, pending gate status, blank/whitespace evidence, blank approver/date/rollback/migration, empty known risks, and version/commit/package mismatch.
  - `docs/release/approval-template.json` parses and lists exactly `REQUIRED_GATES` with status `"pending"` (create template in Task 5; write this test in Task 5 instead if needed).

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_release.py -v`
Expected: FAIL with `ModuleNotFoundError: No module named 'agi_coding_agent.release'`.

- [ ] **Step 3: Implement `src/agi_coding_agent/release.py`**

Use `json`, `hashlib`, `re`, `datetime`, `pathlib`; wrap JSON/type errors in `ReleaseGateError`. Manifest validation enforces schema 1, package/version/commit/epoch/reproducible, names of form `open_agi_coding_agent-{version}-*.whl` and `open_agi_coding_agent-{version}.tar.gz`, sorted unique basename names, and non-negative sizes. `verify_manifest` checks exact expected file set (artifacts + `SHA256SUMS` + manifest name + optional `.sigstore.json` companions for expected files), rejects symlinks/duplicates, validates `SHA256SUMS` against artifacts, and rehashes files. `verify_approval` enforces schema 1, matching package/version/source_commit, non-empty `approved_by`, parseable timezone-aware ISO-8601 `approved_at`, all `REQUIRED_GATES` as objects with `status == "passed"` and non-blank evidence, non-empty list of non-blank `known_risks`, and non-blank `rollback_plan`/`migration_notes`.

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/test_release.py -v && ruff check src/agi_coding_agent/release.py tests/test_release.py && mypy src`
Expected: PASS and clean lint/type checks.

- [ ] **Step 5: Commit**

```bash
git add src/agi_coding_agent/release.py tests/test_release.py
git commit -m "feat: add release manifest and approval verification"
```

---

### Task 2: Reproducible build script

**Files:**
- Create: `scripts/build_release.py`
- Modify: `tests/test_release.py`

**Interfaces:**
- Consumes: Task 1 constants/classes/functions.
- Produces:
  - `BuildCallable = Callable[[Path, Path, dict[str, str]], None]`
  - `deterministic_build_env(source_date_epoch: int) -> dict[str, str]` returning `SOURCE_DATE_EPOCH`, `TZ=UTC`, `LC_ALL=C`, `PYTHONHASHSEED=0`.
  - `resolve_commit(repo_root: Path, override: str | None = None) -> str`
  - `resolve_source_date_epoch(repo_root: Path, override: int | None = None) -> int`
  - `ensure_clean_worktree(repo_root: Path) -> None` (uses `git status --porcelain`; raises `ReleaseGateError` if non-empty or git fails)
  - `build_command(repo_root: Path, outdir: Path, env: dict[str, str]) -> None` (runs `[sys.executable, "-m", "build", "--no-isolation", "--outdir", str(outdir)]` with merged env)
  - `build_reproducibly(repo_root: Path, output_dir: Path, *, source_commit: str, source_date_epoch: int, version: str, builder: BuildCallable = build_command, check_clean: bool = True) -> ReleaseManifest`
  - `main(argv: list[str] | None = None) -> int` with `--repo`, `--output-dir`, `--commit`, `--source-date-epoch`, `--version`.

- [ ] **Step 1: Write failing tests**

Add tests covering:
  - `build_reproducibly` with a fake deterministic builder creates wheel/sdist, `SHA256SUMS`, manifest, and returns matching manifest.
  - fake builder whose second build changes wheel bytes raises `ReleaseGateError` and does not write output artifacts.
  - non-empty output directory raises `ReleaseGateError`.
  - `build_reproducibly` with `check_clean=True` on a dirty git repo raises; clean git repo passes.
  - `deterministic_build_env` exact values; invalid `--source-date-epoch` / invalid `--commit` / dirty tree produce non-zero CLI exit via `main([...])`.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_release.py -v`
Expected: FAIL importing `scripts.build_release`.

- [ ] **Step 3: Implement `scripts/build_release.py`**

Use two `tempfile.TemporaryDirectory(prefix="agi-release-")` builds, `ensure_clean_worktree` before builds when enabled, `compare_builds`, copy artifacts to `output_dir`, then call `write_checksums` and `write_manifest`. Refuse existing non-empty output dir. Ensure temp cleanup and clear `error: ...` handling in `main` with return code 2.

- [ ] **Step 4: Verify**

Run: `pytest tests/test_release.py -v && ruff check scripts/build_release.py tests/test_release.py && mypy src`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/build_release.py tests/test_release.py
git commit -m "feat: add reproducible release build script"
```

---

### Task 3: Release verifier script

**Files:**
- Create: `scripts/verify_release.py`
- Modify: `tests/test_release.py`

**Interfaces:**
- Consumes: Task 1 `verify_manifest`, `verify_approval`, `ReleaseGateError`, `MANIFEST_FILENAME`.
- Produces:
  - `verify_release(dist_dir: Path, manifest_path: Path | None = None, expected_commit: str | None = None, approval_path: Path | None = None, require_approval: bool = False) -> ReleaseManifest`
  - `main(argv: list[str] | None = None) -> int` with `--dist`, `--manifest`, `--expected-commit`, `--approval`, `--require-approval`.

- [ ] **Step 1: Write failing tests**

Cover: CLI returns 0 and prints version/commit for valid dist; returns 2 and prints `error:` for tampered artifact, expected commit mismatch, `--require-approval` without `--approval` or with pending template/approval, and passes with valid approval JSON matching manifest.

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/test_release.py -v`
Expected: FAIL importing `scripts.verify_release`.

- [ ] **Step 3: Implement `scripts/verify_release.py`**

Default manifest to `dist_dir / MANIFEST_FILENAME`. If `require_approval` and `approval_path is None`, raise `ReleaseGateError("--approval is required with --require-approval")`. Validate manifest, then approval when path provided. Catch `ReleaseGateError` in `main`, print `error: ...` to stderr, return 2; on success print `release verification passed: <version> <source_commit>` and return 0.

- [ ] **Step 4: Verify**

Run: `pytest tests/test_release.py -v && ruff check scripts/verify_release.py tests/test_release.py && mypy src`
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add scripts/verify_release.py tests/test_release.py
git commit -m "feat: add release verification script"
```

---

### Task 4: Packaging extras and GitHub workflows

**Files:**
- Modify: `pyproject.toml`
- Modify: `.github/workflows/ci.yml`
- Modify: `.github/workflows/release.yml`

**Interfaces:**
- Consumes: script CLIs from Tasks 2–3.
- Produces: `release` optional dependency group (`build>=1.2`, `setuptools>=68`, `wheel`), CI packaging job, release workflow with verify/sign/publish jobs.

- [ ] **Step 1: Update `pyproject.toml`**

Add:

```toml
release = [
  "build>=1.2",
  "setuptools>=68",
  "wheel",
]
```

- [ ] **Step 2: Add CI packaging job**

In `ci.yml`, add Python 3.12 `package` job: checkout, setup-python, `pip install -e '.[dev,release]'`, `python scripts/build_release.py --output-dir build/dist`, `python scripts/verify_release.py --dist build/dist`. Keep `permissions: contents: read`.

- [ ] **Step 3: Rewrite `release.yml`**

Implement `workflow_dispatch` inputs `source_commit` (default empty), `approval_ref` (default `main`), `publish` (boolean default false). Jobs:
  - `verify`: checkout `ref: ${{ inputs.source_commit || github.sha }}` with `persist-credentials: false`; setup 3.12; install `.[dev,release]`; run ruff, mypy, pytest, CLI smoke, benchmark to `build/benchmark-report.json`, reproducible build to `build/dist`, verify with `--expected-commit "$(git rev-parse HEAD)"`; upload `dist-unsigned` artifact from `build/dist`.
  - `sign`: needs verify; permissions `contents: read`, `id-token: write`; download `dist-unsigned` to `dist`; run `sigstore/gh-action-sigstore-python@v3.4.0` with `inputs: ./dist/*.whl ./dist/*.tar.gz ./dist/SHA256SUMS ./dist/release-manifest.json`; upload `dist-signed` artifact from `dist/`.
  - `publish`: `if: inputs.publish == true`, needs `[verify, sign]`, environment `release`, permissions `contents: read`, `id-token: write`; checkout `ref: ${{ inputs.approval_ref }}` with `fetch-depth: 0`, `persist-credentials: false`; download `dist-signed` to `dist`; check `git merge-base --is-ancestor "$SOURCE_COMMIT" HEAD`; derive version from manifest; run `python scripts/verify_release.py --dist dist --expected-commit "$SOURCE_COMMIT" --require-approval --approval "docs/release/approvals/${VERSION}.json"`; copy only `*.whl` and `*.tar.gz` into `publish/`; `pypa/gh-action-pypi-publish@release/v1` with `packages-dir: publish/`.

- [ ] **Step 4: Verify YAML parses**

Run: `python -c "import yaml, pathlib; [yaml.safe_load(pathlib.Path(p).read_text()) for p in ('.github/workflows/ci.yml', '.github/workflows/release.yml')]; print('ok')"` (if PyYAML unavailable, use `python -m pip show pyyaml` / `ruby -ryaml` fallback); run full `pytest && ruff check . && mypy src`.
Expected: PASS.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml .github/workflows/ci.yml .github/workflows/release.yml
git commit -m "ci: add reproducible signed release pipeline"
```

---

### Task 5: Release docs, approval template, and metadata updates

**Files:**
- Create: `docs/release/process.md`
- Create: `docs/release/migration-and-rollback.md`
- Create: `docs/release/approval-template.json`
- Modify: `README.md`, `RELEASE_CANDIDATE.md`, `COMPATIBILITY.md`, `SECURITY_REVIEW_CHECKLIST.md`, `ROADMAP.md`, `CHANGELOG.md`
- Modify: `tests/test_release.py`

**Interfaces:**
- Consumes: manifest/approval schemas and workflow behavior from Tasks 1–4.
- Produces: documented release procedure, rollback/migration plan, approval template matching `REQUIRED_GATES`.

- [ ] **Step 1: Add docs and template**

`approval-template.json` must contain schema_version 1, package, version `0.1.0.dev0`, placeholder source_commit, empty approved_by/approved_at, `gates` with exactly `REQUIRED_GATES` all `{"status": "pending", "evidence": ""}`, empty `known_risks`, and `rollback_plan`/`migration_notes` pointing at `docs/release/migration-and-rollback.md`.

`process.md` covers: prerequisites (protected `release` environment with reviewers, PyPI trusted publisher matching repo/`release.yml`/environment), creating approval from template in a commit after `source_commit`, dispatching workflow with exact `source_commit` and `publish=false`, verifying checksums/signatures (`sha256sum -c`, `sigstore verify github ...`), dispatching publish, and the fact that approval JSON is policy evidence, not cryptographic identity. Document same-environment reproducibility limitation.

`migration-and-rollback.md` covers: pre-1.0 API policy to v1.0 deprecation promise, CLI `--json` stability, rollback by yanking bad version, never deleting/replacing PyPI files, publishing a patch, reverting tags/release notes, preserving signed artifacts/audit records.

- [ ] **Step 2: Update existing docs/metadata**

Add release pipeline to `RELEASE_CANDIDATE.md` evidence list and retain "not v1.0 claim". Reference scripts/approval in `COMPATIBILITY.md` release gates. Note in `SECURITY_REVIEW_CHECKLIST.md` that approval gates are policy checks, not completed human review. Update `ROADMAP.md` M8 note without checking the box. Add `CHANGELOG.md` Unreleased entries. Add README release commands/process link.

- [ ] **Step 3: Add template sync test**

In `tests/test_release.py`: load `docs/release/approval-template.json`, assert `gates` keys equal `REQUIRED_GATES` and all statuses `"pending"`; assert `process.md` and `migration-and-rollback.md` exist and mention `source_commit`, `yank`/rollback.

- [ ] **Step 4: Verify full suite**

Run: `pytest && ruff check . && mypy src && python scripts/run_benchmark.py --suite evals/benchmark50 --no-timing --output build/benchmark-report.json`
Expected: ALL PASS.

- [ ] **Step 5: Commit**

```bash
git add docs/release README.md RELEASE_CANDIDATE.md COMPATIBILITY.md SECURITY_REVIEW_CHECKLIST.md ROADMAP.md CHANGELOG.md tests/test_release.py
git commit -m "docs: document release gates and rollback process"
```

---

### Task 6: End-to-end local smoke and final validation

**Files:**
- No new source files (fix failures in files above if found).

**Interfaces:**
- Consumes: all prior tasks.

- [ ] **Step 1: Run real reproducible build smoke**

Run: `rm -rf build/release-smoke && python scripts/build_release.py --output-dir build/release-smoke && python scripts/verify_release.py --dist build/release-smoke --expected-commit "$(git rev-parse HEAD)"`
Expected: both commands exit 0 and `build/release-smoke` contains wheel, sdist, `SHA256SUMS`, manifest. If build tooling missing locally, install `pytest` environment has `build`? Use `python -c "import build"`; report if unavailable rather than changing source.

- [ ] **Step 2: Run complete verification**

Run: `pytest && ruff check . && mypy src && git status --short`
Expected: all checks pass; only intended files tracked; no `dist/`/`build/` committed.

- [ ] **Step 3: Commit any fixes**

```bash
git add -A
git commit -m "fix: address release pipeline smoke findings"
```

Only if Step 1/2 required changes.
