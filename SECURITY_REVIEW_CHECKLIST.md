# Security review checklist

This checklist is a gate for maintainers, not a claim that review is complete.
Automated release verification (`scripts/verify_release.py`) checks that a
matching approval record lists the required gates with evidence and that built
artifacts match their manifest/checksums; it does not perform or complete the
human review below. See `docs/release/process.md` for the release procedure.

## Capability boundaries

- [ ] Every tool has an explicit capability and default-deny policy.
- [ ] Workspace paths reject traversal, symlinks, and out-of-root resolution.
- [ ] Shell uses argv arrays, an executable allowlist, output limits, process timeout, and process-group cleanup.
- [ ] Network operations require explicit policy and operator approval.
- [ ] GitHub draft creation is bound to the exact approved fingerprint and cannot push, merge, or mark ready.

## Untrusted data

- [ ] Repository files, issue bodies, skill text, model output, and role output are treated as data.
- [ ] Prompt-injection fixtures are present and fail closed.
- [ ] Logs and reports exclude credentials, raw prompts, private paths, and raw tool output.
- [ ] Memory records require provenance and explicit approval.

## Reliability and release

- [ ] Budgets cover steps, output, tokens/cost where applicable, and wall-clock time.
- [ ] Failure of one evaluation case does not abort the suite.
- [ ] Benchmark reports include failures and use a versioned schema.
- [ ] CI passes lint, type checks, tests, CLI smoke tests, and benchmark smoke tests.
- [ ] Build artifacts are reproducible or checksummed (double-build,
      checksums, manifest, and Sigstore signing via the release workflow).
- [ ] A maintainer records known risks, rollback steps, and approval before release.

A checked box must link to evidence in a review issue or release report. Passing automated tests alone is not sufficient for v1.0.
