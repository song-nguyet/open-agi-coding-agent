# Release process

This document describes the manual and automated gates for a release. The
repository remains pre-1.0 (`0.1.0.dev0`); running this pipeline does not by
itself complete M8 or authorize a v1.0 claim.

## Prerequisites

Maintainers must configure these once in repository and PyPI settings:

1. **Protected GitHub environment:** create an environment named `release` in
   repository settings and require reviewer approval before jobs in that
   environment can run. Restrict deployment branches/tags as appropriate.
2. **PyPI trusted publisher:** on PyPI, add a trusted publisher for
   `song-nguyet/open-agi-coding-agent`, workflow filename `release.yml`,
   environment `release`. No long-lived PyPI token is stored in the repository.
3. **Branch protection:** require review and green CI on `main`.
4. **Release tools:** install `python -m pip install -e '.[dev,release]'`.

The workflow uses GitHub OIDC for Sigstore keyless signing and PyPI trusted
publishing. It does not create tags, GitHub releases, or credentials.

## Build and verify locally

From a clean checkout of the exact candidate commit:

```bash
python scripts/build_release.py --repo . --output-dir dist
python scripts/verify_release.py --dist dist --expected-commit "$(git rev-parse HEAD)"
(cd dist && sha256sum -c SHA256SUMS)
```

`build_release.py` refuses a dirty Git worktree, builds twice with a fixed
environment (`SOURCE_DATE_EPOCH` from the commit timestamp, `TZ=UTC`,
`LC_ALL=C`, `PYTHONHASHSEED=0`), compares artifact names and SHA-256 digests,
and writes `SHA256SUMS` plus `release-manifest.json`.

Reproducibility scope: this proves the same source commit builds identically
twice in the same toolchain environment. It does not yet guarantee
bit-for-bit identical artifacts across different Python, setuptools, wheel,
or platform versions.

## Prepare an approval record

The candidate `source_commit` cannot contain an approval file that names its
own SHA. Create the approval in a later commit on the approval ref (normally
`main`):

1. Copy `docs/release/approval-template.json` to
   `docs/release/approvals/<version>.json`.
2. Set `version` and `source_commit` to the exact manifest values.
3. Fill `approved_by` and timezone-aware `approved_at`.
4. For every required gate (`lint`, `type_check`, `tests`, `cli_smoke`,
   `benchmark`, `reproducible_build`, `security_review`, `dependency_review`,
   `capability_review`), set `status` to `passed` and link evidence in
   `evidence`.
5. Record `known_risks`, `rollback_plan`, and `migration_notes`.
6. Commit the approval on `main` (or another approved ref) after the source
   commit.

The approval JSON is policy evidence checked by automation; it is not a
cryptographic proof of human identity. Human authorization comes from the
protected `release` environment reviewer and branch review process. A checked
security-review box must still correspond to real maintainer review linked in
the record.

## Dispatch the workflow

Build and sign without publishing first:

```bash
gh workflow run release.yml --ref main \
  -f source_commit=<40-character-source-sha> \
  -f approval_ref=main \
  -f publish=false
```

The `verify` job runs lint, strict type checks, tests, CLI smoke, the offline
planning benchmark, the execution grading smoke suite, reproducible double-build,
and manifest verification on the exact `source_commit`. The checkout uses full
history so the publish job can prove that the approval ref descends from that
source commit. The `sign` job signs the wheel, sdist, `SHA256SUMS`, and manifest
with Sigstore using a pinned action revision, producing `.sigstore.json` bundles.
The signing step's OIDC identity is recorded by Sigstore; publishing still
requires the protected `release` environment approval.

Inspect the `dist-signed` artifact. Verify checksums and signatures locally
where desired:

```bash
sha256sum -c SHA256SUMS
sigstore verify github \
  --bundle open_agi_coding_agent-0.1.0.dev0-py3-none-any.whl.sigstore.json \
  --repository song-nguyet/open-agi-coding-agent \
  --name Release \
  --trigger workflow_dispatch \
  --ref refs/heads/main \
  open_agi_coding_agent-0.1.0.dev0-py3-none-any.whl
```

Then dispatch publishing for the same source commit and approval:

```bash
gh workflow run release.yml --ref main \
  -f source_commit=<40-character-source-sha> \
  -f approval_ref=main \
  -f publish=true
```

The `publish` job runs only when `publish` is true, waits for `release`
environment approval, checks that the approval ref descends from
`source_commit`, verifies the approval against the manifest and exact commit,
copies only wheel/sdist into the publish directory, and uploads via
`pypa/gh-action-pypi-publish` using trusted publishing.

## Failure handling

- Any mismatch, missing/extra file, unexpected Sigstore bundle, malformed JSON,
  dirty worktree, non-reproducible build, or approval mismatch fails closed
  with a non-zero exit code.
- Never delete or replace an already-published PyPI file. Follow
  `docs/release/migration-and-rollback.md` to yank and publish a fixed patch.
