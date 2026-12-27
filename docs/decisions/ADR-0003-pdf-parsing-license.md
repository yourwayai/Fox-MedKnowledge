# ADR-0003: PDF Parsing Engine & License Policy

- **Status:** Accepted
- **Date:** 2026-12-27

## Context

The initial engineering plan named PyMuPDF as the PDF parsing/rendering engine. PyMuPDF is dual-licensed under **AGPL-3.0** or a commercial Artifex license, which is incompatible with shipping Fox-MedKnowledge under **Apache-2.0** as a bundled core dependency: AGPL's network copyleft would extend to the distributed backend image. This must be settled before S1-5 rather than patched at `v0.1.0`.

## Decision

1. **Core parsing stack uses permissively licensed components only:**
   - `pdfplumber` (MIT) — page text, text lines/words, embedded image regions, top-left point coordinates, and page/crop rendering;
   - `pypdfium2` (BSD-3-Clause / Apache-2.0, bundling PDFium under BSD-3-Clause) — rendering backend used by pdfplumber;
   - `pdfminer.six` (MIT) — low-level text/layout parsing used by pdfplumber;
   - `Pillow` (MIT-CMU / HPND) — PNG encoding for previews and image crops.
2. **PyMuPDF is not a core dependency and is not shipped in the Docker image.** If it is ever offered, it must be an explicit, separately installed optional plugin with its own AGPL notice, disabled by default.
3. Parser output is encapsulated in `app/services/parsing/pdf_parser.py` as `ParsedPdf` / `ParsedPage` / `ParsedBlock` / `ParsedAsset`, and follows the coordinate contract in [ADR-0002](ADR-0002-bbox-coordinate-system.md). Additional engines can be added later behind the same output structure without changing the license position of the main pipeline.
4. Tests cover rotated pages (`/Rotate 90` and `270`: displayed dimensions + top-left bbox), page-limit enforcement, corrupted input, paragraph grouping, and image-crop extraction.

## Consequences

- The dependency tree remains compatible with Apache-2.0 distribution.
- Layout quality on complex academic PDFs is below PyMuPDF/Docling; advanced layout/table extraction can be added later as an optional, separately licensed adapter rather than in the core path.
- The release third-party license inventory must list pdfplumber, pdfminer.six, pypdfium2, PDFium, and Pillow.
