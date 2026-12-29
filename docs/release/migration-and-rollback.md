# Migration notes and rollback plan

## Compatibility and migration policy

The package is currently pre-1.0 (`0.1.0.dev0`). Public APIs may change
between minor releases, but changes should be documented and tested. The
supported interfaces and deprecation promises are maintained in
`COMPATIBILITY.md`.

Before v1.0:

- consumers should pin an exact version and review `CHANGELOG.md` before
  upgrading;
- public Python imports listed in `COMPATIBILITY.md` are the intended stable
  surface, but pre-1.0 removals may happen with release notes;
- CLI output is not a stable machine interface unless `--json` is selected;
  JSON fields should remain additive where practical;
- an approval record is required for each candidate version and exact source
  commit.

After v1.0, removals of public API require a deprecation notice in a minor
release and removal only in a later major release. Security fixes may require
immediate behavior changes and must be documented in `CHANGELOG.md` and the
security advisory where applicable.

## Release-artifact rules

- Never delete or replace files already uploaded to PyPI or an artifact
  store. Releases are immutable.
- Preserve `SHA256SUMS`, `release-manifest.json`, `.sigstore.json` bundles,
  benchmark reports, approval records, and CI logs as audit evidence.
- Every published artifact must be backed by a matching approval record in
  `docs/release/approvals/<version>.json` whose `source_commit` matches the
  signed manifest and is an ancestor of the approval ref commit.
- Do not reuse a version number after yanking or a failed publish attempt.
  Increment the version for a new candidate.

## Rollback procedure

### Before publication

If verification, signing, or approval review fails:

1. Do not run `publish=true` and do not create a release tag.
2. Fix the issue on a new commit; never amend the reviewed `source_commit`.
3. Rebuild, verify, sign, and create a new approval record for the new commit.
4. Keep the failed CI logs for diagnosis; discard only local `dist/` output.

### After publication

If a published release is broken, unsafe, or does not match its evidence:

1. **Yank the release on PyPI** (yank marks the version unavailable for new
   installs without deleting files). Do not delete or replace the files.
2. Publish a fixed patch version through the same pipeline with a new approval
   record; document the regression in `CHANGELOG.md`.
3. Revert or annotate the faulty Git tag/release notes as appropriate and
   point users to the fixed version; do not rewrite published history.
4. Preserve signed artifacts, manifests, approval records, and incident notes
   for audit. If compromise is suspected, follow `SECURITY.md`, rotate any
   affected external credentials, and publish a coordinated advisory.
5. If an API change caused user breakage, restore the previous behavior in the
   patch release or document the migration path in this file and
   `CHANGELOG.md`.

### Consumer rollback

Consumers should pin known-good versions and roll back by installing the
previous released version (for example, in a lockfile or virtual environment),
then follow the migration notes for the newer version. Because pre-1.0 APIs may
change, test upgrades against the benchmark/evaluation fixtures and the
consumer's own test suite before deploying.

## Verification after rollback

Confirm that `pip index versions open-agi-coding-agent` shows the yank/current
state, reinstall the intended version in a clean environment, verify hashes
with `SHA256SUMS`, and check the artifact signature with `sigstore verify
github` against the repository workflow identity. Record the rollback outcome
in the release issue with links to the fixed release evidence.
