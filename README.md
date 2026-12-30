# Fox-MedKnowledge

**An open-source, self-hosted AI learning workspace for pharmacy, medicine, chemistry, and life sciences.**

[English](#english) | [简体中文](#简体中文)

> Learn from scientific documents. Understand molecular structures. Connect life-science knowledge.

---

## English

Fox-MedKnowledge is built on top of [`yourwayai/fox`](https://github.com/yourwayai/fox) (MIT License), combining Fox's distraction-free split-pane AI reading experience with a self-hosted Python backend for PDF parsing (pdfplumber + pypdfium2), retrieval-augmented Q&A with page citations, and chemical structure recognition (OCSR + RDKit).

> **Educational Use Only:** Fox-MedKnowledge is **not** a clinical decision support system and does **not** provide diagnosis, prescribing, or treatment recommendations. Always verify critical information against primary literature and authoritative guidelines.

### Project Status

**Sprint 0–3 — Repository foundation, PDF workspace, RAG and core chemistry loop (`v0.1.0` in active planning/development)**

- [x] Monorepo skeleton based on `yourwayai/fox` (`apps/web`)
- [x] FastAPI backend & Celery worker skeleton (`backend`)
- [x] Pluggable adapter protocols (Storage, VectorStore, OCR, OCSR, LLM)
- [x] Docker Compose self-hosted stack with same-origin Nginx proxy
- [x] Apache License 2.0 + MIT upstream attribution (`NOTICE`)
- [x] PDF upload, document/job APIs, and pdfplumber + pypdfium2 parsing pipeline (see ADR-0003)
- [x] PDF.js reader and document library UI (lazy-loaded PDF workspace, parsed-block sidebar, toggleable bbox overlay per ADR-0002)
- [x] Provider configuration API with Fernet-encrypted API keys and connection tests (openai-compatible adapter)
- [x] Chunking, embedding, Qdrant indexing, and cited SSE Q&A with prompt-injection boundaries
- [x] Heuristic chemical structure candidate detection, RDKit validation + 2D SVG rendering, structures API with manual corrections, optional OCSR adapter skeleton (disabled by default; see ADR-0004)
- [x] Synthetic chemistry evaluation set + layered RDKit InChIKey evaluation harness; DECIMER 3.0.0 / MolScribe code & weight license verification and DECIMER CPU benchmark (see ADR-0004)
- [x] Structure pins + verification drawer UI (source labels, RDKit SVG preview, manual SMILES correction, quick SMILES check, Ask-AI hand-off)
- [x] CI `compose-smoke` job: real Docker Compose full-stack smoke (Nginx + API + worker + PostgreSQL + Redis + Qdrant + MinIO)
- [x] Sprint 4 UI closure: lazy Study Notes modal (list/search/delete/open in MarkdownReader), PDF Q&A answer level + page scope controls, capability hints for missing providers/OCSR; security regression + dependency audit; CI Actions upgraded to Node 24 releases

### Architecture

```text
Web App (apps/web: Vite + React 18 + TS + Tailwind + Zustand, derived from yourwayai/fox)
       │  REST / SSE (via Nginx same-origin /api/ proxy)
       ▼
API (backend: FastAPI)
       ├── PostgreSQL  (metadata, documents, citations, structures, jobs)
       ├── Redis       (Celery broker & task queue)
       ├── MinIO       (PDF originals, page images, structure crops)
       ├── Qdrant      (document embeddings)
       └── Worker      (Celery: PDF parse, OCR, OCSR adapters, RDKit, indexing)
```

### Repository Structure

```text
Fox-MedKnowledge/
├── apps/web/                 # Frontend workspace (derived from yourwayai/fox v0.2.5)
├── backend/                  # FastAPI API, Celery worker, adapters, tests
├── infra/nginx/              # Same-origin reverse proxy with SSE support
├── docs/
│   ├── architecture/         # Full engineering plan
│   └── decisions/            # Architecture Decision Records (ADRs)
├── examples/                 # Openly licensed sample fixtures only
├── THIRD_PARTY_LICENSES/     # Preserved upstream MIT license for Fox
├── docker-compose.yml
├── .env.example
├── Makefile
├── LICENSE                   # Apache License 2.0
└── NOTICE                    # Upstream attribution
```

### Documentation

- Engineering plan: [docs/architecture/medknowledge-ai-engineering-plan.md](docs/architecture/medknowledge-ai-engineering-plan.md)
- TODO list & milestones: [docs/TODO.md](docs/TODO.md)
- Architecture decisions: [docs/decisions/ADR-0001-architecture.md](docs/decisions/ADR-0001-architecture.md)

### Quick Start

```bash
git clone https://github.com/yourwayai/Fox-MedKnowledge.git
cd Fox-MedKnowledge
cp .env.example .env
# Edit .env and replace all placeholder passwords & Fernet encryption key

docker compose up -d --build
```

- Web: http://localhost:3000
- API docs: http://localhost:8000/docs
- Health: http://localhost:8000/health

### License & Attribution

Licensed under the [Apache License 2.0](LICENSE).

Portions of `apps/web/` are derived from [yourwayai/fox](https://github.com/yourwayai/fox) (`Copyright (c) 2026 YourWay AI`, MIT License). See [NOTICE](NOTICE) and [THIRD_PARTY_LICENSES/fox-MIT.txt](THIRD_PARTY_LICENSES/fox-MIT.txt).

Third-party parsing, OCR, and OCSR engines/models (e.g., Docling, PaddleOCR, DECIMER, MolScribe, RDKit) are optional integrations whose licenses must be checked independently. The core PDF parsing stack (pdfplumber, pypdfium2, pdfminer.six, Pillow) and RDKit (BSD-3-Clause) use Apache-2.0-compatible licenses; see ADR-0003. Optional OCSR engines (DECIMER/MolScribe) are not bundled and remain disabled until their code and weight licenses are verified (see ADR-0004). The web PDF reader bundles `pdfjs-dist` (Apache-2.0) locally, including its worker script — no CDN is used.

---

## 简体中文

**面向药学、医学、化学及生命科学专业学生的开源、自托管 AI 学习工作台。**

Fox-MedKnowledge 基于开源项目 [`yourwayai/fox`](https://github.com/yourwayai/fox)（MIT License）构建：保留 Fox 的安静分栏伴读体验、划词多维提问与隐私安全底座，并在此基础上逐步扩展面向医学与药学文献的 **PDF 解析、带页码引用的 RAG 问答、化学结构图识别（OCSR + RDKit 校验）** 与 Docker Compose 自托管后端。

> **非临床决策声明**：本项目仅用于学习与研究辅助，**不是**临床决策支持系统，不提供诊断、处方或治疗建议。涉及临床或专业结论时，请务必核对原始文献与权威指南。

### 当前进度（Sprint 0–3）

- [x] 完成 Monorepo 骨架，将 `yourwayai/fox` v0.2.5 迁入 `apps/web/`
- [x] 初始化 `backend/`（FastAPI + Celery + 配置加密与日志脱敏 + 适配器协议接口）
- [x] 配置 Docker Compose 自托管编排与 Nginx 同源 `/api/` 反代（支持 SSE 流式输出）
- [x] 配置 CI 工作流、Apache License 2.0、上游 MIT 归属声明（`NOTICE`）与工程文档
- [x] Sprint 1（后端）：PDF 上传、文档/任务 API 与 pdfplumber + pypdfium2 解析流水线
- [x] Sprint 1（前端）：PDF 文献库（上传/进度/重解析/删除确认）与懒加载 PDF.js 阅读器（解析块侧栏、缩放翻页、bbox 叠加层），顶栏品牌与非临床决策提示条
- [x] Sprint 2（后端）：加密存储 Provider 配置与连接测试、分块向量化、Qdrant 索引（按模型+维度隔离）、带引用流式问答（SSE）与防 Prompt Injection 边界
- [x] Sprint 2（前端）：统一后端 Provider 设置（懒加载 SettingsModal）、Markdown 模式经后端薄流式问答、PDF 文献问答（SSE）、引用点击反向定位 `bbox`、药学/医学领域划词预设与最小 Markdown 笔记保存
- [x] Sprint 3（核心化学闭环）：启发式结构候选检测、RDKit 校验与 2D SVG 渲染、Structures API（人工修正保留原始 SMILES 与修订记录）、PdfReader 结构 Pins 与核验抽屉、可选 OCSR 适配器骨架（默认禁用，见 ADR-0004）
- [x] Sprint 3（第二段）：合成化学评估集与分层 RDKit 评估脚本（InChIKey 连通性/立体化学分层匹配 + 候选检测 precision/recall）、DECIMER / MolScribe 代码与权重许可证核验、DECIMER 3.0.0 CPU 实测（ADR-0004）
- [x] CI `compose-smoke`：真实 Docker Compose 全栈冒烟（Nginx + API + Worker + PostgreSQL + Redis + Qdrant + MinIO）
- [x] Sprint 4 前半：最小 UI 收口（学习笔记列表/查看/搜索/删除并复用 `MarkdownReader`、PDF 问答 `answer_level` 与 `page_scope` 选择、Chat/OCSR 能力提示）；安全与回归专项（加密/畸形/超大 PDF、越权、Prompt Injection、密钥零泄漏、级联删除、固定基线）；依赖审计（npm 0 漏洞，Python 修复 cryptography/pytest，pillow 已知无修复 CVE 记录）；Actions 升至 Node 24 版本
- [ ] Sprint 4：端到端测试、安全审计、评估集与 `v0.1.0` 发布

### 详细文档

- 工程实施方案：[docs/architecture/medknowledge-ai-engineering-plan.md](docs/architecture/medknowledge-ai-engineering-plan.md)
- 任务清单与里程碑：[docs/TODO.md](docs/TODO.md)
- 架构决策记录：[docs/decisions/ADR-0001-architecture.md](docs/decisions/ADR-0001-architecture.md)
- 贡献指南：[CONTRIBUTING.md](CONTRIBUTING.md) · 安全说明：[SECURITY.md](SECURITY.md)

### 快速启动

```bash
git clone https://github.com/yourwayai/Fox-MedKnowledge.git
cd Fox-MedKnowledge
cp .env.example .env
# 编辑 .env，替换所有示例密码、APP_SECRET_KEY 与有效的 Fernet APP_ENCRYPTION_KEY

docker compose up -d --build
```

访问：
- Web 工作台：http://localhost:3000
- API 文档：http://localhost:8000/docs
- 健康检查：http://localhost:8000/health

### 开源协议与致谢

本项目采用 [Apache License 2.0](LICENSE)。

`apps/web/` 中源自 [yourwayai/fox](https://github.com/yourwayai/fox) 的代码遵循原 MIT License，详见 [NOTICE](NOTICE) 与 [THIRD_PARTY_LICENSES/fox-MIT.txt](THIRD_PARTY_LICENSES/fox-MIT.txt)。第三方模型权重与科学计算组件（如 Docling、PaddleOCR、DECIMER、MolScribe、RDKit）为可选集成，其许可证须独立核验；核心 PDF 解析栈（pdfplumber、pypdfium2、pdfminer.six、Pillow）与 RDKit（BSD-3-Clause）均为 Apache-2.0 兼容许可，详见 [ADR-0003](docs/decisions/ADR-0003-pdf-parsing-license.md)；可选 OCSR 引擎（DECIMER / MolScribe）不随核心镜像分发，须完成代码与权重许可证核验后方可启用，详见 [ADR-0004](docs/decisions/ADR-0004-optional-ocsr-engines.md)。前端 PDF 阅读器本地打包 `pdfjs-dist`（Apache-2.0，含 Worker 脚本），不依赖任何外部 CDN。
