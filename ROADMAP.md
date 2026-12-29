# Roadmap

## North star

A generalist software agent that can solve unfamiliar engineering tasks through bounded planning, tool use, memory, and independent verification.

## Milestones

- [x] **M0 — Project foundation:** public documentation, governance, safety baseline, CI.
- [x] **M1 — Agent runtime foundation:** bounded loop, deterministic provider, budgets, cancellation, registry, tracing.
- [x] **M2 — Coding Agent safety MVP:** workspace file controls, allowlisted command verifier, atomic writes, CLI run mode.
- [x] **M3 — Evaluation and safety foundation:** offline benchmark tasks, replay runner, red-team regression tests, secret redaction.
- [x] **M4 — Memory and skills foundation:** approved/provenance-aware local memory and declarative skill manifests.
- [x] **M5 — Multi-agent harness:** bounded sequential role workflow and comparison metrics; benefit still requires benchmark evidence.
- [x] **M6 — GitHub draft workflow foundation:** offline issue-to-draft preview and approval-bound injected transport; no push/merge/ready operation.
- [x] **M7 — Research harness:** deterministic strategy routing and privacy-minimized experiment exports; no automatic training or policy updates.
- [ ] **M8 — v1.0 release gate:** compatibility policy documented and release pipeline automation/docs landed (reproducible double-build, checksums, Sigstore signing, approval-bound publish); stable API, human security review, benchmark evidence, and recorded maintainer approval still required.

## First 90 days

### Days 1–30 — Runtime

- define `AgentState`, `Task`, `ToolCall`, and event schemas;
- add model-provider abstraction;
- implement safe CLI and dry-run planner;
- add workspace path policy and tool registry;
- add Docker sandbox design and initial tests.

### Days 31–60 — Coding MVP

- implement planner/executor/verifier interfaces;
- add repository search, patch, test, lint, and diff tools; (search/replace/patch tools landed)
- add checkpoints and bounded retries; (checkpoint + VerifiedCodingRunner landed)
- create 50 benchmark tasks and regression runner;
- publish the first technical report.

### Days 61–90 — Public v0.1

- add repository memory v1 and trace viewer;
- run prompt-injection and unsafe-command tests;
- document provider integrations;
- publish a demo and failure report;
- tag `v0.1.0` when the safety and evaluation gates pass.

## Non-goals for the first 90 days

- training a foundation model;
- unrestricted shell or network access;
- autonomous merge/deploy;
- unreviewed self-modification;
- claiming AGI from a single benchmark or demo.
