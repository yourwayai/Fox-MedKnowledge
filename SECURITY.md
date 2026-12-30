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


## Provider URL and SSRF Policy

- Provider base URLs are validated before any request: credentials in URLs are
  rejected, remote providers must use HTTPS, and plain HTTP is allowed only for
  loopback hosts (`localhost`, `127.0.0.1`, `::1`) for local inference servers.
- Error messages and logs never include API keys; the frontend only ever
  receives a masked hint.
- **Future `accounts` (multi-user) mode:** because users could then supply
  arbitrary base URLs, the backend must add server-side SSRF protections before
  enabling that mode: resolve hostnames and block private, loopback, link-local
  and cloud metadata ranges (unless an explicit operator allow-list permits a
  local inference server), re-check after DNS resolution to prevent rebinding,
  disable or re-validate redirects, and route outbound model calls through a
  controlled egress path with timeouts. Until those controls exist,
  `AUTH_MODE=accounts` is not supported.


## Dependency Audit (2026-12-30)

- **Frontend production dependencies (`npm audit --omit=dev`)**: 0 vulnerabilities.
- **Backend (`pip-audit` against the backend venv)**:
  - `cryptography` 44.0.3 had advisories fixed in 46.0.5/46.0.6/48.0.1/49.0.0/50.0.0; dependency constraint raised to `cryptography>=50.0.0,<52.0.0` (tested with 51.0.1).
  - `pytest` 8.4.2 advisory fixed in 9.0.3; dev constraint raised to `pytest>=9.0.3,<10.0.0` (tested with 9.2.0).
  - `pillow` 13.0.0: `CVE-2026-137940` (ImageMath integer divide/modulo crash on crafted mode-I TIFF with a `-1` operand) has **no fixed release** at the audit date. Fox-MedKnowledge does not call `ImageMath`; images are decoded with `Image.open` for PDF crop/preview generation. Track upstream for a patched Pillow and upgrade when available.
- **Pillow re-check for v0.1.1 / v0.2.0 (2026-12-30)**: PyPI latest is still 13.0.0 and `CVE-2026-137940` has no fixed release; the code path (`ImageMath` integer divide/modulo) remains unused. Re-run `pip-audit` and upgrade as soon as upstream ships a fix.
- **Pillow re-check for v0.2.1 (2026-12-30)**: PyPI latest is still 13.0.0 (no newer release) and `CVE-2026-137940` remains unfixed; `ImageMath` is still unused. The optional `ocsr-decimer` sidecar image pins the same Pillow line via the core dependency, so the advisory stays tracked for both images; upgrade and re-run `pip-audit` once upstream publishes a fix.
- **Optional OCSR sidecar (`ocsr-decimer` profile, v0.2.0)**: the sidecar is internal-only (no published ports), accepts JSON base64 crops up to 8 MB, supports an optional shared `X-OCSR-Token` header, and has no docs/OpenAPI routes; it holds no user data or secrets beyond the optional token env var. The default `api`/`worker` images install no ML stack and remain the only services exposed through Nginx.
- **GitHub Actions**: root CI workflows upgraded to Node 24-capable action releases (`actions/checkout@v7`, `actions/setup-node@v7`, `actions/setup-python@v7`, `docker/setup-buildx-action@v4`, `docker/build-push-action@v7`) to remove the Node 20 deprecation warnings. Legacy Tauri workflows under `apps/web/.github/workflows/` remain SHA-pinned and frozen with `src-tauri/`.
