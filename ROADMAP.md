# Roadmap

## North star

A generalist software agent that can solve unfamiliar engineering tasks through bounded planning, tool use, memory, and independent verification.

## Milestones

- [x] **M0 — Project foundation:** public documentation, governance, safety baseline, CI.
- [ ] **M1 — Agent runtime:** bounded loop, model adapter, tool registry, tracing.
- [ ] **M2 — Coding Agent v0.1:** repository analysis, patching, tests, retry, verifier.
- [ ] **M3 — Evaluation and safety:** benchmark suite, replay, red-team, cost tracking.
- [ ] **M4 — Memory and skills:** repository memory, provenance, reusable workflows.
- [ ] **M5 — Multi-agent workflows:** architect, coder, tester, reviewer with measured benefit.
- [ ] **M6 — GitHub automation:** issue-to-draft-PR flow with human approval gates.
- [ ] **M7 — Research platform:** routing, curated trajectories, controlled learning experiments.
- [ ] **M8 — v1.0:** stable API, robust security review, public benchmark and governance.

## First 90 days

### Days 1–30 — Runtime

- define `AgentState`, `Task`, `ToolCall`, and event schemas;
- add model-provider abstraction;
- implement safe CLI and dry-run planner;
- add workspace path policy and tool registry;
- add Docker sandbox design and initial tests.

### Days 31–60 — Coding MVP

- implement planner/executor/verifier interfaces;
- add repository search, patch, test, lint, and diff tools;
- add checkpoints and bounded retries;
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
