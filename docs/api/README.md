# Fox-MedKnowledge API Reference (v0.2.0)

The static OpenAPI 3.1 schema in this directory is generated from the FastAPI
application and is intended for offline reference by contributors and
self-hosted integrators:

- [`openapi.json`](openapi.json) — full machine-readable schema (32 paths).

Regenerate after API changes:

```bash
cd backend
python scripts/export_openapi.py
```

Interactive docs are also served by a running backend at `/docs` (Swagger UI)
and `/redoc`.

## Base URL and authentication

- Base path: `/api/v1` (health check: `GET /health`).
- In the default self-hosted mode (`AUTH_MODE=local_single_user`) there is no
  login flow: all requests are scoped to the seeded local user
  `00000000-0000-0000-0000-000000000001`. Ownership checks still apply to every
  document/job/chat/structure/note/provider query.
- `AUTH_MODE=accounts` is reserved and not supported yet (see `SECURITY.md` for
  the required SSRF/account controls).

## Endpoint groups

| Group | Paths | Notes |
| --- | --- | --- |
| System | `GET /health`, `GET /api/v1/system/info`, `GET /api/v1/system/providers` | `system/info` reports `capabilities.pdf_parsing`, `rag_chat`, `chemistry`, `ocsr`, `ocsr_available` |
| Providers | `/api/v1/settings/providers*`, `POST /api/v1/settings/embeddings/rebuild` | API keys are Fernet-encrypted server-side and returned only as masked hints; `POST /{id}/test` performs a live connection test |
| Documents | `/api/v1/documents*` | Upload is `multipart/form-data` (`file`); `GET /{id}/file` supports HTTP `Range` (200/206/416); page/asset images are proxied through the API |
| Jobs | `GET /api/v1/jobs/{id}`, `POST /api/v1/jobs/{id}/cancel` | Celery parse/index job progress (`queued/running/succeeded/failed/cancelled`) |
| Structures | `/api/v1/documents/{id}/structures`, `/api/v1/structures*` | Responses include `warnings` and structured `sanity_findings` (`code`/`severity`/`message`); `GET /{id}/image` returns RDKit SVG with `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline'` |
| Chat / RAG | `/api/v1/chat/sessions*`, `/api/v1/chat/markdown/stream` | See SSE notes below |
| Notes | `/api/v1/notes*` | Markdown notes CRUD saved from Q&A answers; `GET /api/v1/notes/export?format=markdown\|anki[&document_id=]` and `GET /api/v1/notes/{id}/export?format=markdown\|anki` return downloadable Markdown or Anki TSV (`front<TAB>back<TAB>tags`) |

## Streaming (SSE) endpoints

Both endpoints return `text/event-stream` with `Cache-Control: no-cache`,
`Connection: keep-alive`, and `X-Accel-Buffering: no` (Nginx buffering is
disabled in `infra/nginx/default.conf`).

1. **`POST /api/v1/chat/sessions/{session_id}/stream`** — document-grounded RAG
   answer. Request body: `ChatQuestionRequest`
   (`question`, optional `document_id`, `page_scope` list of page numbers,
   `language`: `auto|zh|en`, `answer_level`:
   `beginner|undergraduate|graduate|expert`). SSE events:
   - `message_start` — `{session_id, message_id, user_message_id, model}`
   - `citation` — `{index, document_id, page_number, block_id, quote, bbox, relevance_score}`
   - `token` — `{delta}`
   - `message_end` — `{message_id, answer, citations, limitations, model, incomplete}`
   - `error` — `{code, message}` (safe message; never contains API keys)

   Disconnecting or cancelling closes the upstream provider stream and
   persists the partial answer with `token_usage.incomplete = true`.
   If retrieval finds no evidence, the backend returns a localized fallback
   answer without calling the model.

2. **`POST /api/v1/chat/markdown/stream`** — thin non-RAG stream for classic
   Markdown mode (no session persistence, no document ingestion). Request body:
   `{messages: [{role, content}]}` with limits: max 40 messages, max 60,000
   chars total, max 60,000 chars per message, optional `system` message only as
   the first message (≤16,000 chars). The server appends the same
   `SECURITY_BOUNDARY` instruction used by RAG mode. SSE events:
   `start`, `token`, `done`, `error`.

## Optional capability dependencies

- **PDF parsing** (`pdfplumber` + `pypdfium2` + `Pillow`) is core.
- **RDKit** is a core dependency: SMILES validation, descriptors, InChI/InChIKey
  and pure-SVG 2D rendering (`MolDraw2DSVG`).
- **RAG** requires `qdrant-client` (core dependency) plus a configured Chat and
  Embedding provider. `capabilities.rag_chat` is computed dynamically.
- **OCSR** engines (DECIMER / MolScribe) are **not** installed in the core image
  and are disabled by default (`OCSR_ENGINE=disabled`, `capabilities.ocsr_available=false`).
  Manual SMILES entry/correction and RDKit validation remain fully available;
  see [ADR-0004](../decisions/ADR-0004-optional-ocsr-engines.md).
- **OCR** (`OCR_ENGINE=disabled` by default) is a placeholder capability for
  scanned PDFs in v0.1.1.
