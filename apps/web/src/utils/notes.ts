import type { ActiveDocument } from '../types';
import type { NoteInfo } from '../services/api/types';
import { computeContentHash } from './contextExtractor';

/** Convert a saved backend note into a read-only document opened in MarkdownReader. */
export function noteToActiveDocument(note: NoteInfo): ActiveDocument {
  const title = note.title.trim() || 'Study note';
  return {
    id: `note:${note.id}`,
    name: `${title}.md`,
    content: note.content_md,
    contentHash: computeContentHash(note.content_md),
    scrollProgress: 0,
    scrollTop: 0,
  };
}

export function formatNoteDate(iso: string | null | undefined): string {
  if (!iso) return '';
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return date.toLocaleString();
}

export function noteCitationCount(note: NoteInfo): number {
  if (!Array.isArray(note.source_refs)) return 0;
  return note.source_refs.length;
}
