# ADR-0001: Architecture & Frontend Base

- **Status:** Accepted
- **Date:** 2026-12-26

## Context

Fox-MedKnowledge aims to provide an open-source, self-hosted AI learning workspace for pharmacy, medicine, chemistry, and life sciences students (Web-first, bilingual zh/en, Apache License 2.0, non-clinical decision support).

The initial engineering plan proposed Next.js for the frontend. Meanwhile, [`yourwayai/fox`](https://github.com/yourwayai/fox) (MIT License, v0.2.5) already provides a mature split-pane AI reading workspace built on Vite + React 18 + TypeScript + Tailwind CSS + Zustand, with strong security boundaries (image beacon gate, domain confirmation, Mermaid sanitization, prompt budget preview, i18n dictionary, and automated tests).

## Decision

1. **Reuse Fox's Vite + React 18 frontend in `apps/web/`** instead of rewriting it in Next.js. Because Fox-MedKnowledge is a self-hosted workspace rather than an SSR/SEO site, Nginx serves the static bundle and reverse-proxies `/api/` to FastAPI on the same origin.
2. **Modular monolith + async worker in `backend/`**: FastAPI handles REST/SSE APIs, Celery + Redis handles long-running PDF parsing / OCR / OCSR / embedding tasks, PostgreSQL stores metadata, Qdrant stores embeddings, and MinIO stores uploaded PDFs and derived images.
3. **Preserve `apps/web/src-tauri/` as frozen optional desktop scaffolding** for v0.1.0 so upstream tests stay intact and future desktop packaging remains possible.
4. **License compliance**: Fox-MedKnowledge is licensed under Apache License 2.0, retaining upstream MIT attribution in `NOTICE` and `THIRD_PARTY_LICENSES/fox-MIT.txt`. Third-party ML/OCSR models and weights are never bundled blindly and remain isolated behind adapter protocols.

## Consequences

- Faster Sprint 0/1 ramp-up with Fox's proven UX and security utilities preserved.
- Clear separation between frontend presentation and Python scientific/cheminformatics processing.
- Requires keeping `NOTICE` and upstream MIT copyright notices intact when redistributing.
