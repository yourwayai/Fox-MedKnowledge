import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import * as pdfjsLib from 'pdfjs-dist';
// Bundle the PDF.js worker locally through Vite (never a CDN URL).
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import {
  AlertCircle,
  ArrowLeft,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  FlaskConical,
  List,
  Loader2,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';

import { useI18n } from '../../i18n/useI18n';
import { documentFileUrl } from '../../services/api/client';
import {
  useDocument,
  useDocumentBlocks,
  useDocumentPage,
  useDocumentStructures,
} from '../../services/api/queries';
import { usePdfWorkspaceStore } from '../../store/pdfWorkspaceStore';
import { scaleBboxToViewport } from '../../utils/bbox';
import StructureDrawer from '../chemistry/StructureDrawer';

pdfjsLib.GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

interface PdfReaderProps {
  documentId: string;
  onBack: () => void;
}

const MIN_ZOOM = 0.5;
const MAX_ZOOM = 3;
const ZOOM_STEP = 0.1;

const PdfReader: React.FC<PdfReaderProps> = ({ documentId, onBack }) => {
  const { t } = useI18n();

  const documentQuery = useDocument(documentId);
  const blocksQuery = useDocumentBlocks(documentId);
  const structuresQuery = useDocumentStructures(documentId);

  const [pdfDoc, setPdfDoc] = useState<pdfjsLib.PDFDocumentProxy | null>(null);
  const [pdfLoading, setPdfLoading] = useState(true);
  const [pdfError, setPdfError] = useState<string | null>(null);
  const [renderError, setRenderError] = useState<string | null>(null);
  const [pageNumber, setPageNumber] = useState(1);
  const [zoomFactor, setZoomFactor] = useState(1);
  const [containerWidth, setContainerWidth] = useState(0);
  const [viewportSize, setViewportSize] = useState({ width: 0, height: 0 });
  const [viewportScale, setViewportScale] = useState(1);
  const [pdfPageSize, setPdfPageSize] = useState({ width: 0, height: 0 });
  const [selectedBlockId, setSelectedBlockId] = useState<string | null>(null);
  const [showOverlay, setShowOverlay] = useState(true);
  const [showStructurePins, setShowStructurePins] = useState(true);
  const [sidebarOpen, setSidebarOpen] = useState(true);

  const containerRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const textLayerRef = useRef<HTMLDivElement>(null);

  const currentPageQuery = useDocumentPage(documentId, pageNumber);
  const documentInfo = documentQuery.data;
  const ready = !documentInfo || documentInfo.status === 'ready';
  const blocks = blocksQuery.data ?? [];
  const pageCount = pdfDoc?.numPages ?? documentInfo?.page_count ?? 0;

  const currentPageBlocks = useMemo(
    () => blocks.filter((block) => block.page_number === pageNumber),
    [blocks, pageNumber]
  );

  // ADR-0002: prefer stored page dimensions (displayed orientation, pt); fall
  // back to PDF.js' unscaled viewport, which uses the same space.
  const pageSize = useMemo(() => {
    const info = currentPageQuery.data;
    if (info && info.width > 0 && info.height > 0) {
      return { width: info.width, height: info.height };
    }
    return pdfPageSize;
  }, [currentPageQuery.data, pdfPageSize]);

  const title =
    documentInfo?.title?.trim() || documentInfo?.filename || t('未命名文档');

  const citation = usePdfWorkspaceStore((s) => s.citation);
  const citationNonce = citation?.nonce ?? 0;
  const selectedStructureId = usePdfWorkspaceStore((s) => s.selectedStructureId);
  const focusStructure = usePdfWorkspaceStore((s) => s.focusStructure);
  const clearSelectedStructure = usePdfWorkspaceStore((s) => s.clearSelectedStructure);
  const setCurrentPage = usePdfWorkspaceStore((s) => s.setCurrentPage);

  const structures = useMemo(
    () => structuresQuery.data?.items ?? [],
    [structuresQuery.data]
  );
  const currentPageStructures = useMemo(
    () =>
      structures.filter(
        (structure) =>
          structure.page_number === pageNumber &&
          Array.isArray(structure.bbox) &&
          structure.bbox.length === 4
      ),
    [structures, pageNumber]
  );
  const selectedStructure = useMemo(
    () => structures.find((structure) => structure.id === selectedStructureId) ?? null,
    [structures, selectedStructureId]
  );

  // Close the drawer if a reparse removed the selected structure.
  useEffect(() => {
    if (
      selectedStructureId &&
      structuresQuery.isSuccess &&
      !structures.some((structure) => structure.id === selectedStructureId)
    ) {
      clearSelectedStructure();
    }
  }, [selectedStructureId, structuresQuery.isSuccess, structures, clearSelectedStructure]);

  // Jump to the cited page and highlight its block/bbox when a citation is clicked.
  useEffect(() => {
    if (!citation || citation.documentId !== documentId) return;
    const targetPage =
      pageCount > 0
        ? Math.min(Math.max(1, citation.pageNumber), pageCount)
        : Math.max(1, citation.pageNumber);
    setPageNumber(targetPage);
    setShowOverlay(true);
    if (citation.blockId) {
      setSelectedBlockId(citation.blockId);
      return;
    }
    if (citation.bbox) {
      const match = blocks.find(
        (block) =>
          block.page_number === citation.pageNumber &&
          Array.isArray(block.bbox) &&
          block.bbox.length === 4 &&
          Math.abs(block.bbox[0] - citation.bbox![0]) < 1 &&
          Math.abs(block.bbox[1] - citation.bbox![1]) < 1
      );
      setSelectedBlockId(match ? match.id : null);
      return;
    }
    setSelectedBlockId(null);
  }, [citation, citationNonce, documentId, pageCount, blocks]);

  useEffect(() => {
    setCurrentPage(pageNumber);
  }, [pageNumber, setCurrentPage]);

  // Load the PDF document (lazy chunk already imported PDF.js).
  useEffect(() => {
    setPageNumber(1);
    setSelectedBlockId(null);
    setPdfError(null);
    setRenderError(null);
    if (!ready) {
      setPdfLoading(false);
      return;
    }

    let cancelled = false;
    setPdfLoading(true);
    setPdfDoc(null);
    const task = pdfjsLib.getDocument({ url: documentFileUrl(documentId) });
    task.promise
      .then((doc) => {
        if (cancelled) {
          void doc.destroy();
          return;
        }
        setPdfDoc(doc);
        setPdfLoading(false);
      })
      .catch(() => {
        if (!cancelled) {
          setPdfLoading(false);
          setPdfError(t('PDF 加载失败'));
        }
      });

    return () => {
      cancelled = true;
      void task.destroy();
    };
  }, [documentId, ready, t]);

  // Track the available width so the page fits the pane and re-renders on resize.
  useEffect(() => {
    const element = containerRef.current;
    if (!element) return;
    const update = () => setContainerWidth(element.clientWidth);
    update();
    const observer = new ResizeObserver(update);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  // Render the current page (canvas + selectable text layer).
  useEffect(() => {
    if (!pdfDoc || containerWidth <= 0) return;
    let cancelled = false;
    let renderTask: pdfjsLib.RenderTask | null = null;
    let textLayer: pdfjsLib.TextLayer | null = null;
    setRenderError(null);

    const run = async () => {
      try {
        const page = await pdfDoc.getPage(pageNumber);
        if (cancelled) return;
        const unscaled = page.getViewport({ scale: 1 });
        setPdfPageSize({ width: unscaled.width, height: unscaled.height });

        const fitWidth = Math.max(containerWidth - 32, 240);
        const baseScale = fitWidth / unscaled.width;
        const viewport = page.getViewport({ scale: baseScale * zoomFactor });
        setViewportSize({ width: viewport.width, height: viewport.height });
        setViewportScale(viewport.scale);

        const canvas = canvasRef.current;
        if (!canvas) return;
        const context = canvas.getContext('2d');
        if (!context) return;
        const dpr = Math.min(window.devicePixelRatio || 1, 2);
        canvas.width = Math.max(1, Math.floor(viewport.width * dpr));
        canvas.height = Math.max(1, Math.floor(viewport.height * dpr));
        canvas.style.width = `${Math.floor(viewport.width)}px`;
        canvas.style.height = `${Math.floor(viewport.height)}px`;

        renderTask = page.render({
          canvasContext: context,
          viewport,
          transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
        });
        await renderTask.promise;
        if (cancelled) return;

        const textContainer = textLayerRef.current;
        if (textContainer) {
          textContainer.replaceChildren();
          const textContent = await page.getTextContent();
          if (cancelled) return;
          textLayer = new pdfjsLib.TextLayer({
            textContentSource: textContent,
            container: textContainer,
            viewport,
          });
          await textLayer.render();
        }
      } catch (error) {
        const name = (error as { name?: string } | null)?.name;
        if (!cancelled && name !== 'RenderingCancelledException') {
          setRenderError(t('页面渲染失败'));
        }
      }
    };

    void run();
    return () => {
      cancelled = true;
      renderTask?.cancel();
      textLayer?.cancel();
    };
  }, [pdfDoc, pageNumber, containerWidth, zoomFactor, t]);

  const goToBlock = useCallback((blockId: string, blockPage: number) => {
    setSelectedBlockId(blockId);
    setPageNumber(blockPage);
    setShowOverlay(true);
  }, []);

  const changeZoom = (delta: number) => {
    setZoomFactor((current) => {
      const next = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, current + delta));
      return Math.round(next * 100) / 100;
    });
  };

  const pageStyle = {
    width: viewportSize.width || undefined,
    height: viewportSize.height || undefined,
    '--scale-factor': viewportScale,
  } as React.CSSProperties;

  return (
    <div className="fox-pdf-reader flex h-full min-w-0 flex-1 flex-col bg-[#F9F9F8] dark:bg-[#141416]">
      <div className="fox-pdf-header flex h-12 flex-shrink-0 items-center gap-1.5 border-b border-neutral-200 dark:border-neutral-800 px-2">
        <button
          type="button"
          onClick={onBack}
          title={t('返回文献库')}
          className="inline-flex h-8 flex-shrink-0 items-center gap-1 rounded-md px-2 text-xs font-medium text-neutral-600 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800"
        >
          <ArrowLeft className="h-4 w-4" />
          <span className="hidden sm:inline">{t('返回文献库')}</span>
        </button>

        <p
          className="min-w-0 flex-1 truncate text-sm font-semibold text-neutral-800 dark:text-neutral-100"
          title={title}
        >
          {title}
        </p>

        <div className="flex flex-shrink-0 items-center gap-0.5">
          <button
            type="button"
            onClick={() => setSidebarOpen((open) => !open)}
            title={sidebarOpen ? t('隐藏侧栏') : t('显示侧栏')}
            aria-pressed={sidebarOpen}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-neutral-600 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <List className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={() => setPageNumber((page) => Math.max(1, page - 1))}
            disabled={pageNumber <= 1}
            title={t('上一页')}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-neutral-600 hover:bg-neutral-100 disabled:opacity-30 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <ChevronLeft className="h-4 w-4" />
          </button>
          <span className="min-w-[3.5rem] text-center text-xs tabular-nums text-neutral-600 dark:text-neutral-300">
            {pageNumber} / {pageCount || '–'}
          </span>
          <button
            type="button"
            onClick={() => setPageNumber((page) => Math.min(Math.max(pageCount, 1), page + 1))}
            disabled={pageCount === 0 || pageNumber >= pageCount}
            title={t('下一页')}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-neutral-600 hover:bg-neutral-100 disabled:opacity-30 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <ChevronRight className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={() => changeZoom(-ZOOM_STEP)}
            title={t('缩小')}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-neutral-600 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <ZoomOut className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => setZoomFactor(1)}
            title={t('适应宽度')}
            className="h-8 min-w-[3rem] rounded-md px-1 text-[11px] tabular-nums text-neutral-600 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            {Math.round(zoomFactor * 100)}%
          </button>
          <button
            type="button"
            onClick={() => changeZoom(ZOOM_STEP)}
            title={t('放大')}
            className="inline-flex h-8 w-8 items-center justify-center rounded-md text-neutral-600 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800"
          >
            <ZoomIn className="h-4 w-4" />
          </button>

          <button
            type="button"
            onClick={() => setShowOverlay((visible) => !visible)}
            aria-pressed={showOverlay}
            title={t('高亮框')}
            className={`ml-1 inline-flex h-8 items-center gap-1 rounded-md px-2 text-xs font-medium transition-colors ${
              showOverlay
                ? 'bg-orange-50 text-fox-darkOrange dark:bg-orange-950/40 dark:text-fox-orange'
                : 'text-neutral-600 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800'
            }`}
          >
            {showOverlay ? <Eye className="h-4 w-4" /> : <EyeOff className="h-4 w-4" />}
            <span className="hidden lg:inline">{t('高亮框')}</span>
          </button>

          <button
            type="button"
            data-structure-pins-toggle="true"
            onClick={() => setShowStructurePins((visible) => !visible)}
            aria-pressed={showStructurePins}
            title={t('结构标记')}
            className={`inline-flex h-8 items-center gap-1 rounded-md px-2 text-xs font-medium transition-colors ${
              showStructurePins
                ? 'bg-orange-50 text-fox-darkOrange dark:bg-orange-950/40 dark:text-fox-orange'
                : 'text-neutral-600 hover:bg-neutral-100 dark:text-neutral-300 dark:hover:bg-neutral-800'
            }`}
          >
            <FlaskConical className="h-4 w-4" />
            <span className="hidden lg:inline">{t('结构标记')}</span>
            {structures.length > 0 && (
              <span className="rounded-full bg-white/70 px-1 text-[10px] tabular-nums dark:bg-neutral-900/60">
                {structures.length}
              </span>
            )}
          </button>
        </div>
      </div>

      <div className="flex min-h-0 flex-1">
        {sidebarOpen && (
          <aside className="flex w-52 flex-shrink-0 flex-col border-r border-neutral-200 dark:border-neutral-800 bg-white/70 dark:bg-[#18181B] sm:w-64">
            <div className="flex items-center justify-between border-b border-neutral-200 dark:border-neutral-800 px-3 py-2">
              <span className="text-xs font-semibold text-neutral-700 dark:text-neutral-200">
                {t('解析块')}
              </span>
              <span className="text-[11px] text-neutral-400">{blocks.length}</span>
            </div>
            <div className="flex-1 overflow-y-auto p-2">
              {blocksQuery.isLoading && (
                <p className="flex items-center gap-1.5 px-1 py-2 text-[11px] text-neutral-500 dark:text-neutral-400">
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  {t('正在加载解析块…')}
                </p>
              )}
              {!blocksQuery.isLoading && blocks.length === 0 && (
                <div className="px-1 py-2 text-[11px] leading-snug text-neutral-500 dark:text-neutral-400">
                  <p>{t('暂无解析块')}</p>
                  <p className="mt-1 text-amber-600 dark:text-amber-400">
                    {t('未提取到文本块：若该 PDF 为扫描件，当前 OCR 引擎未启用（仅支持页面预览与结构候选）。')}
                  </p>
                </div>
              )}
              {blocks.length > 0 && (
                <>
                  <p className="mb-2 px-1 text-[11px] leading-snug text-neutral-400">
                    {t('点击左侧解析块，在页面上查看对应区域')}
                  </p>
                  <ul className="space-y-1.5">
                    {blocks.map((block) => {
                      const selected = block.id === selectedBlockId;
                      return (
                        <li key={block.id}>
                          <button
                            type="button"
                            onClick={() => goToBlock(block.id, block.page_number)}
                            data-block-id={block.id}
                            className={`w-full rounded-lg border px-2 py-1.5 text-left transition-colors ${
                              selected
                                ? 'border-fox-orange bg-orange-50 dark:bg-orange-950/30'
                                : 'border-transparent hover:border-neutral-200 hover:bg-neutral-50 dark:hover:border-neutral-700 dark:hover:bg-neutral-800/60'
                            }`}
                          >
                            <span className="mb-0.5 block text-[10px] font-medium uppercase tracking-wide text-neutral-400">
                              {t('第 {page} 页', { page: block.page_number })} · {block.block_type}
                            </span>
                            <span className="line-clamp-3 block text-xs leading-snug text-neutral-700 dark:text-neutral-200">
                              {block.text_content}
                            </span>
                          </button>
                        </li>
                      );
                    })}
                  </ul>
                </>
              )}
            </div>
          </aside>
        )}

        <div ref={containerRef} className="relative min-w-0 flex-1 overflow-auto">
          {!ready && (
            <div className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-xs text-neutral-500 dark:text-neutral-400">
              <AlertCircle className="h-5 w-5 text-amber-500" />
              {t('该文档尚未解析完成')}
            </div>
          )}

          {ready && pdfLoading && (
            <div className="flex h-full items-center justify-center gap-2 text-xs text-neutral-500 dark:text-neutral-400">
              <Loader2 className="h-4 w-4 animate-spin" />
              {t('正在加载 PDF…')}
            </div>
          )}

          {ready && !pdfLoading && pdfError && (
            <div
              role="alert"
              className="flex h-full flex-col items-center justify-center gap-2 p-6 text-center text-xs text-red-600 dark:text-red-400"
            >
              <AlertCircle className="h-5 w-5" />
              {pdfError}
            </div>
          )}

          {ready && !pdfLoading && !pdfError && (
            <div className="flex min-h-full justify-center p-4">
              {renderError && (
                <p className="absolute left-1/2 top-3 z-30 -translate-x-1/2 rounded-md bg-red-50 px-3 py-1 text-xs text-red-700 shadow dark:bg-red-950/60 dark:text-red-300">
                  {renderError}
                </p>
              )}
              <div
                className="fox-pdf-page relative self-start bg-white shadow-md"
                style={pageStyle}
                data-page-number={pageNumber}
              >
                <canvas ref={canvasRef} className="block" />
                <div ref={textLayerRef} className="fox-pdf-text-layer" />
                {showOverlay &&
                  pageSize.width > 0 &&
                  viewportSize.width > 0 &&
                  currentPageBlocks.map((block) => {
                    const rect = scaleBboxToViewport(block.bbox, pageSize, viewportSize);
                    if (!rect) return null;
                    const selected = block.id === selectedBlockId;
                    return (
                      <div
                        key={block.id}
                        data-bbox-block={block.id}
                        data-bbox-selected={selected ? 'true' : 'false'}
                        className={`fox-pdf-bbox pointer-events-none absolute border-2 transition-colors ${
                          selected
                            ? 'z-20 border-fox-orange bg-orange-400/20'
                            : 'z-10 border-fox-orange/40 bg-orange-300/10'
                        }`}
                        style={{
                          left: `${rect.left}px`,
                          top: `${rect.top}px`,
                          width: `${rect.width}px`,
                          height: `${rect.height}px`,
                        }}
                      />
                    );
                  })}
                {showOverlay &&
                  (() => {
                    if (!citation || citation.documentId !== documentId) return null;
                    if (citation.pageNumber !== pageNumber || !citation.bbox) return null;
                    const selectedBlock = currentPageBlocks.find(
                      (block) => block.id === selectedBlockId
                    );
                    if (selectedBlock) return null;
                    const rect = scaleBboxToViewport(citation.bbox, pageSize, viewportSize);
                    if (!rect) return null;
                    return (
                      <div
                        data-citation-bbox="true"
                        className="fox-pdf-bbox pointer-events-none absolute z-20 border-2 border-fox-orange bg-orange-400/20"
                        style={{
                          left: `${rect.left}px`,
                          top: `${rect.top}px`,
                          width: `${rect.width}px`,
                          height: `${rect.height}px`,
                        }}
                      />
                    );
                  })()}
                {showStructurePins &&
                  pageSize.width > 0 &&
                  viewportSize.width > 0 &&
                  currentPageStructures.map((structure) => {
                    const rect = scaleBboxToViewport(structure.bbox, pageSize, viewportSize);
                    if (!rect) return null;
                    const selected = structure.id === selectedStructureId;
                    const index = structures.findIndex((item) => item.id === structure.id) + 1;
                    return (
                      <React.Fragment key={structure.id}>
                        <div
                          data-structure-bbox={structure.id}
                          data-structure-selected={selected ? 'true' : 'false'}
                          className={`fox-pdf-bbox pointer-events-none absolute border-2 border-dashed transition-colors ${
                            selected
                              ? 'z-20 border-fox-orange bg-orange-400/15'
                              : 'z-10 border-emerald-500/50 bg-emerald-400/5'
                          }`}
                          style={{
                            left: `${rect.left}px`,
                            top: `${rect.top}px`,
                            width: `${rect.width}px`,
                            height: `${rect.height}px`,
                          }}
                        />
                        <button
                          type="button"
                          data-structure-pin={structure.id}
                          data-structure-selected={selected ? 'true' : 'false'}
                          onClick={() => focusStructure(structure.id)}
                          title={t('查看结构 {index}', { index })}
                          className={`absolute z-30 inline-flex h-6 items-center gap-0.5 rounded-full border px-1.5 text-[10px] font-semibold shadow-sm transition-colors ${
                            selected
                              ? 'border-fox-orange bg-fox-orange text-white'
                              : 'border-emerald-500/60 bg-white text-emerald-700 hover:bg-emerald-50 dark:bg-neutral-900 dark:text-emerald-300'
                          }`}
                          style={{
                            left: `${Math.max(rect.left + 4, 4)}px`,
                            top: `${Math.max(rect.top + 4, 4)}px`,
                          }}
                        >
                          <FlaskConical className="h-3 w-3" />
                          {index}
                        </button>
                      </React.Fragment>
                    );
                  })}
              </div>
            </div>
          )}
        </div>

        {selectedStructure && (
          <StructureDrawer structure={selectedStructure} onClose={clearSelectedStructure} />
        )}
      </div>
    </div>
  );
};

export default PdfReader;
