/**
 * Same-origin API client for the Fox-MedKnowledge FastAPI backend.
 *
 * All requests go to `/api/v1/...`; in development Vite proxies `/api` to
 * http://localhost:8000, and in production Nginx serves the SPA and API from
 * the same origin, so no absolute URL or CORS configuration is needed.
 */

import type {
  AssetInfo,
  ChatAnswerInfo,
  ChatQuestionInput,
  ChatSessionDetail,
  ChatSessionInfo,
  CitationInfo,
  BlockInfo,
  BlockListResponse,
  DocumentInfo,
  DocumentListResponse,
  DocumentUploadResponse,
  JobInfo,
  MarkdownChatMessage,
  NoteCreateInput,
  NoteExportFile,
  NoteInfo,
  NoteListResponse,
  NoteUpdateInput,
  PageInfo,
  ProviderConfigCreateInput,
  ProviderConfigInfo,
  ProviderConfigUpdateInput,
  ProviderTestResult,
  StructureCorrectionInput,
  StructureInfo,
  StructureListResponse,
  StructureParseResult,
  SystemInfo,
  EmbeddingRebuildResult,
} from './types';

export const API_BASE = '/api/v1';

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

export async function apiErrorFromResponse(response: Response): Promise<ApiError> {
  let detail = `Request failed with status ${response.status}.`;
  try {
    const body: unknown = await response.json();
    if (body && typeof body === 'object' && typeof (body as { detail?: unknown }).detail === 'string') {
      detail = (body as { detail: string }).detail;
    }
  } catch {
    // Non-JSON error body: keep the generic message.
  }
  return new ApiError(response.status, detail);
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, init);
  } catch {
    throw new ApiError(0, 'Unable to reach the backend service.');
  }
  if (!response.ok) {
    throw await apiErrorFromResponse(response);
  }
  if (response.status === 204) {
    return undefined as T;
  }
  return (await response.json()) as T;
}

export interface ListDocumentsParams {
  limit?: number;
  offset?: number;
  status?: string;
  signal?: AbortSignal;
}

export function listDocuments(params: ListDocumentsParams = {}): Promise<DocumentListResponse> {
  const query = new URLSearchParams();
  if (params.limit !== undefined) query.set('limit', String(params.limit));
  if (params.offset !== undefined) query.set('offset', String(params.offset));
  if (params.status) query.set('status', params.status);
  const suffix = query.toString() ? `?${query.toString()}` : '';
  return request<DocumentListResponse>(`/documents${suffix}`, { signal: params.signal });
}

export function uploadDocument(
  file: File | Blob,
  filename?: string,
  signal?: AbortSignal
): Promise<DocumentUploadResponse> {
  const form = new FormData();
  const name = filename ?? (typeof File !== 'undefined' && file instanceof File ? file.name : 'document.pdf');
  form.append('file', file, name);
  // Do not set Content-Type manually: the browser adds the multipart boundary.
  return request<DocumentUploadResponse>('/documents', { method: 'POST', body: form, signal });
}

export function getDocument(documentId: string, signal?: AbortSignal): Promise<DocumentInfo> {
  return request<DocumentInfo>(`/documents/${encodeURIComponent(documentId)}`, { signal });
}

export function deleteDocument(documentId: string): Promise<void> {
  return request<void>(`/documents/${encodeURIComponent(documentId)}`, { method: 'DELETE' });
}

export function reprocessDocument(documentId: string): Promise<JobInfo> {
  return request<JobInfo>(`/documents/${encodeURIComponent(documentId)}/reprocess`, {
    method: 'POST',
  });
}

export function getJob(jobId: string, signal?: AbortSignal): Promise<JobInfo> {
  return request<JobInfo>(`/jobs/${encodeURIComponent(jobId)}`, { signal });
}

export function cancelJob(jobId: string): Promise<JobInfo> {
  return request<JobInfo>(`/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' });
}

export function getDocumentPage(
  documentId: string,
  pageNumber: number,
  signal?: AbortSignal
): Promise<PageInfo> {
  return request<PageInfo>(
    `/documents/${encodeURIComponent(documentId)}/pages/${pageNumber}`,
    { signal }
  );
}

export interface ListBlocksParams {
  page?: number;
  limit?: number;
  offset?: number;
  signal?: AbortSignal;
}

export function listDocumentBlocks(
  documentId: string,
  params: ListBlocksParams = {}
): Promise<BlockListResponse> {
  const query = new URLSearchParams();
  if (params.page !== undefined) query.set('page', String(params.page));
  if (params.limit !== undefined) query.set('limit', String(params.limit));
  if (params.offset !== undefined) query.set('offset', String(params.offset));
  const suffix = query.toString() ? `?${query.toString()}` : '';
  return request<BlockListResponse>(
    `/documents/${encodeURIComponent(documentId)}/blocks${suffix}`,
    { signal: params.signal }
  );
}

/** Fetch every parsed block for a document (backend caps `limit` at 200). */
export async function listAllDocumentBlocks(
  documentId: string,
  signal?: AbortSignal
): Promise<BlockInfo[]> {
  const pageSize = 200;
  const maxBlocks = 5000;
  const blocks: BlockInfo[] = [];
  let offset = 0;
  for (;;) {
    const response = await listDocumentBlocks(documentId, {
      limit: pageSize,
      offset,
      signal,
    });
    blocks.push(...response.items);
    offset += response.items.length;
    if (response.items.length === 0 || offset >= response.total || blocks.length >= maxBlocks) {
      break;
    }
  }
  return blocks;
}

export function listDocumentAssets(documentId: string, signal?: AbortSignal): Promise<AssetInfo[]> {
  return request<AssetInfo[]>(`/documents/${encodeURIComponent(documentId)}/assets`, { signal });
}

export function getSystemInfo(signal?: AbortSignal): Promise<SystemInfo> {
  return request<SystemInfo>('/system/info', { signal });
}

export function documentFileUrl(documentId: string): string {
  return `${API_BASE}/documents/${encodeURIComponent(documentId)}/file`;
}

export function pageImageUrl(documentId: string, pageNumber: number): string {
  return `${API_BASE}/documents/${encodeURIComponent(documentId)}/pages/${pageNumber}/image`;
}

export function assetImageUrl(documentId: string, assetId: string): string {
  return `${API_BASE}/documents/${encodeURIComponent(documentId)}/assets/${encodeURIComponent(assetId)}/image`;
}


function jsonRequest<T>(path: string, method: string, body: unknown, signal?: AbortSignal): Promise<T> {
  return request<T>(path, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
    signal,
  });
}

// ── Provider configuration ────────────────────────────────────────────────

export function listProviders(signal?: AbortSignal): Promise<ProviderConfigInfo[]> {
  return request<ProviderConfigInfo[]>('/settings/providers', { signal });
}

export function createProvider(input: ProviderConfigCreateInput): Promise<ProviderConfigInfo> {
  return jsonRequest<ProviderConfigInfo>('/settings/providers', 'POST', input);
}

export function updateProvider(
  configId: string,
  input: ProviderConfigUpdateInput
): Promise<ProviderConfigInfo> {
  return jsonRequest<ProviderConfigInfo>(
    `/settings/providers/${encodeURIComponent(configId)}`,
    'PATCH',
    input
  );
}

export function deleteProvider(configId: string): Promise<void> {
  return request<void>(`/settings/providers/${encodeURIComponent(configId)}`, {
    method: 'DELETE',
  });
}

export function testProvider(configId: string): Promise<ProviderTestResult> {
  return request<ProviderTestResult>(
    `/settings/providers/${encodeURIComponent(configId)}/test`,
    { method: 'POST' }
  );
}

export function rebuildEmbeddings(): Promise<EmbeddingRebuildResult> {
  return request<EmbeddingRebuildResult>('/settings/embeddings/rebuild', { method: 'POST' });
}

// ── Chat / RAG ────────────────────────────────────────────────────────────

export function createChatSession(input: {
  document_id?: string | null;
  title?: string;
}): Promise<ChatSessionInfo> {
  return jsonRequest<ChatSessionInfo>('/chat/sessions', 'POST', input);
}

export function listChatSessions(signal?: AbortSignal): Promise<ChatSessionInfo[]> {
  return request<ChatSessionInfo[]>('/chat/sessions', { signal });
}

export function getChatSession(sessionId: string, signal?: AbortSignal): Promise<ChatSessionDetail> {
  return request<ChatSessionDetail>(`/chat/sessions/${encodeURIComponent(sessionId)}`, { signal });
}

export function deleteChatSession(sessionId: string): Promise<void> {
  return request<void>(`/chat/sessions/${encodeURIComponent(sessionId)}`, { method: 'DELETE' });
}

export function askQuestion(sessionId: string, input: ChatQuestionInput): Promise<ChatAnswerInfo> {
  return jsonRequest<ChatAnswerInfo>(
    `/chat/sessions/${encodeURIComponent(sessionId)}/messages`,
    'POST',
    input
  );
}

export function markdownChatUrl(): string {
  return `${API_BASE}/chat/markdown/stream`;
}

export function ragStreamUrl(sessionId: string): string {
  return `${API_BASE}/chat/sessions/${encodeURIComponent(sessionId)}/stream`;
}

// ── Notes ─────────────────────────────────────────────────────────────────

export function createNote(input: NoteCreateInput): Promise<NoteInfo> {
  return jsonRequest<NoteInfo>('/notes', 'POST', input);
}

export function listNotes(params: { limit?: number; offset?: number; signal?: AbortSignal } = {}): Promise<NoteListResponse> {
  const query = new URLSearchParams();
  if (params.limit !== undefined) query.set('limit', String(params.limit));
  if (params.offset !== undefined) query.set('offset', String(params.offset));
  const suffix = query.toString() ? `?${query.toString()}` : '';
  return request<NoteListResponse>(`/notes${suffix}`, { signal: params.signal });
}

export function updateNote(noteId: string, input: NoteUpdateInput): Promise<NoteInfo> {
  return jsonRequest<NoteInfo>(`/notes/${encodeURIComponent(noteId)}`, 'PATCH', input);
}

export function deleteNote(noteId: string): Promise<void> {
  return request<void>(`/notes/${encodeURIComponent(noteId)}`, { method: 'DELETE' });
}

export type NoteExportFormat = 'markdown' | 'anki';

export async function exportNotes(
  format: NoteExportFormat,
  params: { documentId?: string | null } = {}
): Promise<NoteExportFile> {
  const query = new URLSearchParams({ format });
  if (params.documentId) query.set('document_id', params.documentId);
  let response: Response;
  try {
    response = await fetch(`${API_BASE}/notes/export?${query.toString()}`);
  } catch {
    throw new ApiError(0, 'Unable to reach the backend service.');
  }
  if (!response.ok) {
    throw await apiErrorFromResponse(response);
  }
  const disposition = response.headers.get('content-disposition') || '';
  const match = /filename="?([^";]+)"?/i.exec(disposition);
  const fallback =
    format === 'anki' ? 'fox-medknowledge-notes-anki.tsv' : 'fox-medknowledge-notes.md';
  return { filename: match?.[1] || fallback, blob: await response.blob() };
}

// ── Chemical structures ───────────────────────────────────────────────────

export function listDocumentStructures(
  documentId: string,
  signal?: AbortSignal
): Promise<StructureListResponse> {
  return request<StructureListResponse>(
    `/documents/${encodeURIComponent(documentId)}/structures`,
    { signal }
  );
}

export function getStructure(
  structureId: string,
  signal?: AbortSignal
): Promise<StructureInfo> {
  return request<StructureInfo>(`/structures/${encodeURIComponent(structureId)}`, { signal });
}

export function validateStructure(structureId: string): Promise<StructureInfo> {
  return request<StructureInfo>(
    `/structures/${encodeURIComponent(structureId)}/validate`,
    { method: 'POST' }
  );
}

export function correctStructure(
  structureId: string,
  input: StructureCorrectionInput
): Promise<StructureInfo> {
  return jsonRequest<StructureInfo>(
    `/structures/${encodeURIComponent(structureId)}`,
    'PATCH',
    input
  );
}

export function parseSmiles(smiles: string): Promise<StructureParseResult> {
  return jsonRequest<StructureParseResult>('/structures/parse', 'POST', { smiles });
}

export type { CitationInfo, MarkdownChatMessage };
