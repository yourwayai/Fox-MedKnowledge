/**
 * Hand-written API types mirroring the FastAPI response schemas
 * (`backend/app/schemas/*.py`). Kept intentionally small until the API surface
 * stabilises enough to justify OpenAPI code generation.
 */

export type DocumentStatus = 'queued' | 'processing' | 'ready' | 'failed';
export type JobStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled';

export interface DocumentInfo {
  id: string;
  filename: string;
  mime_type: string;
  file_size: number;
  sha256: string;
  title: string | null;
  language: string;
  page_count: number;
  status: DocumentStatus | string;
  parse_version: string | null;
  error_message: string | null;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  items: DocumentInfo[];
  total: number;
  limit: number;
  offset: number;
}

export interface DocumentUploadResponse {
  document_id: string;
  status: string;
  job_id: string;
}

export interface JobInfo {
  id: string;
  document_id: string | null;
  job_type: string;
  status: JobStatus | string;
  progress: number;
  stage: string | null;
  attempts: number;
  error_code: string | null;
  error_message: string | null;
  started_at: string | null;
  finished_at: string | null;
  created_at: string;
}

export interface PageInfo {
  id: string;
  document_id: string;
  page_number: number;
  width: number;
  height: number;
  text_content: string | null;
  parse_metadata: Record<string, unknown>;
  image_url: string | null;
}

export interface BlockInfo {
  id: string;
  document_id: string;
  page_id: string;
  page_number: number;
  block_index: number;
  block_type: string;
  text_content: string;
  bbox: number[] | null;
  section_path: string[] | null;
  language: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface BlockListResponse {
  items: BlockInfo[];
  total: number;
  limit: number;
  offset: number;
}

export interface AssetInfo {
  id: string;
  document_id: string;
  page_id: string;
  asset_type: string;
  bbox: number[] | null;
  caption: string | null;
  source_block_id: string | null;
  created_at: string;
  image_url: string | null;
}

export interface SystemInfo {
  name: string;
  version: string;
  environment: string;
  auth_mode: string;
  educational_only: boolean;
  clinical_decision_support: boolean;
  capabilities: {
    pdf_parsing: boolean;
    rag_chat: boolean;
    ocr: string;
    ocsr: string;
  };
  limits: {
    max_upload_size_mb: number;
    max_pdf_pages: number;
  };
}

export function isDocumentActive(status: string | null | undefined): boolean {
  return status === 'queued' || status === 'processing';
}

export function isJobActive(status: string | null | undefined): boolean {
  return status === 'queued' || status === 'running';
}
