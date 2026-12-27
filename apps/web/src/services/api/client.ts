/**
 * Same-origin API client for the Fox-MedKnowledge FastAPI backend.
 *
 * All requests go to `/api/v1/...`; in development Vite proxies `/api` to
 * http://localhost:8000, and in production Nginx serves the SPA and API from
 * the same origin, so no absolute URL or CORS configuration is needed.
 */

import type {
  AssetInfo,
  BlockInfo,
  BlockListResponse,
  DocumentInfo,
  DocumentListResponse,
  DocumentUploadResponse,
  JobInfo,
  PageInfo,
  SystemInfo,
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

async function toApiError(response: Response): Promise<ApiError> {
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
    throw await toApiError(response);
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
