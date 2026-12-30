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

export interface PendingQuestion {
  text: string;
  /** Monotonic token so re-asking the same structure re-fills the input. */
  nonce: number;
}

interface PdfWorkspaceState {
  openDocumentId: string | null;
  currentPage: number;
  citation: CitationTarget | null;
  selectedStructureId: string | null;
  pendingQuestion: PendingQuestion | null;
  openDocument: (documentId: string | null) => void;
  setCurrentPage: (page: number) => void;
  focusCitation: (target: Omit<CitationTarget, 'nonce'>) => void;
  clearCitation: () => void;
  focusStructure: (structureId: string) => void;
  clearSelectedStructure: () => void;
  askAboutStructure: (text: string) => void;
  clearPendingQuestion: () => void;
}

/**
 * Shared state between the lazily loaded PDF reader, PDF chat panel and the
 * chemistry verification drawer: citation jumps, structure pins/drawer and
 * "ask AI about this structure" hand-off.
 */
export const usePdfWorkspaceStore = create<PdfWorkspaceState>((set) => ({
  openDocumentId: null,
  currentPage: 1,
  citation: null,
  selectedStructureId: null,
  pendingQuestion: null,
  openDocument: (documentId) =>
    set({
      openDocumentId: documentId,
      currentPage: 1,
      citation: null,
      selectedStructureId: null,
      pendingQuestion: null,
    }),
  focusCitation: (target) =>
    set({
      citation: { ...target, nonce: Date.now() },
      selectedStructureId: null,
    }),
  setCurrentPage: (page) => set({ currentPage: Math.max(1, Math.floor(page) || 1) }),
  clearCitation: () => set({ citation: null }),
  focusStructure: (structureId) => set({ selectedStructureId: structureId }),
  clearSelectedStructure: () => set({ selectedStructureId: null }),
  askAboutStructure: (text) =>
    set({ pendingQuestion: { text, nonce: Date.now() } }),
  clearPendingQuestion: () => set({ pendingQuestion: null }),
}));
