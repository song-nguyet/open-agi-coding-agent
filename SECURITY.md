# Security policy

## Reporting a vulnerability

Do not open a public issue for a suspected vulnerability. Use GitHub Security Advisories for this repository or contact the maintainers privately through the GitHub profile. Include reproduction steps, affected versions, impact, and a suggested mitigation when possible.

## Security principles

- deny capabilities by default;
- isolate execution in a sandbox;
- treat model output as untrusted input;
- redact secrets from events;
- enforce workspace boundaries;
- require human approval for destructive or external side effects;
- keep an immutable audit trail where feasible.

## Scope

Security reports include prompt injection leading to policy bypass, path traversal, secret leakage, unsafe command execution, dependency vulnerabilities, and authorization flaws. A model producing an incorrect answer without a security impact is a normal reliability issue.
