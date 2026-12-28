# ADR 0001: Safe defaults

- Status: accepted
- Date: 2026-12-28

## Decision

The initial public scaffold is offline, planning-only, and default-deny for writes, shell, and network access.

## Rationale

A coding agent processes untrusted repository content and model output. Establishing evaluation, workspace boundaries, explicit permissions, and deterministic dry-run behavior before privileged execution reduces the chance that early contributors accidentally ship an unsafe default.

## Consequences

The first release cannot autonomously edit code. That capability will be introduced behind a policy and sandbox implementation with approval and regression tests.
