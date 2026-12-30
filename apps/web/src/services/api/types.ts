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
    chemistry: boolean;
    ocr: string;
    ocsr: string;
    ocsr_available: boolean;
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


// ── Provider configuration ────────────────────────────────────────────────

export interface ProviderConfigInfo {
  id: string;
  provider: string;
  display_name: string;
  base_url: string | null;
  model_name: string;
  capabilities: string[];
  has_api_key: boolean;
  api_key_masked: string | null;
  is_default: boolean;
  is_default_embedding: boolean;
  embedding_dimension: number | null;
  created_at: string;
}

export interface ProviderConfigCreateInput {
  provider?: string;
  display_name: string;
  base_url: string;
  model_name: string;
  api_key?: string | null;
  capabilities: string[];
  embedding_dimension?: number | null;
  is_default?: boolean;
  is_default_embedding?: boolean;
}

export interface ProviderConfigUpdateInput {
  provider?: string;
  display_name?: string;
  base_url?: string;
  model_name?: string;
  api_key?: string | null;
  clear_api_key?: boolean;
  capabilities?: string[];
  embedding_dimension?: number | null;
  is_default?: boolean;
  is_default_embedding?: boolean;
}

export interface ProviderTestResult {
  ok: boolean;
  message: string;
  error_code: string | null;
  latency_ms: number;
  model: string | null;
}

export interface EmbeddingRebuildResult {
  documents: number;
  jobs: string[];
  collections_dropped: string[];
}

// ── Chat / RAG ────────────────────────────────────────────────────────────

export interface ChatSessionInfo {
  id: string;
  document_id: string | null;
  title: string;
  created_at: string;
  updated_at: string;
}

export interface CitationInfo {
  index: number;
  document_id: string;
  page_number: number;
  block_id: string | null;
  quote: string;
  bbox: number[] | null;
  relevance_score: number | null;
}

export interface ChatMessageInfo {
  id: string;
  role: string;
  content: string;
  model_provider: string | null;
  model_name: string | null;
  token_usage: Record<string, unknown> | null;
  created_at: string;
  citations: CitationInfo[];
}

export interface ChatSessionDetail extends ChatSessionInfo {
  messages: ChatMessageInfo[];
}

export interface ChatQuestionInput {
  question: string;
  document_id?: string | null;
  page_scope?: number[] | null;
  language?: 'auto' | 'zh' | 'en';
  answer_level?: 'beginner' | 'undergraduate' | 'graduate' | 'expert';
}

export interface ChatAnswerInfo {
  session_id: string;
  message_id: string;
  user_message_id: string;
  answer: string;
  citations: CitationInfo[];
  limitations: string[];
  model: { provider: string; name: string };
  token_usage: Record<string, unknown> | null;
}

export interface MarkdownChatMessage {
  role: 'system' | 'user' | 'assistant';
  content: string;
}

// ── Notes ─────────────────────────────────────────────────────────────────

export interface NoteInfo {
  id: string;
  document_id: string | null;
  title: string;
  content_md: string;
  source_refs: Array<Record<string, unknown>>;
  created_at: string;
  updated_at: string;
}

export interface NoteCreateInput {
  title: string;
  content_md: string;
  document_id?: string | null;
  source_refs?: Array<Record<string, unknown>>;
}

export interface NoteUpdateInput {
  title?: string;
  content_md?: string;
  source_refs?: Array<Record<string, unknown>>;
}

export interface NoteExportFile {
  filename: string;
  blob: Blob;
}

export interface NoteListResponse {
  items: NoteInfo[];
  total: number;
  limit: number;
  offset: number;
}


// ── Chemical structures ───────────────────────────────────────────────────

export type StructureValidationStatus = 'valid' | 'invalid' | 'uncertain' | 'needs_review';

export interface StructureRevisionInfo {
  smiles: string;
  note: string | null;
  at: string | null;
  source: string | null;
}

export interface StructureSanityFinding {
  code: string;
  severity: 'info' | 'warning' | 'review' | string;
  message: string;
}

export interface StructureInfo {
  id: string;
  document_id: string;
  page_id: string;
  page_number: number;
  asset_id: string;
  bbox: number[] | null;
  caption: string | null;
  ocsr_engine: string;
  engine_version: string | null;
  raw_smiles: string | null;
  corrected_smiles: string | null;
  effective_smiles: string | null;
  canonical_smiles: string | null;
  isomeric_smiles: string | null;
  inchi: string | null;
  inchikey: string | null;
  molecular_formula: string | null;
  molecular_weight: number | null;
  validation_status: StructureValidationStatus | string;
  warnings: string[];
  sanity_findings: StructureSanityFinding[];
  revisions: StructureRevisionInfo[];
  user_corrected: boolean;
  asset_image_url: string | null;
  rendered_image_url: string | null;
  created_at: string;
}

export interface StructureListResponse {
  items: StructureInfo[];
  total: number;
}

export interface StructureCorrectionInput {
  smiles: string;
  note?: string | null;
}

export interface StructureParseResult {
  smiles: string;
  validation_status: StructureValidationStatus | string;
  valid: boolean;
  canonical_smiles: string | null;
  isomeric_smiles: string | null;
  inchi: string | null;
  inchikey: string | null;
  molecular_formula: string | null;
  molecular_weight: number | null;
  warnings: string[];
  rdkit_version: string;
  svg: string | null;
}
