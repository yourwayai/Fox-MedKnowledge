import type { CitationInfo } from '../services/api/types';

export interface NoteSourceRef {
  document_id?: string | null;
  page_number?: number | null;
  block_id?: string | null;
  quote?: string | null;
  bbox?: number[] | null;
}

export interface QaNoteInput {
  documentTitle?: string;
  question: string;
  answer: string;
  citations?: Array<Pick<CitationInfo, 'index' | 'document_id' | 'page_number' | 'block_id' | 'quote' | 'bbox'>>;
  limitations?: string[];
}

/** Build a Markdown study note from a Q&A turn (and optional page citations). */
export function buildQaNoteMarkdown(input: QaNoteInput): string {
  const question = input.question.trim();
  const answer = input.answer.trim();
  const titleSource = question || input.documentTitle || 'Study note';
  const title = titleSource.length > 80 ? `${titleSource.slice(0, 77)}...` : titleSource;
  const lines: string[] = [`# ${title}`, ''];

  if (input.documentTitle) {
    lines.push(`> Source: ${input.documentTitle}`, '');
  }

  lines.push('## Question', '', question || '(empty)', '', '## Answer', '', answer || '(empty)');

  const citations = input.citations ?? [];
  if (citations.length > 0) {
    lines.push('', '## Citations', '');
    for (const citation of citations) {
      const quote = (citation.quote || '').replace(/\s+/g, ' ').trim();
      const parts = [`[${citation.index}] Page ${citation.page_number}`];
      if (quote) parts.push(`"${quote}"`);
      lines.push(`- ${parts.join(' · ')}`);
    }
  }

  if (input.limitations && input.limitations.length > 0) {
    lines.push('', '## Limitations', '');
    for (const limitation of input.limitations) {
      lines.push(`- ${limitation}`);
    }
  }

  return `${lines.join('\n').trimEnd()}\n`;
}

export function buildNoteSourceRefs(citations: QaNoteInput['citations']): NoteSourceRef[] {
  return (citations ?? []).map((citation) => ({
    document_id: citation.document_id,
    page_number: citation.page_number,
    block_id: citation.block_id,
    quote: citation.quote,
    bbox: citation.bbox,
  }));
}
