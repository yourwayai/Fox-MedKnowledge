import { create } from 'zustand';

export interface CitationTarget {
  documentId: string;
  pageNumber: number;
  blockId: string | null;
  bbox: number[] | null;
  quote?: string;
  /** Monotonic token so re-clicking the same citation re-triggers the jump. */
  nonce: number;
}

interface PdfWorkspaceState {
  openDocumentId: string | null;
  citation: CitationTarget | null;
  openDocument: (documentId: string | null) => void;
  focusCitation: (target: Omit<CitationTarget, 'nonce'>) => void;
  clearCitation: () => void;
}

/**
 * Shared state between the lazily loaded PDF reader and PDF chat panel so a
 * clicked citation can jump the reader to the cited page and highlight its bbox.
 */
export const usePdfWorkspaceStore = create<PdfWorkspaceState>((set) => ({
  openDocumentId: null,
  citation: null,
  openDocument: (documentId) =>
    set({ openDocumentId: documentId, citation: null }),
  focusCitation: (target) =>
    set({ citation: { ...target, nonce: Date.now() } }),
  clearCitation: () => set({ citation: null }),
}));
