import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertCircle,
  BookOpen,
  Download,
  ExternalLink,
  Loader2,
  Pencil,
  Save,
  Search,
  StickyNote,
  Trash2,
  X,
} from 'lucide-react';

import { useI18n } from '../i18n/useI18n';
import {
  deleteNote,
  exportNotes,
  listNotes,
  updateNote,
  type NoteExportFormat,
} from '../services/api/client';
import { describeApiError } from '../services/api/errors';
import type { NoteInfo } from '../services/api/types';
import { formatNoteDate, noteCitationCount } from '../utils/notes';

interface NotesModalProps {
  isOpen: boolean;
  onClose: () => void;
  onOpenNote: (note: NoteInfo) => void;
}

const NotesModal: React.FC<NotesModalProps> = ({ isOpen, onClose, onOpenNote }) => {
  const { t } = useI18n();
  const [notes, setNotes] = useState<NoteInfo[]>([]);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<unknown>(null);
  const [deletingId, setDeletingId] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [confirmingId, setConfirmingId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editTitle, setEditTitle] = useState('');
  const [editContent, setEditContent] = useState('');
  const [savingEdit, setSavingEdit] = useState(false);
  const [exportingFormat, setExportingFormat] = useState<NoteExportFormat | null>(null);

  const loadNotes = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setLoadError(null);
    try {
      const response = await listNotes({ limit: 100, signal });
      if (!signal?.aborted) setNotes(response.items);
    } catch (error) {
      if (!signal?.aborted) setLoadError(error);
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    if (!isOpen) {
      setQuery('');
      setConfirmingId(null);
      setEditingId(null);
      setActionError(null);
      return;
    }
    const controller = new AbortController();
    void loadNotes(controller.signal);
    return () => controller.abort();
  }, [isOpen, loadNotes]);

  useEffect(() => {
    if (!isOpen) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [isOpen, onClose]);

  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return notes;
    return notes.filter(
      (note) =>
        note.title.toLowerCase().includes(needle) ||
        note.content_md.toLowerCase().includes(needle)
    );
  }, [notes, query]);

  if (!isOpen) return null;

  const handleDelete = async (noteId: string) => {
    setActionError(null);
    setDeletingId(noteId);
    try {
      await deleteNote(noteId);
      setNotes((prev) => prev.filter((note) => note.id !== noteId));
      setConfirmingId(null);
    } catch (error) {
      setActionError(describeApiError(error, t));
    } finally {
      setDeletingId(null);
    }
  };

  const startEdit = (note: NoteInfo) => {
    setActionError(null);
    setConfirmingId(null);
    setEditingId(note.id);
    setEditTitle(note.title);
    setEditContent(note.content_md);
  };

  const handleSaveEdit = async (noteId: string) => {
    const title = editTitle.trim();
    if (!title || !editContent.trim()) {
      setActionError(t('笔记标题和内容不能为空'));
      return;
    }
    setSavingEdit(true);
    setActionError(null);
    try {
      const updated = await updateNote(noteId, { title, content_md: editContent });
      setNotes((prev) => prev.map((note) => (note.id === noteId ? updated : note)));
      setEditingId(null);
    } catch (error) {
      setActionError(describeApiError(error, t));
    } finally {
      setSavingEdit(false);
    }
  };

  const handleExport = async (format: NoteExportFormat) => {
    setExportingFormat(format);
    setActionError(null);
    try {
      const file = await exportNotes(format);
      const url = URL.createObjectURL(file.blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = file.filename;
      link.rel = 'noopener';
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (error) {
      setActionError(describeApiError(error, t));
    } finally {
      setExportingFormat(null);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-3 sm:p-6"
      role="dialog"
      aria-modal="true"
      aria-label={t('学习笔记')}
      data-notes-modal="true"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div className="flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-neutral-200 bg-white shadow-2xl dark:border-neutral-800 dark:bg-[#18181B]">
        <div className="flex flex-shrink-0 items-center gap-2 border-b border-neutral-200 px-4 py-3 dark:border-neutral-800">
          <StickyNote className="h-4 w-4 text-fox-orange" />
          <h2 className="text-sm font-semibold text-neutral-800 dark:text-neutral-100">
            {t('学习笔记')}
          </h2>
          <span className="rounded-full bg-neutral-100 px-1.5 py-0.5 text-[10px] tabular-nums text-neutral-500 dark:bg-neutral-800 dark:text-neutral-400">
            {notes.length}
          </span>
          <div className="ml-auto flex items-center gap-1">
            <button
              type="button"
              data-export-notes-markdown="true"
              onClick={() => void handleExport('markdown')}
              disabled={exportingFormat !== null || notes.length === 0}
              title={t('导出 Markdown')}
              className="inline-flex items-center gap-1 rounded-md border border-neutral-200 px-2 py-1 text-[11px] font-medium text-neutral-600 hover:border-fox-orange hover:text-fox-darkOrange disabled:opacity-40 dark:border-neutral-700 dark:text-neutral-300"
            >
              {exportingFormat === 'markdown' ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Download className="h-3 w-3" />
              )}
              {t('导出 Markdown')}
            </button>
            <button
              type="button"
              data-export-notes-anki="true"
              onClick={() => void handleExport('anki')}
              disabled={exportingFormat !== null || notes.length === 0}
              title={t('导出 Anki TSV')}
              className="inline-flex items-center gap-1 rounded-md border border-neutral-200 px-2 py-1 text-[11px] font-medium text-neutral-600 hover:border-fox-orange hover:text-fox-darkOrange disabled:opacity-40 dark:border-neutral-700 dark:text-neutral-300"
            >
              {exportingFormat === 'anki' ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Download className="h-3 w-3" />
              )}
              {t('导出 Anki TSV')}
            </button>
            <button
              type="button"
              data-notes-close="true"
              onClick={onClose}
              title={t('关闭')}
              className="inline-flex h-8 w-8 items-center justify-center rounded-md text-neutral-500 hover:bg-neutral-100 dark:text-neutral-400 dark:hover:bg-neutral-800"
            >
              <X className="h-4 w-4" />
            </button>
          </div>
        </div>

        <div className="flex-shrink-0 border-b border-neutral-200 px-4 py-2.5 dark:border-neutral-800">
          <div className="flex items-center gap-1.5 rounded-lg border border-neutral-200 bg-neutral-50 px-2.5 py-1.5 focus-within:border-fox-orange dark:border-neutral-700 dark:bg-neutral-900/50">
            <Search className="h-3.5 w-3.5 flex-shrink-0 text-neutral-400" />
            <input
              data-notes-search="true"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder={t('搜索笔记标题或内容…')}
              className="min-w-0 flex-1 bg-transparent text-xs text-neutral-800 outline-none placeholder:text-neutral-400 dark:text-neutral-100"
            />
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-3">
          {loading && (
            <p className="flex items-center justify-center gap-1.5 py-8 text-xs text-neutral-500 dark:text-neutral-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              {t('正在加载笔记…')}
            </p>
          )}
          {Boolean(loadError) && (
            <div
              role="alert"
              className="flex flex-col items-center gap-2 rounded-xl bg-red-50 px-3 py-4 text-center text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300"
            >
              <AlertCircle className="h-4 w-4" />
              <span>{describeApiError(loadError, t)}</span>
              <button
                type="button"
                onClick={() => void loadNotes()}
                className="rounded-md border border-red-200 px-2 py-1 text-[11px] font-medium hover:bg-red-100 dark:border-red-900 dark:hover:bg-red-950/50"
              >
                {t('重试')}
              </button>
            </div>
          )}
          {!loading && !loadError && notes.length === 0 && (
            <div className="flex flex-col items-center gap-2 py-10 text-center text-xs text-neutral-500 dark:text-neutral-400">
              <StickyNote className="h-6 w-6 text-neutral-300 dark:text-neutral-600" />
              <p className="font-medium text-neutral-700 dark:text-neutral-200">
                {t('还没有保存的笔记')}
              </p>
              <p className="max-w-sm leading-relaxed">
                {t('在问答回答下点击“保存为笔记”，即可在这里回顾问答与引用，并在 Markdown 伴读中打开。')}
              </p>
            </div>
          )}
          {!loading && !loadError && notes.length > 0 && filtered.length === 0 && (
            <p className="py-8 text-center text-xs text-neutral-500 dark:text-neutral-400">
              {t('没有匹配的笔记')}
            </p>
          )}
          {actionError && (
            <p role="alert" className="mb-2 rounded-md bg-red-50 px-2 py-1.5 text-[11px] text-red-700 dark:bg-red-950/40 dark:text-red-300">
              {actionError}
            </p>
          )}
          <ul className="space-y-2">
            {filtered.map((note) => {
              const citations = noteCitationCount(note);
              const confirming = confirmingId === note.id;
              const editing = editingId === note.id;
              if (editing) {
                return (
                  <li
                    key={note.id}
                    data-note-id={note.id}
                    data-note-editing="true"
                    className="space-y-2 rounded-xl border border-fox-orange/50 bg-white p-3 dark:border-fox-orange/40 dark:bg-[#1B1B1F]"
                  >
                    <input
                      data-note-title-input="true"
                      value={editTitle}
                      onChange={(event) => setEditTitle(event.target.value)}
                      placeholder={t('笔记标题')}
                      aria-label={t('笔记标题')}
                      className="w-full rounded-md border border-neutral-200 bg-white px-2 py-1.5 text-xs font-medium text-neutral-800 outline-none focus:border-fox-orange dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100"
                    />
                    <textarea
                      data-note-content-input="true"
                      value={editContent}
                      onChange={(event) => setEditContent(event.target.value)}
                      placeholder={t('笔记内容（Markdown）')}
                      aria-label={t('笔记内容（Markdown）')}
                      rows={6}
                      className="w-full resize-y rounded-md border border-neutral-200 bg-white px-2 py-1.5 font-mono text-[11px] leading-snug text-neutral-800 outline-none focus:border-fox-orange dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-100"
                    />
                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        data-save-note-edit={note.id}
                        onClick={() => void handleSaveEdit(note.id)}
                        disabled={savingEdit}
                        className="inline-flex items-center gap-1 rounded-md bg-fox-orange px-2.5 py-1 text-[11px] font-medium text-white hover:bg-fox-darkOrange disabled:opacity-50"
                      >
                        {savingEdit ? (
                          <Loader2 className="h-3 w-3 animate-spin" />
                        ) : (
                          <Save className="h-3 w-3" />
                        )}
                        {t('保存笔记')}
                      </button>
                      <button
                        type="button"
                        data-cancel-note-edit="true"
                        onClick={() => setEditingId(null)}
                        disabled={savingEdit}
                        className="rounded-md border border-neutral-200 px-2.5 py-1 text-[11px] font-medium text-neutral-600 disabled:opacity-50 dark:border-neutral-700 dark:text-neutral-300"
                      >
                        {t('取消')}
                      </button>
                    </div>
                  </li>
                );
              }
              return (
                <li
                  key={note.id}
                  data-note-id={note.id}
                  className="rounded-xl border border-neutral-200 bg-white p-3 transition-colors hover:border-fox-orange/50 dark:border-neutral-800 dark:bg-[#1B1B1F]"
                >
                  <div className="flex items-start justify-between gap-2">
                    <button
                      type="button"
                      data-open-note={note.id}
                      onClick={() => onOpenNote(note)}
                      className="min-w-0 flex-1 text-left"
                    >
                      <p className="truncate text-sm font-semibold text-neutral-800 hover:text-fox-darkOrange dark:text-neutral-100 dark:hover:text-fox-orange">
                        {note.title}
                      </p>
                      <p className="mt-0.5 line-clamp-2 text-[11px] leading-snug text-neutral-500 dark:text-neutral-400">
                        {note.content_md.replace(/[#>*`_\-]/g, ' ').replace(/\s+/g, ' ').trim()}
                      </p>
                    </button>
                    <div className="flex flex-shrink-0 items-center gap-1">
                      {confirming ? (
                        <>
                          <button
                            type="button"
                            data-confirm-delete-note={note.id}
                            onClick={() => void handleDelete(note.id)}
                            disabled={deletingId === note.id}
                            className="rounded-md bg-red-600 px-2 py-1 text-[11px] font-medium text-white hover:bg-red-700 disabled:opacity-50"
                          >
                            {t('确认删除')}
                          </button>
                          <button
                            type="button"
                            onClick={() => setConfirmingId(null)}
                            className="rounded-md border border-neutral-200 px-2 py-1 text-[11px] font-medium text-neutral-600 dark:border-neutral-700 dark:text-neutral-300"
                          >
                            {t('取消')}
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            type="button"
                            data-open-note-button={note.id}
                            onClick={() => onOpenNote(note)}
                            className="inline-flex items-center gap-1 rounded-md border border-neutral-200 px-2 py-1 text-[11px] font-medium text-neutral-700 hover:border-fox-orange hover:text-fox-darkOrange dark:border-neutral-700 dark:text-neutral-200"
                          >
                            <BookOpen className="h-3 w-3" />
                            {t('在伴读中打开')}
                          </button>
                          <button
                            type="button"
                            data-edit-note={note.id}
                            onClick={() => startEdit(note)}
                            title={t('编辑笔记')}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-neutral-400 hover:bg-orange-50 hover:text-fox-darkOrange dark:hover:bg-orange-950/40"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            data-delete-note={note.id}
                            onClick={() => setConfirmingId(note.id)}
                            title={t('删除')}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-neutral-400 hover:bg-red-50 hover:text-red-600 dark:hover:bg-red-950/40"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-[10px] text-neutral-400">
                    <span>{formatNoteDate(note.updated_at)}</span>
                    {citations > 0 && (
                      <span className="inline-flex items-center gap-0.5">
                        <ExternalLink className="h-2.5 w-2.5" />
                        {t('引用 {count} 处', { count: citations })}
                      </span>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      </div>
    </div>
  );
};

export default NotesModal;
