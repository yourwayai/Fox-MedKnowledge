"""Export study notes as Markdown or Anki-importable TSV.

Pure functions (no DB access) so they are easy to unit test and reuse from the
API layer. Markdown keeps the note body verbatim and appends the citation
source refs; Anki TSV emits ``front<TAB>back<TAB>tags`` per note with HTML line
breaks so Anki's plain-text importer (Tab separator, "Allow HTML in fields")
can consume it directly.
"""

from __future__ import annotations

import html
from typing import Any

from app.models import Note


def _source_ref_lines(note: Note) -> list[str]:
    lines: list[str] = []
    for ref in note.source_refs or []:
        if not isinstance(ref, dict):
            continue
        parts: list[str] = []
        page = ref.get("page_number")
        if page is not None:
            parts.append(f"Page {page}")
        quote = " ".join(str(ref.get("quote") or "").split())
        if quote:
            parts.append(f'"{quote}"')
        if parts:
            lines.append(" · ".join(parts))
    return lines


def _note_title(note: Note) -> str:
    return (note.title or "").strip() or "Untitled note"


def render_note_markdown(note: Note, *, level: int = 1) -> str:
    """Render one note as Markdown (body verbatim, sources and timestamp appended)."""
    hashes = "#" * max(1, min(level, 6))
    lines = [f"{hashes} {_note_title(note)}", "", (note.content_md or "").strip()]
    refs = _source_ref_lines(note)
    if refs:
        lines += ["", f"{'#' * min(level + 1, 6)} Sources", ""]
        lines += [f"- {line}" for line in refs]
    updated = note.updated_at.isoformat() if note.updated_at else "unknown"
    lines += ["", f"_Updated: {updated}_"]
    return "\n".join(lines).rstrip() + "\n"


def render_notes_markdown(notes: list[Note], *, exported_at: str | None = None) -> str:
    """Render a collection of notes as one Markdown document."""
    lines = ["# Fox-MedKnowledge Study Notes", ""]
    meta = [f"Notes: {len(notes)}"]
    if exported_at:
        meta.insert(0, f"Exported: {exported_at}")
    lines.append("_" + " · ".join(meta) + "_")
    lines.append("")
    if not notes:
        lines.append("_No notes._")
        return "\n".join(lines) + "\n"
    body = "\n---\n\n".join(render_note_markdown(note, level=2).rstrip() for note in notes)
    return "\n".join(lines) + "\n" + body + "\n"


def _anki_field(text: str) -> str:
    """Escape one Anki TSV field: HTML entities, no tabs/newlines (use ``<br>``)."""
    cleaned = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    escaped = html.escape(cleaned, quote=False)
    return escaped.replace("\t", "    ").replace("\n", "<br>")


def render_anki_tsv(notes: list[Note]) -> str:
    """Render notes as ``front<TAB>back<TAB>tags`` lines for Anki's text importer."""
    lines: list[str] = []
    for note in notes:
        front = _anki_field(_note_title(note))
        back_parts = [_anki_field(note.content_md)]
        refs = _source_ref_lines(note)
        if refs:
            refs_html = "<br>".join(f"- {html.escape(line, quote=False)}" for line in refs)
            back_parts.append(f"<br><br><small>Sources:<br>{refs_html}</small>")
        tags = ["fox-medknowledge"]
        document_id: Any = getattr(note, "document_id", None)
        if document_id:
            tags.append(f"doc-{str(document_id)[:8]}")
        lines.append(f"{front}\t{''.join(back_parts)}\t{' '.join(tags)}")
    return "\n".join(lines) + ("\n" if lines else "")
