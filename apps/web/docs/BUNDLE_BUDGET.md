# 生产包体积预算（Bundle Budget）

> 记录 **Task 22** 之后的生产构建体积基线，并由 `scripts/check-bundle-budget.mjs`（`npm run build:budget`）在本地与 CI 中强制校验。

## 度量口径

- 数据来源：`npm run build` 产出的 `dist/`（Vite 6 + Rollup）。
- 体积口径：**gzip level 9 字节数**，与 `vite build` 打印的 `gzip:` 数字一致，单位 KB（1024 进制）。
- 分类：
  - **first-load（首屏）**：`dist/index.html` 中的入口 `<script type="module" src>` 与 `<link rel="modulepreload">` 所引用的 JS。
  - **eager（随首屏静态依赖一起加载）**：非惰性的 `vendor-*` chunk。
  - **lazy（按需加载）**：Mermaid 自身动态 `import()` 出的图表运行时（`elk-*`、`mermaid.core-*`、`cytoscape*`、`*Diagram-*` 等），仅在文档出现对应图表时请求。

## 当前基线（v0.2.0 · Task 22 后）

| 指标 | 改前（Task 21） | 改后（Task 22） | 预算（KB gz） | 说明 |
| :--- | ---: | ---: | ---: | :--- |
| 入口 `index-*.js` | 904 KB raw / **272 KB gz** | 369 KB raw / **104.9 KB gz** | 130 | 目标 ~150 KB gz 内，已达成 |
| 首屏 JS（entry + 4 个 vendor chunk） | 272 KB gz（1 个 chunk） | **271.2 KB gz**（5 个 chunk） | 320 | 总量基本持平，但入口 chunk 已瘦身、vendor 可跨版本长期缓存 |
| `vendor-katex-*.js` | （在 index 内） | 256 KB raw / **75.7 KB gz** | ≤ 110（eager） | 含 rehype-katex 静态引用的 KaTeX |
| `vendor-markdown-*.js` | （在 index 内） | 196 KB raw / **61.3 KB gz** | ≤ 110（eager） | react-markdown + remark/rehype/micromark/mdast/hast 管线 |
| `vendor-prism-*.js` | （在 index 内） | 49 KB raw / **17.0 KB gz** | ≤ 110（eager） | 语法高亮（含 11 种语言） |
| `vendor-dompurify-*.js` | （在 index 内） | 31 KB raw / **12.1 KB gz** | ≤ 110（eager） | Mermaid SVG 净化 |
| `index-*.css` + `vendor-katex-*.css` | 82 KB raw / 17.0 KB gz（合并） | 17.3 KB gz（9.1 + 7.8） | — | KaTeX 字体样式独立出 chunk |
| 最大 lazy chunk `elk-*.js` | 1.5 MB raw / 451 KB gz | 1.5 MB raw / **451.2 KB gz** | 500（lazy cap） | Mermaid 自带动态 import，仅 ELK 布局时加载 |
| `mermaid.core-*.js`（lazy） | 653 KB raw / 151 KB gz | 638 KB raw / **151.5 KB gz** | 500 | 首个 Mermaid 图表出现时才加载 |
| `cytoscape.esm-*.js`（lazy） | 441 KB raw / 141 KB gz | **140.8 KB gz** | 500 | 仅 architecture 等基于 cytoscape 的图表使用 |
| 全部 JS（66 个文件） | 66 个文件 / 1696 KB gz | **1681.2 KB gz** | 1800 | — |

> 说明：分 chunk 不改变懒加载总量（Mermaid 图表全部仍是按需加载），核心收益是 **入口 chunk 从 272 KB gz 降到 105 KB gz**，并且 `vendor-*` 在应用代码变更时可继续命中缓存。
>
> 增量记录（Task 15，2026-12-17）：窄屏布局适配（容器查询 CSS + 移动端标签栏）使入口变为 **105.4 KB gz**、首屏 JS **271.7 KB gz**、全部 JS **1681.7 KB gz**，仍在全部预算内；`npm run build:budget` 通过。
>
> 增量记录（v0.2.5 · 双语界面 i18n）：完整英文词典（`src/i18n/en.ts`，415 条）+ 轻量 `t()` 运行时使入口变为 **126.1 KB gz**（raw 437.6 KB）、首屏 JS **292.3 KB gz**、全部 JS **1703.2 KB gz**，全部仍在预算内（入口 130 / 首屏 320 / 总量 1800）。
> 同时修正了预算校验器的一个既有问题：此前入口 `index-*.js` 会同时被 `entryJsGz`（130）和 `eagerChunkGz`（110）检查，导致 v0.2.4 基线（入口 **112.9 KB gz**，尚未包含 i18n）就已失败。现入口仅由 `entryJsGz` 约束，`eagerChunkGz` 只约束入口之外的 eager chunk（如 `vendor-*`）；已补充对应单测断言。
>
> 增量记录（Sprint 4 最小 UI 收口 · 笔记 / 问答范围与深度 / 能力提示）：`NotesModal` 懒加载（7.16 KB raw / **2.51 KB gz**），`PdfChatPanel` 增加 `answer_level`、`page_scope` 与能力提示后为 **5.86 KB gz**（lazy）；入口 **123.5 KB gz**（预算 130），首屏 JS **289.8 KB gz**（预算 320），`PdfReader` **112.8 KB gz**（lazy），全部 JS **1853.7 KB gz**（76 个文件，预算 2000）。`lazyPrefixes` 增加 `NotesModal-`。
>
> 增量记录（S3-7 ~ S3-9 · 化学结构 Pins 与核验抽屉）：结构抽屉 `StructureDrawer` 与 API/状态扩展全部位于懒加载的 `PdfReader` / `PdfWorkspace` 链路中，入口未引入新依赖。重解析确认提示仅复用既有 `DocumentLibrary` 逻辑。入口 **122.3 KB gz**（预算 130），首屏 JS **288.5 KB gz**（预算 320），`PdfReader-*.js` **112.5 KB gz**（lazy，预算 500），全部 JS **1847.9 KB gz**（75 个文件，预算 2000）。
>
> 增量记录（S2-7 ~ S2-12 · 前端接入后端 Provider / PDF 问答引用 / 笔记）：`SettingsModal`、`DiffPatchModal`、`PromptPreviewModal` 改为 `React.lazy` 按需加载，`PdfChatPanel`（PDF 文献问答）与 `pdfWorkspaceStore` 也独立成 lazy chunk。入口变为 **121.3 KB gz**（较上轮 128.6 下降 7.3 KB，预算 130），首屏 JS **287.5 KB gz**（预算 320）。新增 lazy chunk：`SettingsModal-*.js` 8.7 KB gz、`DiffPatchModal-*.js` 5.2 KB gz、`PromptPreviewModal-*.js` 3.4 KB gz、`PdfChatPanel-*.js` 4.2 KB gz、`pdfWorkspaceStore-*.js` 0.2 KB gz；`PdfWorkspace` 16.4 KB gz、`PdfReader` 108.7 KB gz。全部 JS **1842.5 KB gz**（75 个文件，预算 2000）。`lazyPrefixes` 增加 `PdfChatPanel-`、`pdfWorkspaceStore-`、`SettingsModal-`、`DiffPatchModal-`、`PromptPreviewModal-`。
>
> 增量记录（S1-7 ~ S1-11 · PDF 文献库与阅读器）：新增顶栏（品牌 + Markdown/PDF 模式切换 + 非临床决策提示条）使入口变为 **128.6 KB gz**（预算 130，接近上限，后续再加首屏代码需先瘦身）；首屏 JS **294.8 KB gz**（5 个 chunk，预算 320）。PDF 工作区完全按需加载：`PdfWorkspace-*.js` **17.3 KB gz**（文献库 + React Query）与 `PdfReader-*.js` **108.4 KB gz**（阅读器 + `pdfjs-dist@4.10.38`）均为 lazy chunk；PDF.js Worker 通过 Vite `?url` 本地打包为独立 `.mjs` 资源（不计入 JS 预算，无任何 CDN 依赖）。全部 JS 变为 **1828.9 KB gz**（69 个文件），因此把 `totalJsGz` 从 1800 上调到 **2000**；`lazyPrefixes` 增加 `PdfWorkspace-`、`PdfReader-`、`pdf-`。

## 分块策略（`vite.config.ts` → `build.rollupOptions.output.manualChunks`）

| chunk | 包含 | 加载时机 |
| :--- | :--- | :--- |
| `index-*.js` | 应用代码 + React/ReactDOM + zustand + lucide 图标 + 小型工具 | 首屏 |
| `vendor-katex-*.js` | `katex` | 首屏 modulepreload（Markdown 渲染需要） |
| `vendor-markdown-*.js` | `react-markdown`、`remark-*`、`rehype-*`、`micromark*`、`mdast-util-*`、`hast-util-*`、`unified`、`unist-util-*`、`vfile` 等 | 首屏 modulepreload |
| `vendor-prism-*.js` | `prismjs` + 11 种语言语法 | 首屏 modulepreload |
| `vendor-dompurify-*.js` | `dompurify` | 首屏 modulepreload |
| Mermaid 系列 | `mermaid.core-*`、`flowDiagram-*`、`elk-*`、`cytoscape*` 等 | **按需**（`import('mermaid')` 后由 Mermaid 自身动态 import） |
| `PdfWorkspace-*.js` | `DocumentLibrary`、React Query、API 客户端 | **按需**（切换到 PDF 文献库时） |
| `PdfReader-*.js` | `PdfReader` + `pdfjs-dist`（Worker 为独立 `.mjs` 资源） | **按需**（打开一篇已就绪 PDF 时） |

Mermaid 及其图表运行时**刻意不参与** `manualChunks` 分组——保持其自身动态导入图，避免把大型依赖拖进首屏。

## 预算规则（`BUNDLE_BUDGET`，KB gz）

| 字段 | 值 | 约束对象 |
| :--- | ---: | :--- |
| `entryJsGz` | 130 | 入口 `index-*.js` |
| `firstLoadJsGz` | 320 | 入口 + 所有 `modulepreload` JS 之和 |
| `eagerChunkGz` | 110 | 除入口外的非惰性 JS chunk（含 `vendor-*`）；入口仅由 `entryJsGz` 约束 |
| `lazyChunkGz` | 500 | 任意惰性 chunk（Mermaid 图表运行时、PDF 工作区） |
| `totalJsGz` | 2000 | `dist/assets` 下全部 JS 之和 |

超出任一预算 → `npm run build:budget` 退出码 1 → CI `frontend` job 失败。确需增加体积时，在同一 PR 中上调 `BUNDLE_BUDGET` 并更新本文件，说明原因。

## 复现命令

```bash
npm run build          # 产出 dist/
npm run build:budget   # 校验预算并打印 Top chunks
```

CI：`.github/workflows/build.yml` 的 `frontend` job 在 `Typecheck and Build` 之后执行 `npm run build:budget`。

## 后续可选优化（未在本次范围）

- 把 `rehype-katex` 的 KaTeX 渲染改为按需加载（需自定义异步 rehype 插件），可让首屏再少 ~76 KB gz。
- 将 Prism 语法按语言懒加载（`prismjs/components/prism-*.js` 动态 `import()`），仅高亮实际出现的语言。
- 评估把 `elkjs` 从 Mermaid 懒加载图中剥离是否可行（属于 Mermaid 内部布局注册机制，改动成本高、收益仅针对 lazy chunk，暂不做）。
