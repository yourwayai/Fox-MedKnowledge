<p align="center">
  <img src="docs/assets/fox-medknowledge-banner.png" alt="Fox-MedKnowledge — AI Learning Workspace for Life Sciences" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/fox-medknowledge-logo.png" alt="Fox-MedKnowledge logo" width="112" />
</p>

<h1 align="center">Fox-MedKnowledge</h1>

<p align="center"><strong>An open-source, self-hosted AI learning workspace for pharmacy, medicine, chemistry, and life sciences.</strong></p>

<p align="center">
  <strong>English</strong> | <a href="README.zh-CN.md">简体中文</a>
</p>

<p align="center">
  <a href="https://github.com/yourwayai/Fox-MedKnowledge/actions/workflows/ci.yml"><img src="https://github.com/yourwayai/Fox-MedKnowledge/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/yourwayai/Fox-MedKnowledge/releases/tag/v0.2.1"><img src="https://img.shields.io/badge/version-v0.2.1-orange.svg" alt="Version" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue.svg" alt="License: Apache 2.0" /></a>
</p>

<p align="center"><em>Learn from scientific documents. Understand molecular structures. Connect life-science knowledge.</em></p>

---

Fox-MedKnowledge is built on top of [`yourwayai/fox`](https://github.com/yourwayai/fox) (MIT License), combining Fox's distraction-free split-pane AI reading experience with a self-hosted Python backend for PDF parsing (pdfplumber + pypdfium2), retrieval-augmented Q&A with page citations, and chemical structure recognition (optional OCSR + RDKit).

> **Educational Use Only:** Fox-MedKnowledge is **not** a clinical decision support system and does **not** provide diagnosis, prescribing, or treatment recommendations. Always verify critical information against primary literature and authoritative guidelines.

## Screenshots (captured from the real Docker Compose stack)

| Document library | PDF reader + cited Q&A (bbox highlight) | Structure review drawer |
| --- | --- | --- |
| ![Document library](docs/assets/screenshots/01-document-library.png) | ![PDF reader with citation highlight](docs/assets/screenshots/02-pdf-reader-citation.png) | ![Structure review drawer](docs/assets/screenshots/03-structure-review.png) |

The screenshots are produced by the manual `Screenshots (real Compose stack)` workflow, which starts the full 8-service stack with a deterministic mock OpenAI-compatible provider, uploads a synthetic PDF through the real UI, asks a RAG question and opens the chemistry drawer.

## Core Features (v0.2.1)

- **Self-hosted full stack**: one `docker compose up -d --build` starts Nginx + Web, FastAPI API, Celery worker, PostgreSQL 16, Redis 7, Qdrant, and S3-compatible object storage (MinIO-compatible `pgsty/silo`), verified end-to-end by the CI `compose-smoke` job.
- **PDF workspace**: streaming upload with size/MIME/magic validation, asynchronous parsing with progress and cancellation, lazy-loaded PDF.js reader with locally bundled worker, selectable text layer, page/zoom controls, parsed-block sidebar and toggleable `bbox` overlay (ADR-0002).
- **Unified provider settings**: backend-stored Chat and Embedding providers (`openai-compatible`), Fernet-encrypted API keys (masked hints only, never returned or logged), connection tests and embedding rebuild.
- **Document-grounded RAG Q&A**: deterministic chunking, Qdrant indexing scoped by user/document/model+dimension, SSE streaming (`message_start`, `citation`, `token`, `message_end`, `error`), answer level (`beginner`/`undergraduate`/`graduate`/`expert`), page scope (full document / current page / custom pages), clickable citations that jump the PDF reader to the cited page and highlight its `bbox`, prompt-injection boundaries and no-evidence fallback.
- **Chemistry loop**: heuristic chemical candidate detection (no heavy ML in the core image), RDKit validation (canonical/isomeric SMILES, InChI/InChIKey, formula, molecular weight, validation layers) and pure-SVG 2D rendering; structure pins + verification drawer with provenance labels (`Machine recognition (OCSR)` / `RDKit computed` / `User corrected`), manual SMILES correction with immutable `raw_smiles` + revision history, quick SMILES check, and “Ask AI” hand-off.
- **Optional OCSR**: DECIMER 3.0.0 (ONNX CPU, MIT code/weights) and MolScribe (PyTorch, MIT code/weights) live in optional extras and are disabled by default; an optional `ocsr-decimer` Compose profile runs DECIMER as an internal HTTP sidecar (start it with `docker compose --profile ocsr-decimer up -d --build` **and** set both `OCSR_ENGINE=http` and `OCSR_SIDECAR_URL=http://ocsr-decimer:8000` in `.env` — starting the container alone does not enable OCSR; 3–4 GB RAM, weights download on first use into the `ocsr_models` volume; the profile also runs a one-shot warmup service and `/health` reports `model_loaded`) so the default images stay ML-free. Failures, timeouts and low confidence degrade to `needs_review` and never break PDF parsing; post-OCSR sanity checks (unexpected metals, wildcard `*`, radicals, high charge, long SMILES) surface as structured findings in the structure drawer (ADR-0004).
- **Study notes**: save Q&A answers (with citations/limitations) as Markdown notes; a lazy Study Notes modal lists, searches, edits (title + Markdown body via PATCH), deletes and opens them in the Markdown reader; export all notes (or one document's notes) as a Markdown bundle or an Anki-importable TSV (`front<TAB>back<TAB>tags` with HTML line breaks; in Anki use File → Import, keep the field separator as **Tab**, and tick **Allow HTML in fields** so `<br>` line breaks render).
- **Bilingual UI**: complete Chinese/English interface with a persistent non-clinical disclaimer; local single-user mode with `user_id` ownership on every resource.
- **Quality gates**: Web tests/build, backend lint + PostgreSQL migration/upgrade/downgrade + pytest, Docker image Linux dependency check, and real Compose smoke — all in CI.

## Architecture

```text
Web App (apps/web: Vite + React 18 + TS + Tailwind + Zustand, derived from yourwayai/fox)
       │  REST / SSE (via Nginx same-origin /api/ proxy)
       ▼
API (backend: FastAPI)
       ├── PostgreSQL       (metadata, documents, citations, structures, jobs, notes)
       ├── Redis            (Celery broker & task queue)
       ├── S3-compatible    (Silo/MinIO or any S3 provider: PDFs, previews, crops)
       ├── Qdrant           (document embeddings)
       └── Worker           (Celery: PDF parse, candidate detection, RDKit, indexing)
```

## Quick Start

```bash
git clone https://github.com/yourwayai/Fox-MedKnowledge.git
cd Fox-MedKnowledge
cp .env.example .env
# Edit .env: replace placeholder passwords and set a valid Fernet APP_ENCRYPTION_KEY
# For production set APP_ENV=production (startup fails fast on placeholder secrets)

docker compose up -d --build
```

- Web: <http://localhost:3000>
- API docs (live): <http://localhost:8000/docs> · static schema: [`docs/api/openapi.json`](docs/api/openapi.json)
- Health: <http://localhost:8000/health>

The default Compose stack is verified by CI (`compose-smoke`): health/system info, `.mjs` MIME, upload → worker parse → blocks/assets/structures, RDKit SVG headers, manual correction, reparse carry-over, HTTP Range 206 and delete cleanup.

## Documentation

- Production deployment guide (TLS, ports, resource limits, backups, storage options): [docs/development/production-deployment.md](docs/development/production-deployment.md)
- API index & static OpenAPI schema: [docs/api/README.md](docs/api/README.md)
- Third-party licenses & attribution: [docs/development/licenses.md](docs/development/licenses.md)
- Architecture decisions: [ADR-0001](docs/decisions/ADR-0001-architecture.md) · [ADR-0002](docs/decisions/ADR-0002-bbox-coordinate-system.md) · [ADR-0003](docs/decisions/ADR-0003-pdf-parsing-license.md) · [ADR-0004](docs/decisions/ADR-0004-optional-ocsr-engines.md)
- Engineering plan & TODO: [docs/architecture/medknowledge-ai-engineering-plan.md](docs/architecture/medknowledge-ai-engineering-plan.md) · [docs/TODO.md](docs/TODO.md)
- Security & audits: [SECURITY.md](SECURITY.md) · Contributing: [CONTRIBUTING.md](CONTRIBUTING.md)
- Open-access literature baseline (v0.2.0 planning): [docs/evaluation/README.md](docs/evaluation/README.md)

## Known Limitations (v0.2.1)

- Single-user local mode only (`AUTH_MODE=local_single_user`); multi-user `accounts` mode requires the SSRF and account controls listed in `SECURITY.md`.
- OCR is a disabled placeholder: scanned PDFs without a text layer are not OCR'd; the reader shows an explicit notice and still provides page previews/structure candidates.
- Real OCSR engines are optional and disabled by default; the core image supports manual SMILES entry/correction + RDKit. DECIMER 3.0.0 CPU benchmark is recorded in ADR-0004; MolScribe weight benchmarking is pending.
- Notes support list/search/edit (title + Markdown body)/delete, opening in the Markdown reader, and Markdown / Anki TSV export; notes have no tags field yet (Anki tags are `fox-medknowledge` + `doc-<id>`).
- Complex reaction schemes, Markush/R-group, polymers, salts/mixtures and stereo-uncertain structures are outside the v0.1 accuracy promise; RDKit parsing success does not guarantee agreement with the source figure.
- Real Compose screenshots use a deterministic mock provider sidecar; no external model service is called.

## License & Attribution

Licensed under the [Apache License 2.0](LICENSE). Portions of `apps/web/` are derived from [yourwayai/fox](https://github.com/yourwayai/fox) (MIT License; see [NOTICE](NOTICE) and [THIRD_PARTY_LICENSES/fox-MIT.txt](THIRD_PARTY_LICENSES/fox-MIT.txt)).

Core PDF/chemistry dependencies (pdfplumber, pypdfium2, pdfminer.six, Pillow, RDKit) are Apache-2.0 compatible (ADR-0003); `pdfjs-dist` is bundled locally with its worker (Apache-2.0, no CDN). Optional OCSR engines (DECIMER/MolScribe) are not bundled and remain disabled until enabled explicitly (ADR-0004). The default Compose object-storage container `pgsty/silo` is a separate AGPL-3.0 service and is replaceable by any S3-compatible storage or `STORAGE_BACKEND=local`; see [docs/development/licenses.md](docs/development/licenses.md).
