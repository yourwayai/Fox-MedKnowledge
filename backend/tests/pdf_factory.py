"""Synthetic PDF builder for tests (no extra dependencies, deterministic bytes)."""

from __future__ import annotations

from typing import Any


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def build_pdf(
    *,
    pages: list[dict[str, Any]] | None = None,
    title: str | None = None,
    **defaults: Any,
) -> bytes:
    """Build a minimal valid PDF.

    Each page spec supports ``page_size`` (w, h), ``rotate`` (0/90/180/270) and
    ``lines`` (list of {text, x, y, font_size}) or shortcut keys ``text``, ``x``,
    ``y``, ``font_size``. Content coordinates use PDF bottom-left origin.
    """
    if pages is None:
        pages = [dict(defaults)]

    catalog_no, pages_no, font_no = 1, 2, 3
    first_page_no = 4
    objects: dict[int, bytes] = {}

    kids: list[str] = []
    for index, spec in enumerate(pages):
        width, height = spec.get("page_size", (300, 400))
        rotate = int(spec.get("rotate", 0))
        page_no = first_page_no + 2 * index
        content_no = page_no + 1
        kids.append(f"{page_no} 0 R")

        lines = spec.get("lines")
        if lines is None:
            lines = [
                {
                    "text": spec.get("text", "Hello Fox"),
                    "x": spec.get("x", 50),
                    "y": spec.get("y", 300),
                    "font_size": spec.get("font_size", 12),
                }
            ]
        parts = []
        for line in lines:
            size = line.get("font_size", 12)
            parts.append(
                f"BT /F1 {size} Tf {line.get('x', 50)} {line.get('y', 300)} Td "
                f"({_escape(str(line['text']))}) Tj ET"
            )
        stream = "\n".join(parts).encode("latin-1")
        objects[page_no] = (
            f"<< /Type /Page /Parent {pages_no} 0 R /MediaBox [0 0 {width} {height}] "
            f"/Rotate {rotate} /Resources << /Font << /F1 {font_no} 0 R >> >> "
            f"/Contents {content_no} 0 R >>"
        ).encode()
        objects[content_no] = (
            b"<< /Length "
            + str(len(stream)).encode()
            + b" >>\nstream\n"
            + stream
            + b"\nendstream"
        )

    objects[catalog_no] = f"<< /Type /Catalog /Pages {pages_no} 0 R >>".encode()
    objects[pages_no] = (
        f"<< /Type /Pages /Kids [{' '.join(kids)}] /Count {len(pages)} >>".encode()
    )
    objects[font_no] = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"

    info_ref = ""
    if title is not None:
        info_no = first_page_no + 2 * len(pages)
        objects[info_no] = f"<< /Title ({_escape(title)}) >>".encode()
        info_ref = f"/Info {info_no} 0 R"

    max_no = max(objects)
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for number in range(1, max_no + 1):
        offsets[number] = len(out)
        out += f"{number} 0 obj\n".encode() + objects[number] + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {max_no + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for number in range(1, max_no + 1):
        out += f"{offsets[number]:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {max_no + 1} /Root {catalog_no} 0 R {info_ref} >>\n"
        f"startxref\n{xref_pos}\n%%EOF\n"
    ).encode()
    return bytes(out)
