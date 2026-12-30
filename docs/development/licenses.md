# Third-Party Licenses and Attribution (v0.1.0)

Fox-MedKnowledge itself is licensed under the **Apache License 2.0** (`LICENSE`).
This page summarizes the license position of the core stack so contributors and
self-hosters can see the Apache-2.0 boundary at a glance. It is a summary, not
a replacement for the full license texts shipped with each package/container.

## Upstream attribution

- **Fox** (`yourwayai/fox`, MIT License, Copyright (c) 2026 YourWay AI) — large
  parts of `apps/web/` are derived from Fox v0.2.5 (the frozen `src-tauri/`
  desktop shell and the Markdown companion UI). Full text:
  [`THIRD_PARTY_LICENSES/fox-MIT.txt`](../../THIRD_PARTY_LICENSES/fox-MIT.txt);
  see also `NOTICE`.

## Core frontend (`apps/web/`)

| Package | License |
| --- | --- |
| React, React DOM, Vite, Zustand, react-markdown, remark-gfm/math, rehype-katex/slug, KaTeX, Mermaid, Prism, Tailwind CSS, lucide-react (ISC), clsx, tailwind-merge, @tanstack/react-query | MIT (lucide-react: ISC) |
| TypeScript | Apache-2.0 |
| pdfjs-dist (PDF.js, worker bundled locally) | Apache-2.0 |
| DOMPurify | MPL-2.0 OR Apache-2.0 (used under Apache-2.0) |
| @tauri-apps/* (frozen desktop shell only; not required for the web build) | MIT OR Apache-2.0 |
| Playwright (dev/test only) | Apache-2.0 |

## Core backend (`backend/`)

| Package | License |
| --- | --- |
| FastAPI, Pydantic, pydantic-settings, SQLAlchemy, Alembic, pdfplumber, pdfminer.six, redis-py, uvicorn (BSD-3-Clause) | MIT / BSD-3-Clause |
| Celery, kombu, httpx, **RDKit**, pypdfium2 (BSD-3-Clause / Apache-2.0; bundles PDFium under BSD-3-Clause) | BSD-3-Clause / Apache-2.0 |
| python-multipart, boto3/botocore, qdrant-client, packaging (Apache-2.0 OR BSD-2-Clause) | Apache-2.0 |
| cryptography | Apache-2.0 OR BSD-3-Clause |
| Pillow | MIT-CMU / HPND |
| psycopg (PostgreSQL driver) | LGPL-3.0 (used as an unmodified library dependency) |
| pytest, pytest-asyncio, ruff (dev/test only) | MIT / Apache-2.0 |

`PyMuPDF` (AGPL-3.0) is **not** used or distributed; see
[ADR-0003](../decisions/ADR-0003-pdf-parsing-license.md).

## Container images in the default Compose stack

| Service | Image (v0.1.0 compose) | License note |
| --- | --- | --- |
| PostgreSQL | `postgres:16-alpine` | PostgreSQL License |
| Redis | `redis:7-alpine` | Verify the exact 7.x tag: Redis 7.2 and earlier are BSD-3-Clause; Redis 7.4+ uses RSALv2/SSPLv1. Pin a digest in production and choose a version that fits your redistribution policy. |
| Qdrant | `qdrant/qdrant:v1.12.5` | Apache-2.0 |
| Web reverse proxy | `nginx:1.27-alpine` | BSD-2-Clause |
| Web build/runtime | `node:22-alpine` (build), `python:3.12-slim` (backend) | MIT / PSF-2.0 |
| Object storage | `pgsty/silo:RELEASE.2026-12-26T00-00-00Z` | **AGPL-3.0** — see below |

### `pgsty/silo` note

Upstream MinIO deleted its community Docker Hub/Quay images in 2026, so the
Compose stack uses **Silo** (`pgsty/silo`), a community-maintained fork of the
open-source MinIO server by Pigsty. Silo preserves the S3 API, `MINIO_*`
environment variables and `.minio.sys` on-disk format, but is **not affiliated
with or endorsed by MinIO, Inc.** Silo is licensed under **AGPL-3.0** and runs
as a separate container service; Fox-MedKnowledge communicates with it only
over the standard S3 protocol via boto3. The compose file pins the image tag
`RELEASE.2026-12-26T00-00-00Z` (multi-arch digest
`sha256:4689ceceda2aa0fd266c3c25036442a5c3af47abff78598a29c6df567c0942b8`);
production deployments are encouraged to pin that digest.

**Storage is not tied to Silo.** Fox-MedKnowledge uses generic S3-compatible
storage (`S3_ENDPOINT`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`,
`S3_REGION`) and also supports `STORAGE_BACKEND=local` with a shared volume.
Operators can substitute AWS S3, Cloudflare R2, Ceph RGW, Garage, SeaweedFS or
another S3-compatible service without changing application code.

## Optional OCR / OCSR engines (not bundled)

- **DECIMER** (`ocsr-decimer` extra, pinned `decimer==3.0.0`): package code MIT;
  DECIMER 3 default weights MIT; DECIMER 2 weights CC BY 4.0; `v3-nc` weights
  CC BY-NC-SA 4.0 (non-commercial, not enabled by default). See
  [ADR-0004](../decisions/ADR-0004-optional-ocsr-engines.md).
- **MolScribe** (`ocsr-molscribe` extra, pinned to git commit
  `7296a30413eb55436702011efdff78131f66d162`): code MIT; HuggingFace weights MIT.
  See ADR-0004 for weight licenses, CPU/GPU notes and supply-chain caveats.
- **OCR** (PaddleOCR placeholder, disabled by default) is not installed in the
  core image; evaluate its license and model weights separately before enabling.

No model weights are committed to this repository or baked into the core images.

## Audits

Dependency audit results (npm production audit, pip-audit, Pillow CVE status)
are recorded in [`SECURITY.md`](../../SECURITY.md#dependency-audit-2026-12-30).
