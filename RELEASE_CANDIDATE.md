# Release candidate evidence

## Current candidate

This repository remains `0.1.0.dev0`. The following checks are automated evidence for the next release candidate:

- supported Python CI: 3.11, 3.12, 3.13;
- `ruff check .`;
- `mypy src`;
- offline pytest suite;
- CLI help/version/plan/run/draft-preview smoke checks;
- `--help` smoke checks for repository index, trajectory mining, verified task, fix pipeline, improvement cycle, and execution eval scripts;
- gated 50-task planning-smoke benchmark (`--fail-on-failure`) with an uploaded schema-versioned report;
- execution grading smoke suite: reference patches, baseline checks, and hidden tests on Docker in CI;
- draft transport contract tests;
- security regression tests;
- reproducible double-build with `scripts/build_release.py`, deterministic
  `SHA256SUMS` and `release-manifest.json`;
- manifest/approval verification with `scripts/verify_release.py`;
- Sigstore keyless signing and protected-environment PyPI trusted-publishing
  workflow requiring a matching approval record for the exact source commit;
- release process, migration/rollback notes, and approval template under
  `docs/release/`.

## Not yet a v1.0 claim

The benchmark is a planning-smoke suite over synthetic metadata. It does not prove implementation success, coding ability, or AGI. The security checklist still requires human review, dependency/build review, and recorded known risks before a v1.0 release. The release pipeline verifies evidence shape and artifact integrity; an approval JSON file is policy evidence, not a substitute for maintainer review or a cryptographic identity proof.

## Release procedure

1. Run all CI checks on the exact commit.
2. Run `scripts/run_benchmark.py --no-timing --fail-on-failure` and archive the report.
3. Complete `SECURITY_REVIEW_CHECKLIST.md` with linked evidence.
4. Review `CHANGELOG.md`, migration notes, and rollback steps.
5. Obtain maintainer approval.
6. Tag and publish only after all gates pass.
