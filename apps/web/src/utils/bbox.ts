/**
 * ADR-0002 bounding-box mapping.
 *
 * Backend block/asset boxes are `[x0, y0, x1, y1]` in PDF points with a
 * top-left origin, expressed in the page's *displayed* orientation (after any
 * `/Rotate`). `document_pages.width/height` are in the same coordinate space,
 * so the frontend only has to scale by `renderedSize / pageSize`.
 */

export type Bbox = [number, number, number, number];

export interface PageSize {
  width: number;
  height: number;
}

export interface BboxRect {
  left: number;
  top: number;
  width: number;
  height: number;
}

function isFiniteNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value);
}

/**
 * Scale a backend bbox onto a rendered page. Returns `null` for malformed or
 * degenerate boxes, and clamps out-of-range coordinates to the page bounds.
 */
export function scaleBboxToViewport(
  bbox: readonly number[] | null | undefined,
  page: PageSize,
  viewport: PageSize
): BboxRect | null {
  if (!Array.isArray(bbox) || bbox.length !== 4) return null;
  if (!bbox.every(isFiniteNumber)) return null;
  if (!(page.width > 0) || !(page.height > 0)) return null;
  if (!(viewport.width > 0) || !(viewport.height > 0)) return null;

  const scaleX = viewport.width / page.width;
  const scaleY = viewport.height / page.height;

  const rawLeft = Math.min(bbox[0], bbox[2]);
  const rawRight = Math.max(bbox[0], bbox[2]);
  const rawTop = Math.min(bbox[1], bbox[3]);
  const rawBottom = Math.max(bbox[1], bbox[3]);

  const left = Math.min(Math.max(rawLeft, 0), page.width) * scaleX;
  const right = Math.min(Math.max(rawRight, 0), page.width) * scaleX;
  const top = Math.min(Math.max(rawTop, 0), page.height) * scaleY;
  const bottom = Math.min(Math.max(rawBottom, 0), page.height) * scaleY;

  const width = right - left;
  const height = bottom - top;
  if (width <= 0 || height <= 0) return null;

  return { left, top, width, height };
}
