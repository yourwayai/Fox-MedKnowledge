import React, { useCallback, useEffect, useRef, useState } from 'react';
import ReactMarkdown from 'react-markdown';
import remarkGfm from 'remark-gfm';
import remarkMath from 'remark-math';
import rehypeKatex from 'rehype-katex';
import {
  AlertCircle,
  Bookmark,
  Check,
  Loader2,
  MessageSquarePlus,
  Send,
  Settings,
  Square,
} from 'lucide-react';

import { useI18n } from '../../i18n/useI18n';
import { MarkdownPre, InlineCode, isSafeLinkHref } from '../CodeBlock';
import {
  ApiError,
  createChatSession,
  createNote,
  getDocument,
  getSystemInfo,
  listProviders,
} from '../../services/api/client';
import { describeApiError } from '../../services/api/errors';
import { streamRagAnswer } from '../../services/api/sse';
import type { CitationInfo, ProviderConfigInfo, SystemInfo } from '../../services/api/types';
import { usePdfWorkspaceStore } from '../../store/pdfWorkspaceStore';
import { useAppStore } from '../../store/useAppStore';
import { buildNoteSourceRefs, buildQaNoteMarkdown } from '../../utils/noteMarkdown';
import {
  ANSWER_LEVEL_OPTIONS,
  resolveChatCapability,
  resolvePageScope,
  type AnswerLevel,
  type PageScopeMode,
} from '../../utils/chatOptions';
import type { Components } from 'react-markdown';

const CHAT_MD_COMPONENTS: Components = {
  pre: MarkdownPre,
  code: InlineCode,
  a: ({ href, children }) => {
    if (!isSafeLinkHref(href)) {
      return (
        <span className="text-neutral-500 dark:text-neutral-400 underline decoration-dotted">
          {children}
        </span>
      );
    }
    return (
      <a href={href} target="_blank" rel="noopener noreferrer">
        {children}
      </a>
    );
  },
};

interface DisplayMessage {
  id: string;
  role: 'user' | 'assistant';
  content: string;
  citations: CitationInfo[];
  limitations: string[];
  status: 'streaming' | 'done' | 'error';
  error?: string;
  modelName?: string;
  incomplete?: boolean;
  question?: string;
  noteSaved?: boolean;
  noteError?: string | null;
}

function chatErrorMessage(error: unknown, t: (source: string) => string): string {
  if (error instanceof ApiError) {
    const detail = (error.detail || '').toLowerCase();
    if (error.status === 409 && detail.includes('provider')) {
      return t('请先在设置中配置对话模型与向量模型');
    }
    if (error.status === 409 && detail.includes('not ready')) {
      return t('该文档尚未解析完成');
    }
    if (error.status === 0) {
      return t('无法连接后端服务，请确认 API 已启动');
    }
  }
  return describeApiError(error, t);
}

const PdfChatPanel: React.FC = () => {
  const { t } = useI18n();
  const openDocumentId = usePdfWorkspaceStore((s) => s.openDocumentId);
  const focusCitation = usePdfWorkspaceStore((s) => s.focusCitation);
  const pendingQuestion = usePdfWorkspaceStore((s) => s.pendingQuestion);
  const clearPendingQuestion = usePdfWorkspaceStore((s) => s.clearPendingQuestion);
  const currentPage = usePdfWorkspaceStore((s) => s.currentPage);
  const setIsSettingsOpen = useAppStore((s) => s.setIsSettingsOpen);
  const isSettingsOpen = useAppStore((s) => s.isSettingsOpen);
  const [systemInfo, setSystemInfo] = useState<SystemInfo | null>(null);
  const [providers, setProviders] = useState<ProviderConfigInfo[] | null>(null);

  const [documentTitle, setDocumentTitle] = useState('');
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [sessionError, setSessionError] = useState<string | null>(null);
  const [creatingSession, setCreatingSession] = useState(false);
  const [messages, setMessages] = useState<DisplayMessage[]>([]);
  const [draft, setDraft] = useState('');
  const [streaming, setStreaming] = useState(false);
  const [savingNoteId, setSavingNoteId] = useState<string | null>(null);
  const [sessionNonce, setSessionNonce] = useState(0);
  const [answerLevel, setAnswerLevel] = useState<AnswerLevel>('undergraduate');
  const [scopeMode, setScopeMode] = useState<PageScopeMode>('full');
  const [pageInput, setPageInput] = useState('');
  const [scopeError, setScopeError] = useState<string | null>(null);

  // Refresh capability state when the document changes or settings close so a
  // provider configured in Settings is reflected without remounting the panel.
  useEffect(() => {
    if (isSettingsOpen) return;
    const controller = new AbortController();
    void Promise.allSettled([
      getSystemInfo(controller.signal),
      listProviders(controller.signal),
    ]).then(([infoResult, providersResult]) => {
      if (controller.signal.aborted) return;
      if (infoResult.status === 'fulfilled') setSystemInfo(infoResult.value);
      if (providersResult.status === 'fulfilled') setProviders(providersResult.value);
    });
    return () => controller.abort();
  }, [openDocumentId, isSettingsOpen]);

  const providerList = providers ?? [];
  const capabilityState = resolveChatCapability({
    ragSupported: systemInfo?.capabilities.rag_chat !== false,
    providersKnown: providers !== null,
    hasChatProvider: providerList.some((provider) => provider.capabilities.includes('chat')),
    hasEmbeddingProvider: providerList.some((provider) =>
      provider.capabilities.includes('embedding')
    ),
  });
  const canAsk = capabilityState === 'ready';
  const capabilityMessage =
    capabilityState === 'rag_unavailable'
      ? t('后端未启用 RAG 检索能力（缺少向量检索依赖），当前无法进行带引用的文献问答。')
      : capabilityState === 'missing_both'
        ? t('后端已支持文献问答，但尚未配置对话模型（Chat）与向量模型（Embedding）。')
        : capabilityState === 'missing_chat'
          ? t('后端已支持文献问答，但尚未配置对话模型（Chat）。')
          : capabilityState === 'missing_embedding'
            ? t('后端已支持文献问答，但尚未配置向量模型（Embedding），文档尚未建立向量索引。')
            : '';

  const abortRef = useRef<AbortController | null>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);

  // Reset chat and open a fresh backend session whenever the open document changes.
  useEffect(() => {
    setMessages([]);
    setSessionId(null);
    setSessionError(null);
    setDraft('');
    setStreaming(false);
    abortRef.current?.abort();
    abortRef.current = null;
    setDocumentTitle('');
    setScopeMode('full');
    setPageInput('');
    setScopeError(null);
    if (!openDocumentId) return;

    let cancelled = false;
    setCreatingSession(true);
    getDocument(openDocumentId)
      .then((doc) => {
        if (!cancelled) setDocumentTitle(doc.title?.trim() || doc.filename);
      })
      .catch(() => {
        // Title is optional; keep the generic header if the document lookup fails.
      });
    createChatSession({ document_id: openDocumentId })
      .then((session) => {
        if (cancelled) return;
        setSessionId(session.id);
        setCreatingSession(false);
      })
      .catch((error) => {
        if (cancelled) return;
        setCreatingSession(false);
        setSessionError(chatErrorMessage(error, t));
      });
    return () => {
      cancelled = true;
      abortRef.current?.abort();
    };
  }, [openDocumentId, sessionNonce, t]);

  useEffect(() => {
    const element = listRef.current;
    if (element) element.scrollTop = element.scrollHeight;
  }, [messages]);

  // Structure drawer "Ask AI" action seeds the question input without auto-sending.
  useEffect(() => {
    if (!pendingQuestion) return;
    setDraft(pendingQuestion.text);
    clearPendingQuestion();
    requestAnimationFrame(() => inputRef.current?.focus());
  }, [pendingQuestion, clearPendingQuestion]);

  const handleSend = useCallback(async () => {
    const question = draft.trim();
    if (!question || streaming || !sessionId || !openDocumentId || !canAsk) return;
    const scope = resolvePageScope(scopeMode, currentPage, pageInput);
    if (scope.error) {
      setScopeError(t('页码范围格式无效，请输入如 1-3, 5'));
      return;
    }
    setScopeError(null);
    setDraft('');
    setStreaming(true);

    const now = Date.now();
    const assistantId = `a-${now + 1}`;
    const userMessage: DisplayMessage = {
      id: `u-${now}`,
      role: 'user',
      content: question,
      citations: [],
      limitations: [],
      status: 'done',
    };
    const assistantMessage: DisplayMessage = {
      id: assistantId,
      role: 'assistant',
      content: '',
      citations: [],
      limitations: [],
      status: 'streaming',
      question,
    };
    setMessages((prev) => [...prev, userMessage, assistantMessage]);

    const controller = new AbortController();
    abortRef.current = controller;

    const updateAssistant = (patch: Partial<DisplayMessage>) => {
      setMessages((prev) =>
        prev.map((message) =>
          message.id === assistantId ? { ...message, ...patch } : message
        )
      );
    };

    await streamRagAnswer(
      sessionId,
      {
        question,
        document_id: openDocumentId,
        language: 'auto',
        answer_level: answerLevel,
        ...(scope.page_scope ? { page_scope: scope.page_scope } : {}),
      },
      {
        onStart: (info) => updateAssistant({ modelName: info.model.name }),
        onCitation: (citation) =>
          setMessages((prev) =>
            prev.map((message) =>
              message.id === assistantId
                ? { ...message, citations: [...message.citations, citation] }
                : message
            )
          ),
        onToken: (delta) =>
          setMessages((prev) =>
            prev.map((message) =>
              message.id === assistantId
                ? { ...message, content: message.content + delta }
                : message
            )
          ),
        onEnd: (info) =>
          setMessages((prev) =>
            prev.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    content: info.answer || message.content,
                    citations:
                      info.citations.length > 0 ? info.citations : message.citations,
                    limitations: info.limitations,
                    status: 'done',
                    incomplete: info.incomplete,
                  }
                : message
            )
          ),
        onError: (error) =>
          updateAssistant({
            status: 'error',
            error: chatErrorMessage(error, t),
          }),
        onAbort: () =>
          setMessages((prev) =>
            prev.map((message) =>
              message.id === assistantId
                ? {
                    ...message,
                    status: 'done',
                    incomplete: true,
                    content: message.content || t('（已手动停止回答）'),
                  }
                : message
            )
          ),
      },
      controller.signal
    );

    abortRef.current = null;
    setStreaming(false);
  }, [
    answerLevel,
    canAsk,
    currentPage,
    draft,
    openDocumentId,
    pageInput,
    scopeMode,
    sessionId,
    streaming,
    t,
  ]);

  const handleStop = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const handleNewChat = useCallback(() => {
    abortRef.current?.abort();
    setMessages([]);
    setSessionError(null);
    setSessionNonce((value) => value + 1);
  }, []);

  const handleCitationClick = useCallback(
    (citation: CitationInfo) => {
      focusCitation({
        documentId: citation.document_id,
        pageNumber: citation.page_number,
        blockId: citation.block_id,
        bbox: citation.bbox,
        quote: citation.quote,
      });
    },
    [focusCitation]
  );

  const handleSaveNote = useCallback(
    async (message: DisplayMessage) => {
      if (!openDocumentId) return;
      setSavingNoteId(message.id);
      try {
        const question = message.question || '';
        const markdown = buildQaNoteMarkdown({
          documentTitle: documentTitle || undefined,
          question,
          answer: message.content,
          citations: message.citations,
          limitations: message.limitations,
        });
        const title = (question.trim() || documentTitle || 'Study note').slice(0, 80);
        await createNote({
          title,
          content_md: markdown,
          document_id: openDocumentId,
          source_refs: buildNoteSourceRefs(message.citations) as unknown as Array<
            Record<string, unknown>
          >,
        });
        setMessages((prev) =>
          prev.map((item) =>
            item.id === message.id ? { ...item, noteSaved: true, noteError: null } : item
          )
        );
      } catch (error) {
        setMessages((prev) =>
          prev.map((item) =>
            item.id === message.id
              ? { ...item, noteError: describeApiError(error, t) }
              : item
          )
        );
      } finally {
        setSavingNoteId(null);
      }
    },
    [documentTitle, openDocumentId, t]
  );

  if (!openDocumentId) {
    return (
      <div className="flex h-full w-full flex-col items-center justify-center gap-2 bg-white px-4 text-center text-xs text-neutral-500 dark:bg-[#141416] dark:text-neutral-400">
        <p className="font-medium text-neutral-700 dark:text-neutral-200">{t('文献问答')}</p>
        <p>{t('在右侧打开一篇 PDF 后即可基于原文提问')}</p>
      </div>
    );
  }

  return (
    <div className="flex h-full min-w-0 w-full flex-col bg-white dark:bg-[#141416]">
      <div className="fox-pdf-chat-header flex h-12 flex-shrink-0 items-center gap-2 border-b border-neutral-200 px-3 dark:border-neutral-800">
        <div className="min-w-0 flex-1">
          <p className="text-sm font-semibold text-neutral-800 dark:text-neutral-100">
            {t('文献问答')}
          </p>
          <p className="truncate text-[11px] text-neutral-500 dark:text-neutral-400">
            {documentTitle}
          </p>
        </div>
        <button
          type="button"
          onClick={handleNewChat}
          title={t('新对话')}
          className="inline-flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-md text-neutral-500 hover:bg-neutral-100 hover:text-neutral-800 dark:text-neutral-400 dark:hover:bg-neutral-800 dark:hover:text-neutral-100"
        >
          <MessageSquarePlus className="h-4 w-4" />
        </button>
      </div>

      {capabilityState !== 'ready' && (
        <div
          role="status"
          data-chat-capability-banner={capabilityState}
          className="mx-3 mt-3 flex flex-col gap-1.5 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] leading-relaxed text-amber-800 dark:border-amber-900/50 dark:bg-amber-950/30 dark:text-amber-200"
        >
          <p>{capabilityMessage}</p>
          {capabilityState !== 'rag_unavailable' && (
            <button
              type="button"
              data-open-settings-from-chat="true"
              onClick={() => setIsSettingsOpen(true, 'model')}
              className="inline-flex w-fit items-center gap-1 rounded-md border border-amber-300 px-2 py-1 text-[11px] font-medium hover:bg-amber-100 dark:border-amber-800 dark:hover:bg-amber-950/50"
            >
              <Settings className="h-3 w-3" />
              {t('打开设置')}
            </button>
          )}
        </div>
      )}

      <div ref={listRef} className="flex-1 space-y-3 overflow-y-auto px-3 py-3">
        {creatingSession && (
          <p className="flex items-center gap-1.5 text-xs text-neutral-500 dark:text-neutral-400">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            {t('正在创建会话…')}
          </p>
        )}
        {sessionError && (
          <div
            role="alert"
            className="rounded-lg bg-red-50 px-3 py-2 text-xs text-red-700 dark:bg-red-950/40 dark:text-red-300"
          >
            <p className="flex items-start gap-1.5">
              <AlertCircle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
              <span>{sessionError}</span>
            </p>
            <button
              type="button"
              onClick={() => setSessionNonce((value) => value + 1)}
              className="mt-1.5 font-medium underline"
            >
              {t('重试')}
            </button>
          </div>
        )}
        {messages.length === 0 && !creatingSession && !sessionError && (
          <div className="rounded-xl border border-neutral-200 bg-neutral-50/70 px-3 py-3 text-xs leading-relaxed text-neutral-500 dark:border-neutral-800 dark:bg-neutral-900/40 dark:text-neutral-400">
            <p>{t('基于当前文档提问，回答会附带页码与原文定位引用。')}</p>
            <p className="mt-1.5 text-[11px]">
              {t('提问时相关文档片段会发送至你配置的模型服务')}
            </p>
          </div>
        )}

        {messages.map((message) => (
          <div key={message.id} className="space-y-1.5">
            {message.role === 'user' ? (
              <div className="ml-6 self-end rounded-xl bg-neutral-200/70 px-3 py-2 text-xs text-neutral-800 dark:bg-neutral-800/80 dark:text-neutral-200">
                {message.content}
              </div>
            ) : (
              <div className="mr-2 rounded-xl border border-neutral-200/80 bg-white p-3 text-xs leading-relaxed shadow-sm dark:border-neutral-800 dark:bg-[#18181B]">
                {message.status === 'streaming' && !message.content && (
                  <span className="inline-flex items-center gap-1.5 italic text-neutral-400 dark:text-neutral-500">
                    <span className="h-1.5 w-1.5 animate-ping rounded-full bg-fox-orange" />
                    {t('思考中…')}
                  </span>
                )}
                {message.content && (
                  <div className="markdown-body prose-neutral max-w-none text-xs">
                    <ReactMarkdown
                      remarkPlugins={[remarkGfm, remarkMath]}
                      rehypePlugins={[rehypeKatex]}
                      components={CHAT_MD_COMPONENTS}
                    >
                      {message.content}
                    </ReactMarkdown>
                  </div>
                )}
                {message.incomplete && (
                  <p className="mt-2 text-[11px] text-amber-600 dark:text-amber-400">
                    {t('回答未完成（已手动停止）')}
                  </p>
                )}
                {message.status === 'error' && (
                  <div className="mt-1 flex flex-col gap-1.5 text-red-600 dark:text-red-400">
                    <p className="flex items-start gap-1.5">
                      <AlertCircle className="mt-0.5 h-3.5 w-3.5 flex-shrink-0" />
                      <span>{message.error || t('请求失败')}</span>
                    </p>
                    <button
                      type="button"
                      onClick={() => setIsSettingsOpen(true, 'model')}
                      className="inline-flex w-fit items-center gap-1 rounded-md border border-red-200 px-2 py-1 text-[11px] font-medium hover:bg-red-50 dark:border-red-900 dark:hover:bg-red-950/40"
                    >
                      <Settings className="h-3 w-3" />
                      {t('打开设置')}
                    </button>
                  </div>
                )}

                {message.citations.length > 0 && (
                  <div className="mt-2 space-y-1 border-t border-neutral-100 pt-2 dark:border-neutral-800">
                    {message.citations.map((citation) => (
                      <button
                        key={`${citation.index}-${citation.block_id ?? citation.page_number}`}
                        type="button"
                        data-pdf-citation={citation.index}
                        onClick={() => handleCitationClick(citation)}
                        title={t('点击定位到原文页面')}
                        className="flex w-full items-start gap-1.5 rounded-md px-1.5 py-1 text-left text-[11px] text-neutral-600 hover:bg-orange-50 dark:text-neutral-300 dark:hover:bg-orange-950/30"
                      >
                        <span className="mt-0.5 flex-shrink-0 font-semibold text-fox-darkOrange dark:text-fox-orange">
                          [{citation.index}]
                        </span>
                        <span className="flex-shrink-0">
                          {t('第 {page} 页', { page: citation.page_number })}
                        </span>
                        <span className="truncate italic text-neutral-500 dark:text-neutral-400">
                          {citation.quote}
                        </span>
                      </button>
                    ))}
                  </div>
                )}

                {message.limitations.length > 0 && (
                  <ul className="mt-2 space-y-0.5 rounded-lg bg-amber-50 px-2.5 py-1.5 text-[11px] text-amber-700 dark:bg-amber-950/30 dark:text-amber-400">
                    {message.limitations.map((limitation) => (
                      <li key={limitation}>· {limitation}</li>
                    ))}
                  </ul>
                )}

                {message.status === 'done' && message.content && (
                  <div className="mt-2 flex items-center justify-between gap-2 border-t border-neutral-100 pt-1.5 text-[10px] text-neutral-400 dark:border-neutral-800 dark:text-neutral-500">
                    <span className="font-mono">{message.modelName || 'AI'}</span>
                    <button
                      type="button"
                      data-save-note={message.id}
                      onClick={() => void handleSaveNote(message)}
                      disabled={savingNoteId === message.id || message.noteSaved}
                      className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 font-medium text-neutral-500 hover:bg-neutral-100 hover:text-fox-darkOrange disabled:opacity-70 dark:text-neutral-400 dark:hover:bg-neutral-800"
                    >
                      {message.noteSaved ? (
                        <>
                          <Check className="h-3 w-3 text-emerald-500" />
                          {t('已保存为笔记')}
                        </>
                      ) : (
                        <>
                          <Bookmark className="h-3 w-3" />
                          {t('保存为笔记')}
                        </>
                      )}
                    </button>
                  </div>
                )}
                {message.noteError && (
                  <p className="mt-1 text-[11px] text-red-600 dark:text-red-400">
                    {message.noteError}
                  </p>
                )}
              </div>
            )}
          </div>
        ))}
      </div>

      <div className="border-t border-neutral-200 p-2.5 dark:border-neutral-800">
        <div className="mb-1.5 flex flex-wrap items-center gap-1.5 text-[11px] text-neutral-500 dark:text-neutral-400">
          <label className="inline-flex items-center gap-1">
            <span>{t('回答深度')}</span>
            <select
              data-answer-level="true"
              value={answerLevel}
              onChange={(event) => setAnswerLevel(event.target.value as AnswerLevel)}
              disabled={!canAsk}
              className="rounded-md border border-neutral-200 bg-white px-1.5 py-0.5 text-[11px] text-neutral-700 outline-none focus:border-fox-orange disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
            >
              {ANSWER_LEVEL_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {t(option.labelKey)}
                </option>
              ))}
            </select>
          </label>
          <label className="inline-flex items-center gap-1">
            <span>{t('检索范围')}</span>
            <select
              data-page-scope="true"
              value={scopeMode}
              onChange={(event) => {
                setScopeMode(event.target.value as PageScopeMode);
                setScopeError(null);
              }}
              disabled={!canAsk}
              className="rounded-md border border-neutral-200 bg-white px-1.5 py-0.5 text-[11px] text-neutral-700 outline-none focus:border-fox-orange disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
            >
              <option value="full">{t('全文')}</option>
              <option value="current">{t('当前页')}</option>
              <option value="custom">{t('指定页码')}</option>
            </select>
          </label>
          {scopeMode === 'current' && (
            <span data-page-scope-current="true" className="text-[11px] text-neutral-400">
              {t('第 {page} 页', { page: currentPage })}
            </span>
          )}
          {scopeMode === 'custom' && (
            <input
              data-page-scope-input="true"
              value={pageInput}
              onChange={(event) => {
                setPageInput(event.target.value);
                setScopeError(null);
              }}
              placeholder={t('例如：1-3, 5')}
              disabled={!canAsk}
              className="w-28 rounded-md border border-neutral-200 bg-white px-1.5 py-0.5 text-[11px] text-neutral-700 outline-none focus:border-fox-orange disabled:opacity-50 dark:border-neutral-700 dark:bg-neutral-900 dark:text-neutral-200"
            />
          )}
        </div>
        {scopeError && (
          <p role="alert" className="mb-1.5 text-[11px] text-red-600 dark:text-red-400">
            {scopeError}
          </p>
        )}
        <div className="flex items-end gap-1.5 rounded-xl border border-neutral-200 bg-neutral-50/60 px-2.5 py-2 focus-within:border-fox-orange dark:border-neutral-700 dark:bg-neutral-900/40">
          <textarea
            ref={inputRef}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                void handleSend();
              }
            }}
            rows={2}
            placeholder={t('就这篇文档提问…')}
            disabled={!sessionId || creatingSession || Boolean(sessionError) || !canAsk}
            className="min-h-[2.5rem] flex-1 resize-none bg-transparent text-xs text-neutral-800 outline-none placeholder:text-neutral-400 disabled:opacity-60 dark:text-neutral-100"
          />
          {streaming ? (
            <button
              type="button"
              onClick={handleStop}
              title={t('停止生成')}
              className="inline-flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-neutral-200 text-neutral-700 hover:bg-neutral-300 dark:bg-neutral-700 dark:text-neutral-200"
            >
              <Square className="h-3.5 w-3.5" />
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void handleSend()}
              disabled={!draft.trim() || !sessionId || creatingSession || !canAsk}
              title={t('发送')}
              className="inline-flex h-8 w-8 flex-shrink-0 items-center justify-center rounded-lg bg-fox-orange text-white hover:bg-fox-darkOrange disabled:opacity-40"
            >
              <Send className="h-3.5 w-3.5" />
            </button>
          )}
        </div>
      </div>
    </div>
  );
};

export default PdfChatPanel;
