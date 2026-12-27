# ADR-0002: PDF 页面坐标系与 bbox 约定

- **Status:** Accepted
- **Date:** 2026-12-27

## Context

`document_pages` / `document_blocks` / `document_assets` / `message_citations` 的 `bbox` 同时被 S1-5 解析入库、前端 PDF.js 高亮定位和 Sprint 3 化学结构 Pins 使用。若不在 S1-1 落表前统一坐标系，后续 Sprint 2/3 必然返工。

## Decision

1. **单位**：PDF point（1 pt = 1/72 inch）。
2. **页面尺寸**：`document_pages.width/height` 存 PDF point，表示**最终显示方向**（已应用页面 `/Rotate`）的页面宽高；与 PyMuPDF `page.rect`、PDF.js viewport 在 `scale=1` 时的尺寸一致。
3. **bbox 格式**：JSON 数组 `[x0, y0, x1, y1]`，均为 PDF point；原点在页面**左上角**，x 向右、y 向下；满足 `x0 < x1`、`y0 < y1`，并裁剪到 `[0, width] × [0, height]`。
4. **解析端（S1-5）**：PyMuPDF `page.get_text("blocks")`、图片/裁剪区域坐标直接按此约定入库，不做 0–1 归一化；`parse_metadata` 记录解析器名称与版本。任何后续解析器（Docling、OCR 等）输出必须转换到此坐标系后再入库。
5. **前端换算（PDF.js）**：`scale = viewport.width / page.width`（CSS 像素），`cssX = x * scale`、`cssY = y * scale`；高亮与定位统一使用该 `scale`，不要混入 `devicePixelRatio`。
6. **引用复用**：`message_citations.bbox` 与 `document_blocks.bbox`、`document_assets.bbox` 同格式、同坐标系，可直接复用。

## Consequences

- 前端只需页面尺寸 + bbox + 当前缩放比例，无需理解 PDF 原生坐标或旋转细节。
- 存储层保持单一约定，避免同时存在“pt 坐标”和“归一化坐标”两套数据。
