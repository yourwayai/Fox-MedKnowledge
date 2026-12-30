import React, { useCallback, useRef, useState } from 'react';
import {
  AlertCircle,
  CheckCircle2,
  FileText,
  Loader2,
  RefreshCw,
  Trash2,
  Upload,
  XCircle,
} from 'lucide-react';

import { useI18n } from '../../i18n/useI18n';
import { describeApiError } from '../../services/api/errors';
import {
  useCancelJob,
  useDeleteDocument,
  useDocuments,
  useJobProgress,
  useReprocessDocument,
  useUploadDocument,
} from '../../services/api/queries';
import type { DocumentInfo } from '../../services/api/types';
import { isDocumentActive } from '../../services/api/types';

interface DocumentLibraryProps {
  onOpen: (documentId: string) => void;
}

function statusLabel(status: string, t: (source: string) => string): string {
  switch (status) {
    case 'queued':
      return t('排队中');
    case 'processing':
      return t('解析中');
    case 'ready':
      return t('已就绪');
    case 'failed':
      return t('解析失败');
    case 'cancelled':
      return t('已取消');
    default:
      return status;
  }
}

function statusBadgeClass(status: string): string {
  switch (status) {
    case 'ready':
      return 'bg-emerald-50 text-emerald-700 dark:bg-emerald-950/40 dark:text-emerald-300';
    case 'failed':
      return 'bg-red-50 text-red-700 dark:bg-red-950/40 dark:text-red-300';
    case 'cancelled':
      return 'bg-neutral-100 text-neutral-600 dark:bg-neutral-800 dark:text-neutral-300';
    default:
      return 'bg-amber-50 text-amber-700 dark:bg-amber-950/40 dark:text-amber-300';
  }
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 KB';
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

interface DocumentRowProps {
  doc: DocumentInfo;
  jobId?: string;
  busy: boolean;
  onOpen: (documentId: string) => void;
  onReprocess: (documentId: string) => void;
  onDelete: (documentId: string) => void;
  onCancel: (jobId: string) => void;
}

const DocumentRow: React.FC<DocumentRowProps> = ({
  doc,
  jobId,
  busy,
  onOpen,
  onReprocess,
  onDelete,
  onCancel,
}) => {
  const { t } = useI18n();
  const [confirmingDelete, setConfirmingDelete] = useState(false);
  const [confirmingReprocess, setConfirmingReprocess] = useState(false);
  const active = isDocumentActive(doc.status);
  const jobQuery = useJobProgress(active ? jobId : undefined);
  const job = jobQuery.data;
  const progress = active && job ? Math.max(0, Math.min(100, job.progress)) : null;

  const title = doc.title?.trim() || doc.filename;
  const canOpen = doc.status === 'ready';

  return (
    <li
      className="rounded-xl border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-[#1B1B1F] p-3"
      data-doc-id={doc.id}
      data-doc-status={doc.status}
    >
      <div className="flex items-start gap-3">
        <div className="mt-0.5 flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-lg bg-orange-50 text-fox-orange dark:bg-orange-950/40">
          <FileText className="h-4 w-4" />
        </div>

        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-2 min-w-0">
            <button
              type="button"
              onClick={() => onOpen(doc.id)}
              disabled={!canOpen}
              className="truncate text-left text-sm font-semibold text-neutral-800 dark:text-neutral-100 hover:text-fox-darkOrange disabled:cursor-default disabled:hover:text-neutral-800 dark:disabled:hover:text-neutral-100"
              title={title}
            >
              {title}
            </button>
            <span
              className={`inline-flex flex-shrink-0 items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium ${statusBadgeClass(
                doc.status
              )}`}
            >
              {active && <Loader2 className="h-3 w-3 animate-spin" />}
              {statusLabel(doc.status, t)}
            </span>
          </div>

          <div className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-neutral-500 dark:text-neutral-400">
            <span className="truncate max-w-full">{doc.filename}</span>
            <span>{formatBytes(doc.file_size)}</span>
            {doc.page_count > 0 && <span>{t('共 {count} 页', { count: doc.page_count })}</span>}
            <span>{new Date(doc.created_at).toLocaleDateString()}</span>
          </div>

          {active && (
            <div className="mt-2" aria-label={t('解析进度')}>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-neutral-100 dark:bg-neutral-800">
                <div
                  className={`h-full rounded-full bg-fox-orange transition-[width] duration-500 ${
                    progress === null ? 'w-1/3 animate-pulse' : ''
                  }`}
                  style={progress === null ? undefined : { width: `${progress}%` }}
                />
              </div>
              {progress !== null && (
                <p className="mt-1 text-[11px] text-neutral-500 dark:text-neutral-400">
                  {progress}%
                </p>
              )}
            </div>
          )}

          {doc.status === 'failed' && doc.error_message && (
            <p className="mt-2 flex items-start gap-1 text-xs text-red-600 dark:text-red-400">
              <AlertCircle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
              <span>{doc.error_message}</span>
            </p>
          )}
        </div>

        <div className="flex flex-shrink-0 flex-wrap items-center justify-end gap-1.5">
          <button
            type="button"
            onClick={() => onOpen(doc.id)}
            disabled={!canOpen}
            className="inline-flex items-center gap-1 rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-1 text-xs font-medium text-neutral-700 dark:text-neutral-200 hover:border-fox-orange hover:text-fox-darkOrange disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:border-neutral-200 disabled:hover:text-neutral-700"
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            {t('打开阅读')}
          </button>

          {active && jobId && (
            <button
              type="button"
              onClick={() => onCancel(jobId)}
              disabled={busy}
              className="inline-flex items-center gap-1 rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-1 text-xs font-medium text-neutral-600 dark:text-neutral-300 hover:border-red-400 hover:text-red-600 disabled:opacity-40"
            >
              <XCircle className="h-3.5 w-3.5" />
              {t('取消解析')}
            </button>
          )}

          {!active &&
            (confirmingReprocess ? (
              <span className="inline-flex items-center gap-1">
                <button
                  type="button"
                  data-confirm-reprocess="true"
                  onClick={() => {
                    setConfirmingReprocess(false);
                    onReprocess(doc.id);
                  }}
                  disabled={busy}
                  className="rounded-md bg-fox-orange px-2 py-1 text-xs font-medium text-white hover:bg-fox-darkOrange disabled:opacity-40"
                >
                  {t('确认重新解析')}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmingReprocess(false)}
                  className="rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-1 text-xs font-medium text-neutral-600 dark:text-neutral-300"
                >
                  {t('取消')}
                </button>
              </span>
            ) : (
              <button
                type="button"
                data-reprocess-document="true"
                onClick={() => setConfirmingReprocess(true)}
                disabled={busy}
                className="inline-flex items-center gap-1 rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-1 text-xs font-medium text-neutral-700 dark:text-neutral-200 hover:border-fox-orange hover:text-fox-darkOrange disabled:opacity-40"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                {t('重新解析')}
              </button>
            ))}

          {confirmingDelete ? (
            <span className="inline-flex items-center gap-1">
              <button
                type="button"
                onClick={() => {
                  setConfirmingDelete(false);
                  onDelete(doc.id);
                }}
                disabled={busy}
                className="rounded-md bg-red-600 px-2 py-1 text-xs font-medium text-white hover:bg-red-700 disabled:opacity-40"
              >
                {t('确认删除')}
              </button>
              <button
                type="button"
                onClick={() => setConfirmingDelete(false)}
                className="rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-1 text-xs font-medium text-neutral-600 dark:text-neutral-300"
              >
                {t('取消')}
              </button>
            </span>
          ) : (
            <button
              type="button"
              onClick={() => setConfirmingDelete(true)}
              disabled={busy}
              className="inline-flex items-center gap-1 rounded-md border border-neutral-200 dark:border-neutral-700 px-2 py-1 text-xs font-medium text-neutral-600 dark:text-neutral-300 hover:border-red-400 hover:text-red-600 disabled:opacity-40"
            >
              <Trash2 className="h-3.5 w-3.5" />
              {t('删除')}
            </button>
          )}
        </div>
      </div>
      {confirmingReprocess && (
        <p className="mt-2 rounded-md bg-orange-50 px-2 py-1.5 text-[11px] leading-snug text-orange-800 dark:bg-orange-950/30 dark:text-orange-200">
          {t('重新解析会重建解析块与结构候选；已人工修正的 SMILES 将按页面位置自动保留，建议解析后核对。')}
        </p>
      )}
    </li>
  );
};

export const DocumentLibrary: React.FC<DocumentLibraryProps> = ({ onOpen }) => {
  const { t } = useI18n();
  const documentsQuery = useDocuments();
  const uploadMutation = useUploadDocument();
  const reprocessMutation = useReprocessDocument();
  const deleteMutation = useDeleteDocument();
  const cancelMutation = useCancelJob();

  const [dragActive, setDragActive] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [jobIds, setJobIds] = useState<Record<string, string>>({});
  const inputRef = useRef<HTMLInputElement>(null);

  const handleFiles = useCallback(
    async (files: FileList | File[] | null) => {
      const file = files && files.length > 0 ? files[0] : null;
      if (!file) return;
      setUploadError(null);
      if (file.type && file.type !== 'application/pdf' && !file.name.toLowerCase().endsWith('.pdf')) {
        setUploadError(t('仅支持上传 PDF 文件'));
        return;
      }
      try {
        const result = await uploadMutation.mutateAsync(file);
        setJobIds((prev) => ({ ...prev, [result.document_id]: result.job_id }));
      } catch (error) {
        setUploadError(describeApiError(error, t));
      }
    },
    [t, uploadMutation]
  );

  const handleReprocess = useCallback(
    async (documentId: string) => {
      setActionError(null);
      try {
        const job = await reprocessMutation.mutateAsync(documentId);
        setJobIds((prev) => ({ ...prev, [documentId]: job.id }));
      } catch (error) {
        setActionError(describeApiError(error, t));
      }
    },
    [reprocessMutation, t]
  );

  const handleDelete = useCallback(
    async (documentId: string) => {
      setActionError(null);
      try {
        await deleteMutation.mutateAsync(documentId);
        setJobIds((prev) => {
          if (!(documentId in prev)) return prev;
          const next = { ...prev };
          delete next[documentId];
          return next;
        });
      } catch (error) {
        setActionError(describeApiError(error, t));
      }
    },
    [deleteMutation, t]
  );

  const handleCancel = useCallback(
    async (jobId: string) => {
      setActionError(null);
      try {
        await cancelMutation.mutateAsync(jobId);
      } catch (error) {
        setActionError(describeApiError(error, t));
      }
    },
    [cancelMutation, t]
  );

  const busy =
    uploadMutation.isPending ||
    reprocessMutation.isPending ||
    deleteMutation.isPending ||
    cancelMutation.isPending;

  const items = documentsQuery.data?.items ?? [];

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col bg-[#F9F9F8] dark:bg-[#141416]">
      <div className="fox-pdf-library-header flex h-12 flex-shrink-0 items-center gap-2 border-b border-neutral-200 dark:border-neutral-800 px-3">
        <div className="min-w-0">
          <h1 className="text-sm font-semibold text-neutral-800 dark:text-neutral-100">
            {t('PDF 文献库')}
          </h1>
          <p className="truncate text-[11px] text-neutral-500 dark:text-neutral-400">
            {t('上传 PDF，后台解析文本块与页面预览')}
          </p>
        </div>
        <label
          className={`ml-auto inline-flex flex-shrink-0 cursor-pointer items-center gap-1.5 rounded-lg bg-fox-orange px-2.5 py-1.5 text-xs font-semibold text-white hover:bg-fox-darkOrange ${
            uploadMutation.isPending ? 'pointer-events-none opacity-60' : ''
          }`}
        >
          {uploadMutation.isPending ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Upload className="h-3.5 w-3.5" />
          )}
          {uploadMutation.isPending ? t('正在上传…') : t('上传 PDF')}
          <input
            ref={inputRef}
            type="file"
            accept="application/pdf,.pdf"
            className="sr-only"
            data-fox-pdf-upload="true"
            onChange={(event) => {
              void handleFiles(event.target.files);
              event.target.value = '';
            }}
          />
        </label>
      </div>

      <div className="flex-1 overflow-y-auto p-3 sm:p-4">
        <div
          onDragOver={(event) => {
            event.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(event) => {
            event.preventDefault();
            setDragActive(false);
            void handleFiles(event.dataTransfer.files);
          }}
          className={`mb-3 rounded-xl border border-dashed px-4 py-3 text-center text-xs transition-colors ${
            dragActive
              ? 'border-fox-orange bg-orange-50/70 text-fox-darkOrange dark:bg-orange-950/30'
              : 'border-neutral-300 text-neutral-500 dark:border-neutral-700 dark:text-neutral-400'
          }`}
        >
          {t('拖拽 PDF 到此处，或点击右上角上传')}
        </div>

        {uploadError && (
          <p
            role="alert"
            className="mb-3 flex items-start gap-1.5 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300"
          >
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
            <span>{uploadError}</span>
          </p>
        )}
        {actionError && (
          <p
            role="alert"
            className="mb-3 flex items-start gap-1.5 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300"
          >
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
            <span>{actionError}</span>
          </p>
        )}

        {documentsQuery.isLoading && (
          <p className="flex items-center gap-2 text-xs text-neutral-500 dark:text-neutral-400">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            {t('正在加载文献库…')}
          </p>
        )}

        {documentsQuery.isError && (
          <div
            role="alert"
            className="flex items-center gap-2 rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300"
          >
            <span>{t('加载文献库失败')}</span>
            <button
              type="button"
              onClick={() => void documentsQuery.refetch()}
              className="font-semibold underline"
            >
              {t('重试')}
            </button>
          </div>
        )}

        {!documentsQuery.isLoading && !documentsQuery.isError && items.length === 0 && (
          <p className="rounded-xl border border-neutral-200 dark:border-neutral-800 bg-white dark:bg-[#1B1B1F] px-4 py-6 text-center text-xs text-neutral-500 dark:text-neutral-400">
            {t('还没有 PDF 文档。上传第一篇文献开始阅读。')}
          </p>
        )}

        {items.length > 0 && (
          <ul className="space-y-2">
            {items.map((doc) => (
              <DocumentRow
                key={doc.id}
                doc={doc}
                jobId={jobIds[doc.id]}
                busy={busy}
                onOpen={onOpen}
                onReprocess={(id) => void handleReprocess(id)}
                onDelete={(id) => void handleDelete(id)}
                onCancel={(jobId) => void handleCancel(jobId)}
              />
            ))}
          </ul>
        )}
      </div>
    </div>
  );
};

export default DocumentLibrary;
