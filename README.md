<p align="center">
  <img src="docs/assets/fox-medknowledge-banner.png" alt="Fox-MedKnowledge — AI Learning Workspace for Life Sciences" width="100%" />
</p>

<p align="center">
  <img src="docs/assets/fox-medknowledge-logo.png" alt="Fox-MedKnowledge logo" width="112" />
</p>

<h1 align="center">Fox-MedKnowledge</h1>

<p align="center"><strong>An open-source, self-hosted AI learning workspace for pharmacy, medicine, chemistry, and life sciences.</strong></p>

<p align="center">
  <a href="#english">English</a> | <a href="#简体中文">简体中文</a>
</p>

<p align="center">
  <a href="https://github.com/yourwayai/Fox-MedKnowledge/actions/workflows/ci.yml"><img src="https://github.com/yourwayai/Fox-MedKnowledge/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
  <a href="https://github.com/yourwayai/Fox-MedKnowledge/releases/tag/v0.2.0"><img src="https://img.shields.io/badge/version-v0.2.0-orange.svg" alt="Version" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-Apache_2.0-blue.svg" alt="License: Apache 2.0" /></a>
</p>

<p align="center"><em>Learn from scientific documents. Understand molecular structures. Connect life-science knowledge.</em></p>

---

## English

Fox-MedKnowledge is built on top of [`yourwayai/fox`](https://github.com/yourwayai/fox) (MIT License), combining Fox's distraction-free split-pane AI reading experience with a self-hosted Python backend for PDF parsing (pdfplumber + pypdfium2), retrieval-augmented Q&A with page citations, and chemical structure recognition (optional OCSR + RDKit).

> **Educational Use Only:** Fox-MedKnowledge is **not** a clinical decision support system and does **not** provide diagnosis, prescribing, or treatment recommendations. Always verify critical information against primary literature and authoritative guidelines.

### Screenshots (captured from the real Docker Compose stack)

| Document library | PDF reader + cited Q&A (bbox highlight) | Structure review drawer |
| --- | --- | --- |
| ![Document library](docs/assets/screenshots/01-document-library.png) | ![PDF reader with citation highlight](docs/assets/screenshots/02-pdf-reader-citation.png) | ![Structure review drawer](docs/assets/screenshots/03-structure-review.png) |

The screenshots are produced by the manual `Screenshots (real Compose stack)` workflow, which starts the full 8-service stack with a deterministic mock OpenAI-compatible provider, uploads a synthetic PDF through the real UI, asks a RAG question and opens the chemistry drawer.

### Core Features (v0.2.0)

- **Self-hosted full stack**: one `docker compose up -d --build` starts Nginx + Web, FastAPI API, Celery worker, PostgreSQL 16, Redis 7, Qdrant, and S3-compatible object storage (MinIO-compatible `pgsty/silo`), verified end-to-end by the CI `compose-smoke` job.
- **PDF workspace**: streaming upload with size/MIME/magic validation, asynchronous parsing with progress and cancellation, lazy-loaded PDF.js reader with locally bundled worker, selectable text layer, page/zoom controls, parsed-block sidebar and toggleable `bbox` overlay (ADR-0002).
- **Unified provider settings**: backend-stored Chat and Embedding providers (`openai-compatible`), Fernet-encrypted API keys (masked hints only, never returned or logged), connection tests and embedding rebuild.
- **Document-grounded RAG Q&A**: deterministic chunking, Qdrant indexing scoped by user/document/model+dimension, SSE streaming (`message_start`, `citation`, `token`, `message_end`, `error`), answer level (`beginner`/`undergraduate`/`graduate`/`expert`), page scope (full document / current page / custom pages), clickable citations that jump the PDF reader to the cited page and highlight its `bbox`, prompt-injection boundaries and no-evidence fallback.
- **Chemistry loop**: heuristic chemical candidate detection (no heavy ML in the core image), RDKit validation (canonical/isomeric SMILES, InChI/InChIKey, formula, molecular weight, validation layers) and pure-SVG 2D rendering; structure pins + verification drawer with provenance labels (`Machine recognition (OCSR)` / `RDKit computed` / `User corrected`), manual SMILES correction with immutable `raw_smiles` + revision history, quick SMILES check, and “Ask AI” hand-off.
- **Optional OCSR**: DECIMER 3.0.0 (ONNX CPU, MIT code/weights) and MolScribe (PyTorch, MIT code/weights) live in optional extras and are disabled by default; an optional `ocsr-decimer` Compose profile runs DECIMER as an internal HTTP sidecar (start it with `docker compose --profile ocsr-decimer up -d --build` **and** set both `OCSR_ENGINE=http` and `OCSR_SIDECAR_URL=http://ocsr-decimer:8000` in `.env` — starting the container alone does not enable OCSR; 3–4 GB RAM, weights download on first use into the `ocsr_models` volume) so the default images stay ML-free. Failures, timeouts and low confidence degrade to `needs_review` and never break PDF parsing; post-OCSR sanity checks (unexpected metals, wildcard `*`, radicals, high charge, long SMILES) surface as structured findings in the structure drawer (ADR-0004).
- **Study notes**: save Q&A answers (with citations/limitations) as Markdown notes; a lazy Study Notes modal lists, searches, edits (title + Markdown body via PATCH), deletes and opens them in the Markdown reader; export all notes (or one document's notes) as a Markdown bundle or an Anki-importable TSV (`front<TAB>back<TAB>tags` with HTML line breaks; in Anki use File → Import, keep the field separator as **Tab**, and tick **Allow HTML in fields** so `<br>` line breaks render).
- **Bilingual UI**: complete Chinese/English interface with a persistent non-clinical disclaimer; local single-user mode with `user_id` ownership on every resource.
- **Quality gates**: Web tests/build, backend lint + PostgreSQL migration/upgrade/downgrade + pytest, Docker image Linux dependency check, and real Compose smoke — all in CI.

### Architecture

```text
Web App (apps/web: Vite + React 18 + TS + Tailwind + Zustand, derived from yourwayai/fox)
       │  REST / SSE (via Nginx same-origin /api/ proxy)
       ▼
API (backend: FastAPI)
       ├── PostgreSQL       (metadata, documents, citations, structures, jobs, notes)
       ├── Redis            (Celery broker & task queue)
       ├── S3-compatible    (Silo/MinIO or any S3 provider: PDFs, previews, crops)
       ├── Qdrant           (document embeddings)
       └── Worker           (Celery: PDF parse, candidate detection, RDKit, indexing)
```

### Quick Start

```bash
git clone https://github.com/yourwayai/Fox-MedKnowledge.git
cd Fox-MedKnowledge
cp .env.example .env
# Edit .env: replace placeholder passwords and set a valid Fernet APP_ENCRYPTION_KEY
# For production set APP_ENV=production (startup fails fast on placeholder secrets)

docker compose up -d --build
```

- Web: <http://localhost:3000>
- API docs (live): <http://localhost:8000/docs> · static schema: [`docs/api/openapi.json`](docs/api/openapi.json)
- Health: <http://localhost:8000/health>

The default Compose stack is verified by CI (`compose-smoke`): health/system info, `.mjs` MIME, upload → worker parse → blocks/assets/structures, RDKit SVG headers, manual correction, reparse carry-over, HTTP Range 206 and delete cleanup.

### Documentation

- Production deployment guide (TLS, ports, resource limits, backups, storage options): [docs/development/production-deployment.md](docs/development/production-deployment.md)
- API index & static OpenAPI schema: [docs/api/README.md](docs/api/README.md)
- Third-party licenses & attribution: [docs/development/licenses.md](docs/development/licenses.md)
- Architecture decisions: [ADR-0001](docs/decisions/ADR-0001-architecture.md) · [ADR-0002](docs/decisions/ADR-0002-bbox-coordinate-system.md) · [ADR-0003](docs/decisions/ADR-0003-pdf-parsing-license.md) · [ADR-0004](docs/decisions/ADR-0004-optional-ocsr-engines.md)
- Engineering plan & TODO: [docs/architecture/medknowledge-ai-engineering-plan.md](docs/architecture/medknowledge-ai-engineering-plan.md) · [docs/TODO.md](docs/TODO.md)
- Security & audits: [SECURITY.md](SECURITY.md) · Contributing: [CONTRIBUTING.md](CONTRIBUTING.md)
- Open-access literature baseline (v0.2.0 planning): [docs/evaluation/README.md](docs/evaluation/README.md)

### Known Limitations (v0.2.0)

- Single-user local mode only (`AUTH_MODE=local_single_user`); multi-user `accounts` mode requires the SSRF and account controls listed in `SECURITY.md`.
- OCR is a disabled placeholder: scanned PDFs without a text layer are not OCR'd; the reader shows an explicit notice and still provides page previews/structure candidates.
- Real OCSR engines are optional and disabled by default; the core image supports manual SMILES entry/correction + RDKit. DECIMER 3.0.0 CPU benchmark is recorded in ADR-0004; MolScribe weight benchmarking is pending.
- Notes support list/search/edit (title + Markdown body)/delete, opening in the Markdown reader, and Markdown / Anki TSV export; notes have no tags field yet (Anki tags are `fox-medknowledge` + `doc-<id>`).
- Complex reaction schemes, Markush/R-group, polymers, salts/mixtures and stereo-uncertain structures are outside the v0.1 accuracy promise; RDKit parsing success does not guarantee agreement with the source figure.
- Real Compose screenshots use a deterministic mock provider sidecar; no external model service is called.

### License & Attribution

Licensed under the [Apache License 2.0](LICENSE). Portions of `apps/web/` are derived from [yourwayai/fox](https://github.com/yourwayai/fox) (MIT License; see [NOTICE](NOTICE) and [THIRD_PARTY_LICENSES/fox-MIT.txt](THIRD_PARTY_LICENSES/fox-MIT.txt)).

Core PDF/chemistry dependencies (pdfplumber, pypdfium2, pdfminer.six, Pillow, RDKit) are Apache-2.0 compatible (ADR-0003); `pdfjs-dist` is bundled locally with its worker (Apache-2.0, no CDN). Optional OCSR engines (DECIMER/MolScribe) are not bundled and remain disabled until enabled explicitly (ADR-0004). The default Compose object-storage container `pgsty/silo` is a separate AGPL-3.0 service and is replaceable by any S3-compatible storage or `STORAGE_BACKEND=local`; see [docs/development/licenses.md](docs/development/licenses.md).

---

## 简体中文

**面向药学、医学、化学及生命科学专业学生的开源、自托管 AI 学习工作台。**

Fox-MedKnowledge 基于开源项目 [`yourwayai/fox`](https://github.com/yourwayai/fox)（MIT License）构建：保留 Fox 的安静分栏伴读体验、划词多维提问与隐私安全底座，并扩展面向医学与药学文献的 **PDF 解析、带页码引用的 RAG 问答、化学结构候选检测与 RDKit 校验** 以及 Docker Compose 自托管后端。

> **非临床决策声明**：本项目仅用于学习与研究辅助，**不是**临床决策支持系统，不提供诊断、处方或治疗建议。涉及临床或专业结论时，请务必核对原始文献与权威指南。

### 界面截图（来自真实 Docker Compose 全栈）

| 文献库 | PDF 阅读 + 带引用 bbox 高亮的 AI 问答 | 化学结构核验抽屉 |
| --- | --- | --- |
| ![文献库](docs/assets/screenshots/01-document-library.png) | ![PDF 阅读与引用高亮](docs/assets/screenshots/02-pdf-reader-citation.png) | ![结构核验抽屉](docs/assets/screenshots/03-structure-review.png) |

截图由手动触发的 `Screenshots (real Compose stack)` 工作流采集：启动完整 8 服务栈与确定性 mock OpenAI 兼容服务，通过真实界面上传合成 PDF、提问并打开结构核验抽屉。

### 核心功能（v0.2.0）

- **完整自托管栈**：`docker compose up -d --build` 启动 Nginx + Web、FastAPI API、Celery Worker、PostgreSQL 16、Redis 7、Qdrant 与 S3 兼容对象存储（`pgsty/silo`，兼容 MinIO），并由 CI `compose-smoke` 真实全链路验证。
- **PDF 文献工作台**：流式上传与大小/MIME/文件头校验、异步解析进度与取消、懒加载 PDF.js 阅读器（本地打包 Worker、文本层选择、翻页/缩放）、解析块侧栏与可开关 `bbox` 叠加层（ADR-0002）。
- **统一 Provider 配置**：后端统一管理 Chat / Embedding 配置（`openai-compatible`），API Key 使用 Fernet 加密入库，仅返回掩码提示且不写日志；支持连接测试与向量索引重建。
- **带引用文献问答（RAG）**：确定性分块、按用户/文档/模型+维度隔离的 Qdrant 索引、SSE 流式输出（`message_start`、`citation`、`token`、`message_end`、`error`）、回答深度（入门/本科/研究生/专家）、检索范围（全文/当前页/指定页码）、点击引用卡片跳转 PDF 页面并高亮 `bbox`、Prompt Injection 边界与无依据兜底。
- **核心化学闭环**：启发式化学结构候选检测（核心镜像不引入重 ML 模型）、RDKit 校验（规范化/立体化学 SMILES、InChI/InChIKey、分子式、分子量、校验分层）与纯矢量 SVG 渲染；结构 Pins + 核验抽屉明确区分 `机器识别 (OCSR)` / `RDKit 计算` / `用户已修正`，人工修正保留不可变 `raw_smiles` 与修订历史，支持快速 SMILES 校验与「询问 AI 解释该结构」。
- **可选 OCSR 引擎**：DECIMER 3.0.0（ONNX CPU，代码/默认权重 MIT）与 MolScribe（PyTorch，代码/权重 MIT）位于可选 extra 且默认禁用；可选 `ocsr-decimer` Compose profile 将 DECIMER 作为内网 HTTP sidecar 常驻（`docker compose --profile ocsr-decimer up -d --build` 启动，同时必须在 `.env` 配置 `OCSR_ENGINE=http` 与 `OCSR_SIDECAR_URL=http://ocsr-decimer:8000` 才会接通，只启容器不会自动生效；建议 3–4 GB 内存，权重首次调用下载到 `ocsr_models` 卷），默认镜像保持零 ML；引擎缺失、失败、超时或低置信度只标记 `needs_review`，不影响 PDF 解析；OCSR 后置合理性检查（未提及的金属、占位 `*`、自由基、高电荷、超长 SMILES）以结构化提示展示在结构抽屉（ADR-0004）。
- **学习笔记**：将问答（含引用与局限说明）保存为 Markdown 笔记；懒加载「学习笔记」弹窗支持列表、搜索、编辑（标题 + Markdown 正文，PATCH 保存）、删除，并在 Markdown 伴读中复用 `MarkdownReader` 查看；支持导出全部笔记（或按文档筛选）为 Markdown 合集或可直接导入 Anki 的 TSV（`正面<TAB>背面<TAB>标签`，换行转 `<br>`，标签 `fox-medknowledge` / `doc-<id>`；Anki 导入时字段分隔符选 **Tab**，并勾选 **Allow HTML in fields** 才能把 `<br>` 渲染为换行）。
- **双语与安全**：完整中英文界面与常驻非临床提示条；默认单用户模式，所有资源均按 `user_id` 校验归属。
- **质量门禁**：Web 测试/构建、后端 lint + PostgreSQL 迁移升降级 + pytest、Docker 镜像 Linux 依赖检查、真实 Compose 冒烟全部纳入 CI。

### 快速启动

```bash
git clone https://github.com/yourwayai/Fox-MedKnowledge.git
cd Fox-MedKnowledge
cp .env.example .env
# 编辑 .env：替换示例密码，并设置有效的 Fernet APP_ENCRYPTION_KEY
# 生产环境请设置 APP_ENV=production（占位密钥将直接拒绝启动）

docker compose up -d --build
```

- Web 工作台：<http://localhost:3000>
- API 文档（运行中）：<http://localhost:8000/docs> · 静态 schema：[`docs/api/openapi.json`](docs/api/openapi.json)
- 健康检查：<http://localhost:8000/health>

默认 Compose 栈已由 CI `compose-smoke` 验证：健康检查/系统能力、`.mjs` MIME、上传 → Worker 解析 → blocks/assets/structures、RDKit SVG 响应头、人工修正、重解析保留修订、HTTP Range 206 与删除清理。

### 详细文档

- 生产化部署指南（TLS、端口隔离、资源限制、备份恢复、对象存储替代）：[docs/development/production-deployment.md](docs/development/production-deployment.md)
- API 索引与静态 OpenAPI：[docs/api/README.md](docs/api/README.md)
- 第三方许可证与归属汇总：[docs/development/licenses.md](docs/development/licenses.md)
- 架构决策记录：[ADR-0001](docs/decisions/ADR-0001-architecture.md) · [ADR-0002](docs/decisions/ADR-0002-bbox-coordinate-system.md) · [ADR-0003](docs/decisions/ADR-0003-pdf-parsing-license.md) · [ADR-0004](docs/decisions/ADR-0004-optional-ocsr-engines.md)
- 工程实施方案与任务清单：[docs/architecture/medknowledge-ai-engineering-plan.md](docs/architecture/medknowledge-ai-engineering-plan.md) · [docs/TODO.md](docs/TODO.md)
- 安全说明与审计记录：[SECURITY.md](SECURITY.md) · 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md)
- 开放获取文献基线评估（v0.2.0 规划输入）：[docs/evaluation/README.md](docs/evaluation/README.md)

### 已知边界（v0.2.0）

- 仅支持单用户本地模式（`AUTH_MODE=local_single_user`）；多用户 `accounts` 模式需先补齐 `SECURITY.md` 中列出的 SSRF 与账号控制。
- OCR 为禁用占位能力：无文本层的扫描版 PDF 不会被 OCR，阅读器会给出明确提示，仍可查看页面预览与结构候选。
- 真实 OCSR 引擎为可选且默认禁用；核心镜像支持手动输入/修正 SMILES + RDKit。DECIMER 3.0.0 CPU 实测已记录在 ADR-0004，MolScribe 权重实测待后续补充。
- 笔记支持列表、搜索、编辑（标题 + Markdown 正文）、删除、在伴读中打开，以及 Markdown / Anki TSV 导出；笔记暂无独立标签字段（Anki 标签固定为 `fox-medknowledge` + `doc-<id>`）。
- 复杂反应路线、Markush/R-group、聚合物、盐/混合物与立体化学不确定结构不在 v0.1 准确性承诺内；RDKit 解析成功不代表与原图完全一致。
- 真实 Compose 截图使用确定性 mock 模型 sidecar，不调用外部模型服务。

### 开源协议与致谢

本项目采用 [Apache License 2.0](LICENSE)。`apps/web/` 中源自 [yourwayai/fox](https://github.com/yourwayai/fox) 的代码遵循原 MIT License，详见 [NOTICE](NOTICE) 与 [THIRD_PARTY_LICENSES/fox-MIT.txt](THIRD_PARTY_LICENSES/fox-MIT.txt)。

核心 PDF/化学依赖（pdfplumber、pypdfium2、pdfminer.six、Pillow、RDKit）均为 Apache-2.0 兼容许可（ADR-0003）；`pdfjs-dist` 本地打包（Apache-2.0，不依赖 CDN）。可选 OCSR 引擎（DECIMER / MolScribe）不随核心镜像分发且默认禁用（ADR-0004）。默认 Compose 中的对象存储容器 `pgsty/silo` 为独立 AGPL-3.0 服务，可替换为任意 S3 兼容存储或 `STORAGE_BACKEND=local`；详见 [docs/development/licenses.md](docs/development/licenses.md)。
