export type AnswerLevel = 'beginner' | 'undergraduate' | 'graduate' | 'expert';
export type PageScopeMode = 'full' | 'current' | 'custom';

export const ANSWER_LEVEL_OPTIONS: Array<{ value: AnswerLevel; labelKey: string }> = [
  { value: 'beginner', labelKey: '入门' },
  { value: 'undergraduate', labelKey: '本科' },
  { value: 'graduate', labelKey: '研究生' },
  { value: 'expert', labelKey: '专家' },
];

export const MAX_PAGE_SCOPE_ENTRIES = 200;

export interface PageScopeResult {
  page_scope?: number[];
  error: boolean;
}

/**
 * Parse a page-scope input such as "1-3, 5" into a sorted unique page list.
 * Mirrors the backend ChatQuestionRequest.page_scope constraints (>=1, <=200 entries).
 */
export function parsePageScopeInput(input: string): PageScopeResult {
  const trimmed = input.trim();
  if (!trimmed) return { error: false };
  const tokens = trimmed.split(/[,，、;；\s]+/).filter(Boolean);
  const pages = new Set<number>();
  for (const token of tokens) {
    const range = token.match(/^(\d+)\s*[-~–—]\s*(\d+)$/);
    if (range) {
      const start = Number(range[1]);
      const end = Number(range[2]);
      if (!Number.isInteger(start) || !Number.isInteger(end) || start < 1 || end < start) {
        return { error: true };
      }
      if (end - start + 1 > MAX_PAGE_SCOPE_ENTRIES) return { error: true };
      for (let page = start; page <= end; page += 1) {
        pages.add(page);
        if (pages.size > MAX_PAGE_SCOPE_ENTRIES) return { error: true };
      }
      continue;
    }
    if (/^\d+$/.test(token)) {
      const page = Number(token);
      if (page < 1) return { error: true };
      pages.add(page);
      if (pages.size > MAX_PAGE_SCOPE_ENTRIES) return { error: true };
      continue;
    }
    return { error: true };
  }
  return { error: false, page_scope: [...pages].sort((a, b) => a - b) };
}

export function resolvePageScope(
  mode: PageScopeMode,
  currentPage: number,
  customInput: string
): PageScopeResult {
  if (mode === 'full') return { error: false };
  if (mode === 'current') {
    const page = Math.max(1, Math.floor(currentPage) || 1);
    return { error: false, page_scope: [page] };
  }
  const parsed = parsePageScopeInput(customInput);
  if (parsed.error) return { error: true };
  if (!parsed.page_scope || parsed.page_scope.length === 0) return { error: true };
  return parsed;
}

export interface ChatCapabilityInput {
  ragSupported: boolean;
  providersKnown: boolean;
  hasChatProvider: boolean;
  hasEmbeddingProvider: boolean;
}

export type ChatCapabilityState =
  | 'ready'
  | 'rag_unavailable'
  | 'missing_chat'
  | 'missing_embedding'
  | 'missing_both';

export function resolveChatCapability(input: ChatCapabilityInput): ChatCapabilityState {
  if (!input.ragSupported) return 'rag_unavailable';
  if (!input.providersKnown) return 'ready';
  if (!input.hasChatProvider && !input.hasEmbeddingProvider) return 'missing_both';
  if (!input.hasChatProvider) return 'missing_chat';
  if (!input.hasEmbeddingProvider) return 'missing_embedding';
  return 'ready';
}
