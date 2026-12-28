# Threat model

## Assets

- source code and repository secrets;
- user data and task history;
- Git credentials and provider tokens;
- host filesystem and network;
- integrity of generated patches and evaluation results.

## Threats

| Threat | Default mitigation |
|---|---|
| Prompt injection in repository content | Treat files as untrusted; separate instructions from data; verify tool arguments |
| Secret exfiltration | No secret tool; environment filtering; event redaction; network deny by default |
| Path traversal | Resolve paths and require they remain under an approved workspace |
| Destructive shell command | Shell disabled by default; allowlist plus approval gate |
| Infinite agent loop | Step, timeout, token, and cost budgets |
| Hallucinated successful change | Independent tests, verifier, and diff inspection |
| Supply-chain compromise | Pin dependencies where practical; CI scanning; review actions |
| Unauthorized GitHub action | Draft-only workflow; explicit token scopes; human merge approval |

## Trust boundaries

1. User/API to agent runtime.
2. Model output to tool registry.
3. Tool registry to host/sandbox.
4. Sandbox to repository and network.
5. Trajectory data to memory/evaluation.

Every boundary must validate schemas, permissions, and provenance. The model is never a trusted policy decision-maker.
