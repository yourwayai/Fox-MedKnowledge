# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in **Fox-MedKnowledge**, please do **not** open a public GitHub issue with exploit details.

Instead, report it privately via GitHub Security Advisories on the repository:
`https://github.com/yourwayai/Fox-MedKnowledge/security/advisories/new`

Please include:
- A clear description of the issue and affected component (`apps/web`, `backend`, `infra`, etc.)
- Steps to reproduce or a minimal proof of concept
- Potential impact (e.g., API key exposure, cross-user data access, malicious PDF parsing, prompt injection)

## Core Security Assumptions

- **PDFs are untrusted input.** File size, page count, MIME/magic-byte signature, and worker timeouts must be enforced.
- **Prompt injection defense.** Document text is untrusted evidence and must never override system instructions or trigger privileged actions.
- **Secrets management.** API keys must be encrypted at rest in backend storage (using a deployment-provided Fernet key) and never returned in API responses or written to logs.
- **Data isolation.** Every database query, storage key, and vector payload is scoped to `user_id`.
- **Self-hosted privacy.** When an external LLM or embedding provider is configured, relevant document content is sent to that provider. This must remain explicit in the UI.
- **Chemical structure honesty.** Successful SMILES parsing via RDKit does not prove chemical identity or stereochemical correctness. Always keep raw OCSR output separate from user corrections.
