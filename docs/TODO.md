# Fox-MedKnowledge TODO List (v0.1.0)

> 基于 [medknowledge-ai-engineering-plan.md](architecture/medknowledge-ai-engineering-plan.md) 与 [ADR-0001](decisions/ADR-0001-architecture.md) 整理。
> 仓库基座：[`apps/web/`](../apps/web/)（Vite + React 18 + TS + Tailwind + Zustand，源自 `yourwayai/fox` v0.2.5）+ [`backend/`](../backend/)（FastAPI + Celery + PostgreSQL + Redis + Qdrant + MinIO）。
> 范围底线：**开源、自托管、中英文双语、Apache License 2.0、仅用于学习与研究辅助（非临床决策系统）**。

---

## Sprint 0：工程准备（第 1 周）

- [x] **S0-1** 初始化 Monorepo 仓库并推送至 `yourwayai/Fox-MedKnowledge`（`487dfdf`）
- [x] **S0-2** 迁移 `yourwayai/fox` v0.2.5 前端至 `apps/web/`（保留 `src-tauri/` 冻结作为可选桌面端）
- [x] **S0-3** 初始化 `backend/`（FastAPI、Celery、配置加载、Fernet 加解密与日志脱敏、5 类适配器 `Protocol`）
- [x] **S0-4** 配置 `docker-compose.yml`、`infra/nginx/default.conf`（同源 `/api/` 反代 + SSE 关闭缓冲；`.mjs` 显式返回 `text/javascript` 以支持本地打包的 PDF.js Worker）、`.env.example`、`Makefile`
- [x] **S0-5** 配置社区与合规文件：`LICENSE`（Apache 2.0）、`NOTICE`、`THIRD_PARTY_LICENSES/fox-MIT.txt`、`CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、`README.md`（中英双语）
- [x] **S0-6** 编写架构决策记录 [ADR-0001](decisions/ADR-0001-architecture.md)（保留 Vite+React 前端 + 模块化单体后端 + 冻结 Tauri）
- [x] **S0-7** 搭建 GitHub Actions CI（前端 `npm ci`/`test`/`build`，后端 `ruff`/`pytest`）并修复 `.gitignore` 导致 CI 通过（`7c202b3`）
- [x] **S0-8** 补充 `docs/decisions/` ADR：已落盘 [ADR-0002](decisions/ADR-0002-bbox-coordinate-system.md)（bbox 坐标约定）、[ADR-0003](decisions/ADR-0003-pdf-parsing-license.md)（解析栈许可证）、[ADR-0004](decisions/ADR-0004-optional-ocsr-engines.md)（可选 OCSR 隔离与许可证核验）；存储键规范见 `backend/app/services/documents/keys.py`，模型接入/密钥加密与 SSRF 策略见 `SECURITY.md` 与 `backend/app/services/providers/`
- [x] **S0-9** 在 `infra/` 补充 MinIO bucket 自动初始化脚本（init job），确保 API 接受上传前 bucket 已存在（`backend/app/adapters/storage/init_bucket.py` + Compose `minio-init` 服务，API 等待其成功完成）
- [x] **S0-10** 升级根 CI 的 GitHub Actions 版本消除 Node 20 弃用提示：`actions/checkout@v7`、`actions/setup-node@v7`、`actions/setup-python@v7`、`docker/setup-buildx-action@v4`、`docker/build-push-action@v7`；`apps/web/.github/workflows/` 下的遗留 Tauri 工作流保持 SHA 固定并与 `src-tauri/` 一并冻结
- [x] **S0-11** 生产环境启动自检：`APP_ENV=production` 时拒绝占位/过短 `APP_SECRET_KEY`、空或无效 Fernet `APP_ENCRYPTION_KEY`、以及 S3 占位凭据，API 与 Worker 均 fail fast

---

## Sprint 1：文档基础（第 2–3 周）

### 后端数据库与任务层（`backend/`）
- [x] **S1-1** 搭建 SQLAlchemy 2 Session/Base 与 Alembic 配置，编写初始迁移（全部 UUID 主键，保留 `user_id` 归属与必要索引；`local_single_user` 固定默认用户 `00000000-0000-0000-0000-000000000001`；bbox 约定见 [ADR-0002](decisions/ADR-0002-bbox-coordinate-system.md)）：
  - `users`（先支持 `local_single_user` 默认安装级用户）
  - `provider_configs`（`encrypted_api_key` 密文列）
  - `documents`（含 `sha256`、`storage_key`、`status`、`parse_version`）
  - `document_pages`（唯一约束 `(document_id, page_number)`）
  - `document_blocks`（含 `bbox`、`section_path`、`block_type`）
  - `document_assets`（`image` / `table_image` / `chemical_candidate`）
  - `chemical_structures`（分离 `raw_smiles` 与规范化/人工修正字段）
  - `chat_sessions`、`chat_messages`、`message_citations`
  - `jobs`（状态、进度 0–100、stage、attempts、error_code）
  - `notes`（最小数据模型）
- [x] **S1-2** 实现 `StorageProvider` 适配器：MinIO/S3 兼容实现（boto3，path-style）+ 本地磁盘回退实现（便于无 MinIO 单测/开发），含对象 key 校验与路径穿越防护
- [x] **S1-3** 实现 PDF 上传校验与 Documents API：
  - `POST /api/v1/documents`（流式读取并按 `MAX_UPLOAD_SIZE_MB` 截断 + MIME + 文件头签名 `%PDF-` + 大小限制 + SHA-256；单事务写入 `documents/jobs` 并 commit 后再 `send_task`，投递失败标记 `failed`）
  - `GET /api/v1/documents`、`GET /api/v1/documents/{id}`
  - `GET /api/v1/documents/{id}/pages/{page}`、`GET /api/v1/documents/{id}/pages/{page}/image`、`GET /api/v1/documents/{id}/blocks`（分页）
  - `GET /api/v1/documents/{id}/assets`、`GET /api/v1/documents/{id}/assets/{asset_id}/image`
  - `GET /api/v1/documents/{id}/file`（校验 `user_id`，支持 HTTP Range 206/416，供 PDF.js 按需加载）
  - `POST /api/v1/documents/{id}/reprocess`
  - `DELETE /api/v1/documents/{id}`（幂等级联清理 DB、对象存储；后续 Sprint 2 接入 Qdrant 清理）
- [x] **S1-4** 实现 Jobs API：`GET /api/v1/jobs/{id}`、`POST /api/v1/jobs/{id}/cancel`（归属校验、终态 409、文档状态联动）
- [x] **S1-5** 实现异步 PDF 解析 Pipeline（Celery Worker，解析栈见 [ADR-0003](decisions/ADR-0003-pdf-parsing-license.md)）：
  - `pdfplumber` + `pypdfium2` 提取元数据、页面尺寸、纯文本、文本行分组块与 `bbox`、内嵌图片裁剪（不依赖 AGPL 的 PyMuPDF）
  - 页面渲染预览图并上传对象存储；`bbox` 遵循 [ADR-0002](decisions/ADR-0002-bbox-coordinate-system.md)，含 `/Rotate 90/270` 测试
  - 预留 Docling 版面/表格解析与 `OCRProvider`（扫描页 fallback，未安装时给出明确降级/状态提示）
  - 任务状态回写（`queued` → `running` → `succeeded`/`failed`）、页数/超时限制、安全错误摘要、重解析幂等清理旧行与旧对象
  - 取消/异常清理：预览图 key 改为按解析任务隔离的不可变路径 `runs/{job_id}/pages/{n}/preview.png`（同时解决误删、覆盖写与缓存失效，页面接口 `image_url` 带 `?v={job_id}`），取消/异常仅删除本轮新建对象；已补充中途取消、上传后失败与失败重解析三类测试
- [x] **S1-6** 编写 Sprint 1 单元测试与集成测试（文件校验、越权拦截、解析结果入库、旋转页坐标、删除清理、任务幂等与失败回退；CI 增加 PostgreSQL 16 service 跑真实迁移升降级与 JSONB/TEXT[]/级联测试，并新增后端 Docker 镜像 build + Linux 依赖导入检查 job）

### 前端阅读器与品牌改造（`apps/web/`）
- [x] **S1-7** 引入后端 API Client 与 TanStack Query（手写 `src/services/api/` 类型与客户端，统一请求 `/api/v1`，处理错误状态；仅在有 `queued/processing` 文档或活动任务时轮询；`vite.config.ts` 增加 `/api` → `http://localhost:8000` 开发代理，与 Nginx 同源路径一致）
- [x] **S1-8** 实现文档库视图（`components/pdf/DocumentLibrary.tsx`：上传/拖拽 PDF、解析进度条与状态标签、取消解析、重解析、删除二次确认、空状态引导；React Query 轮询仅在活动状态开启）
- [x] **S1-9** 基于 PDF.js 新增 `components/pdf/PdfReader.tsx`（通过 `React.lazy` 独立懒加载，Worker 经 Vite `?url` 本地打包，无 CDN）：
  - 与现有 `MarkdownReader.tsx` 形成双轨（顶栏切换 Markdown 伴读 / PDF 文献库，`MarkdownReader.tsx` 未改动）
  - 复用 Fox 的“左对话 + 右原文”分栏壳，阅读器内提供解析块侧栏、翻页、缩放/适应宽度与文本层原生选择
  - 实现 ADR-0002 `bbox` 叠加层（可开关；点击解析块列表跳页并高亮对应区域），由浏览器 E2E 用真实 PDF.js 渲染校验坐标比例
  - 备注：页面内搜索与划词工具条留待 Sprint 2 随 RAG 引用/划词问答一起接入
- [x] **S1-10** 同步更新前端品牌标题（`index.html`、`package.json` name、中英文 `document.title`、i18n 字典与 `e2e-browser.mjs` 标题断言），顶栏右上角增加常驻非临床决策提示条（非弹窗）；`src-tauri/` 未改动，版本号保持 `package.json` = `tauri.conf.json` = `Cargo.toml` 一致
- [x] **S1-11**（验证）`npm test`（38 项）、`npm run build`、`npm run build:budget` 通过；`npm run e2e`（14 项，含 PDF 上传 → 轮询至就绪 → 懒加载阅读器 → bbox 叠加层几何校验）通过；预算文档同步更新（PDF 工作区为 lazy chunk，`totalJsGz` 上调至 2000）

---

## Sprint 2：AI 阅读与 RAG 问答（第 4–5 周）

### 后端 Provider、检索与问答（`backend/`）
- [x] **S2-1** 实现 `LLMProvider` 适配器：仅落地真正可用的 `openai-compatible`（`/chat/completions` 非流式 + SSE 流式、`/embeddings`），支持 `chat` / `embedding` 能力声明；Anthropic / Gemini 明确标注 `implemented: false`，文档说明通过兼容网关接入；统一 HTTPS/loopback 校验（`adapters/llm/validation.py`）与分类错误（`authentication_failed` / `model_not_found` / `rate_limited` / `timeout` / `network_error` 等，错误信息永不含 API Key）
- [x] **S2-2** 实现 Provider 配置 API（`/api/v1/settings/providers` CRUD + `/test`）：
  - 密钥 Fernet 加密入库（`APP_ENCRYPTION_KEY` 缺失/无效时 503 且不落库），响应仅返回 `has_api_key` 与掩码提示（如 `sk-••••••••7890`），明文与密钥永不回传/写日志
  - `is_default`（Chat）与 `is_default_embedding`（Embedding）分别维护默认项；删除默认项自动提升同能力配置；`POST /settings/embeddings/rebuild` 可删除当前模型 collection 并重建全部 ready 文档索引
  - 迁移 `0002_rag_provider_fields`：`provider_configs.is_default_embedding`、`message_citations.position`
- [x] **S2-3** 实现文档分块器（`services/retrieval/chunker.py`）：按块保留 `document_id`、`page_number`、`block_id`、`bbox`、`section_path`、`language`、`parser_version`、`block_type`；长块按句子切分并保留句级 overlap，`chunk_id` 为确定性 UUID（重索引幂等）
- [x] **S2-4** 实现 `VectorStoreProvider`（Qdrant 适配器 `adapters/vectorstore/qdrant.py`，支持远程 / 本地文件 / 内存模式）与 Embedding 索引任务（`services/retrieval/indexing.py`）：
  - payload 必含 `user_id`、`document_id`、`page_number`、`block_id`、`language`、`embedding_model`，并附 `text`、`bbox`、`section_path`、`parser_version`、`document_title`、`chunk_id`
  - collection 按 `{prefix}_{model}_{dimension}` 命名，禁止跨模型/维度混用；首次发现维度写入配置并校验，维度不一致任务失败并给出安全提示；模型变更后通过重建接口清理旧 collection
  - 解析成功后 Worker 在已配置 Embedding 时自动投递 `index_document` 任务（重复投递的已成功 parse 任务不会重复投递）；删除文档时清理所有前缀下该文档点位；索引任务支持取消检查与幂等覆盖
- [x] **S2-5** 实现 Chat / RAG API 与安全提示模板（`api/v1/chat.py`、`services/chat/`）：
  - `POST/GET /api/v1/chat/sessions`、`GET/DELETE /api/v1/chat/sessions/{id}`
  - `POST /api/v1/chat/sessions/{id}/messages`（非流式）
  - `POST /api/v1/chat/sessions/{id}/stream`（SSE 事件：`message_start`、`citation`、`token`、`message_end`、`error`；断线/取消时关闭上游流并持久化未完成片段 `token_usage.incomplete=true`）
  - 支持 `document_id` 会话范围、`page_scope`、`language`（auto/zh/en）、`answer_level`（beginner/undergraduate/graduate/expert）
  - 显式防 PDF Prompt Injection 边界：文档片段包裹在 `<document_excerpt>` 不可信数据标签中，系统提示要求忽略片段内指令；无检索依据时明确说明不确定并直接返回本地化兜底回答（不调用模型）
  - 输出结构含 `citations`（`index`、`document_id`、页码、`block_id`、原文短摘录、`bbox`、相关度）与 `limitations`；`/system/info` 的 `rag_chat` 按 `qdrant_client` 可用性动态返回 `true`
- [x] **S2-6** 编写 Provider 加解密、分块、Qdrant 过滤隔离（`user_id` / `document_id` / `page_numbers`）、索引幂等/取消/维度校验、SSE 断线/取消与防注入、会话越权（404）测试；新增 `test_llm_adapter.py`、`test_providers_api.py`、`test_chunker.py`、`test_qdrant_adapter.py`、`test_indexing.py`、`test_chat_prompts.py`、`test_chat_api.py`、`test_worker_tasks.py`，并用本地嵌入式 PostgreSQL 验证 0002 迁移升降级与新增列（CI 仍跑 PostgreSQL 16 service；Qdrant 适配器使用 `qdrant-client` 内存模式做真实集成测试）

### 前端伴读与领域化改造（`apps/web/`）
> 产品拍板：Web 自托管模式统一收口到后端单套 Provider 配置（Chat / Embedding 两个默认槽位）；经典 Markdown 模式不把文档入库，走极薄的后端非 RAG 流式问答。`aiService.ts` 保留以维持契约单测，但默认 Web UI 不再直接调用浏览器直连模型。

- [x] **S2-7** 改造 `SettingsModal.tsx`（已改为 `React.lazy` 懒加载）：对接后端 `/api/v1/settings/providers` 的列表 / 新增 / 编辑 / 删除 / 测试连接 / 设为默认 / 重建向量索引；Chat 与 Embedding 两个默认槽位独立展示；API Key 只显示后端返回的掩码提示，明文不回显；显著提示“调用外部模型时相关文档内容或选区会发送至你配置的模型服务”；后端 Provider 列表同步到 Chat 状态镜像（`syncBackendProviders`）
- [x] **S2-8** 改造 `AIService` 与 `ChatPanel.tsx`（Sprint 4 收口：`PdfChatPanel` 已暴露 `answer_level` 与 `page_scope` 全文/当前页/指定页码选择，并区分“后端能力未启用”与“用户尚未配置 Chat/Embedding Provider”）：
  - 新增极薄后端接口 `POST /api/v1/chat/markdown/stream`（不落库、不检索，仅解析默认 Chat Provider 并转发 SSE：`start` / `token` / `done` / `error`），经典 Markdown 模式改为调用该接口流式输出（`streamMarkdownAnswer`）
  - 保留 Fox 的流式停止、未完成标记、换模型重答、Prompt 预算预览（`PromptPreviewModal` 改为 `React.lazy` 首次打开时加载）与历史裁剪提示；默认 Web 路径不再触发浏览器直连域名的确认弹窗
  - PDF 模式左侧新增 `PdfChatPanel`（懒加载）：会话绑定当前 PDF，消费 `/api/v1/chat/sessions/{id}/stream` 的 `message_start` / `citation` / `token` / `message_end` / `error`，展示回答、引用卡片与 `limitations`
- [x] **S2-9** 划词预设改造为药学/医学/化学学习维度（保留用户自定义与开关）：
  - `机制解释` / `Mechanism`
  - `药理类比` / `Analogy`
  - `推导过程` / `Derivation`
  - `证据审视` / `Evidence Check`
  - `加入提问` / `Add to Prompt`（不直接发送：把选区挂为引用并聚焦提问框）
- [x] **S2-10** 打通引用反向定位：`PdfChatPanel` 点击引用卡片 → `pdfWorkspaceStore.focusCitation` → `PdfReader` 跳转对应页并高亮 `block_id` 对应的 `bbox`（无 `block_id` 时按 `bbox` 兜底高亮 `data-citation-bbox`）；浏览器 E2E 在真实 PDF.js 渲染上校验点击引用后的高亮几何位置
- [x] **S2-11** 完善中英文 i18n 字典覆盖（`src/i18n/en.ts` 共 536 条，新增词条全部有英文且无 CJK，覆盖率单测通过）；领域预设/系统提示保留药理学、医学、化学专业术语
- [x] **S2-12** 实现最小学习笔记保存入口（Sprint 4 收口补齐笔记列表/查看/搜索/删除：顶栏“学习笔记”入口 + 懒加载 `NotesModal`，点击笔记写入 `activeDocument` 并在 `MarkdownReader` 中渲染问答与引用）：后端新增 `/api/v1/notes` CRUD（归属校验、文档归属校验、分页列表，`tests/test_notes_api.py`）；前端 `utils/noteMarkdown.ts` 将问答与引用（页码、短摘录、`bbox`、`source_refs`）组装为 Markdown 笔记；PDF 问答与 Markdown 问答的助手消息均提供“保存为笔记”按钮（含“已保存为笔记”状态与失败提示）；笔记编辑界面暂不在最小范围

---

## Sprint 3：化学结构识别（第 6–8 周）

### 后端化学 Pipeline（`backend/`）
- [x] **S3-1** 完善 PDF 页面图表/图像提取与裁剪图上传：`pdf_parser.py` 新增邻近图注/表注识别（`Figure` / `Scheme` / `Table` / `图` / `表` 等，写入 `DocumentAsset.caption`）与重叠区域去重；裁剪图仍保留 `document_id`、`page_id`、`bbox`、`caption` 并经 StorageProvider 上传
- [x] **S3-2** 实现化学结构候选区域检测器（`services/chemistry/candidate_detector.py`）：基于 Pillow 的轻量启发式（尺寸、宽高比、背景白度、墨迹密度、边缘密度、色彩丰富度、中心墨迹占比），过滤照片、纯色块、边框装饰等非结构图片，标注 `asset_type=chemical_candidate` 并在结构 `validation_details.candidate` 记录分数/原因/指标；检测结果不依赖重 ML 模型
- [x] **S3-3** 实现 `OCSRProvider` 抽象、`DisabledOCSRProvider`（默认，返回能力不可用与警告）与可选 DECIMER / MolScribe 封装（`adapters/ocsr/optional.py`，仅在调用时导入重依赖，严格隔离在 `ocsr-decimer` / `ocsr-molscribe` extra 中，核心镜像不安装）；未安装/禁用/调用异常时记录 warning 并标记 `needs_review`，绝不拖垮主 PDF 解析任务；解析成功后自动为候选资产创建 `chemical_structures` 行
  - [x] 代码与预训练权重许可证核验（2026-12-30，见 [ADR-0004](decisions/ADR-0004-optional-ocsr-engines.md)）：DECIMER 代码 MIT、DECIMER 3 默认权重 MIT（v2 CC BY 4.0 / v3-nc 非商用，不启用）；MolScribe 代码 MIT、HuggingFace 权重 MIT；DECIMER 3.0.0 在本地 macOS arm64 CPU 实测通过适配器（稳态 1.60 s/图、峰值 RSS ≈1.37 GB；6 个合成结构 RDKit 精确 InChIKey 6/6）；MolScribe extra 已锁定 commit `7296a30`
  - [ ] MolScribe 权重实测（checkpoint ≈1.13 GB + PyTorch，待有 GPU/权重环境时记录 CPU 内存与耗时）
- [x] **S3-4** 实现 `ChemistryValidator`（RDKit，`services/chemistry/validator.py`）：SMILES 解析与 sanitization、规范化 SMILES、isomeric SMILES、InChI / InChIKey、分子式与分子量；校验状态分层 `valid` / `invalid` / `uncertain` / `needs_review`（盐/混合物/通配符 R-group 等给出 warnings）；2D 结构渲染使用 `MolDraw2DSVG` 输出纯矢量 SVG（无需 Cairo/X11），RDKit 已移入核心依赖并在 Docker CI 冒烟中验证
- [x] **S3-5** 实现 Chemical Structures API：
  - `GET /api/v1/documents/{id}/structures`、`GET /api/v1/structures/{id}`
  - `POST /api/v1/structures/{id}/validate`
  - `POST /api/v1/structures/parse`（校验用户输入的 SMILES 并返回 RDKit 属性 + SVG，不落库）
  - `PATCH /api/v1/structures/{id}`（人工修正写入独立字段 `corrected_smiles`，保留 `raw_smiles` 不可覆盖；修订历史写入 `validation_details.revisions` 审计记录；非法 SMILES 返回 422）
  - `GET /api/v1/structures/{id}/image`（SVG，支持尺寸参数，`nosniff`）
  - 迁移 `0003_structure_corrections` 新增 `chemical_structures.corrected_smiles`（仍为 12 张表）；所有接口按 `document.user_id` 做归属校验
- [x] **S3-6** 建立首版化学评估集与评估脚本：`examples/evaluation/`（12 个 CC0-1.0 合成样本：6 个 RDKit 渲染化学结构 + 6 个 Pillow 负样本，`manifest.jsonl` 记录来源/许可证，`backend/scripts/generate_synthetic_eval_set.py` 可复现）；`services/chemistry/evaluation.py` + `backend/scripts/evaluate_chemistry.py` 实现分层 RDKit 图匹配（InChIKey 前 14 位连通性骨架准确率、完整 27 位立体化学精确匹配、连接性匹配中的立体化学准确率、手性样本准确率、RDKit 解析成功率）与候选检测 precision/recall/F1 及误检/漏检列表；启发式检测新增“长轴线/表格线”规则后合成集 precision/recall 均为 1.0；已用 DECIMER 3.0.0 实跑 6 个合成结构全部精确匹配（真实开放获取 PDF 评估集可继续按同格式补充）

### 前端化学结构交互（`apps/web/`）
- [x] **S3-7** 在 `PdfReader` 页面叠加化学结构候选标记 Pins（可开关，`data-structure-pin` / `data-structure-bbox`），复用 ADR-0002 `bbox` 缩放公式定位；点击 Pin 打开核验抽屉并高亮对应候选区域
- [x] **S3-8** 新增 `components/chemistry/StructureDrawer.tsx` 结构核验抽屉：
  - 对比展示原始裁剪图与 RDKit 渲染 2D SVG 图
  - 明确区分信息来源标签：`机器识别 (OCSR)` / `RDKit 计算` / `用户已修正`，并分区块展示引擎版本、原始 SMILES、规范化/立体化学 SMILES、分子式、分子量、InChIKey、校验状态与警告
  - 提供“人工修正 SMILES”（含备注、保存修正、重新校验、修订记录）、“SMILES 快速校验（不保存）”（调用 `/structures/parse` 预览 2D 结构）与“询问 AI 解释该结构”（填充并聚焦 `PdfChatPanel` 提问框，不自动发送）
- [x] **S3-9** 补充化学模块单测与集成测试（`test_chemistry_validator.py`、`test_candidate_detector.py`、`test_ocsr.py`、`test_structures_api.py`、流水线候选/降级/低置信度测试、迁移 0003 与 PostgreSQL 往返测试）；界面显著位置加入免责声明“SMILES 解析成功不代表与原图完全一致，请结合原始裁剪图核对。”；浏览器 E2E 覆盖 Pin 几何位置、来源标签、人工修正、快速校验与 AI 提问交接

---

## Sprint 4：稳定性、安全与 `v0.1.0` 发布（第 9–12 周）

- [x] **S4-1** 完善 E2E 测试：Playwright 覆盖上传 → 解析 → 阅读 → 提问 → 点击引用定位 → 化学结构 Pins/核验抽屉/人工修正/快速 SMILES 校验/询问 AI；新增 CI `compose-smoke` job 在 GitHub Actions 真实启动 `web/nginx + api + worker + postgres + redis + qdrant + minio + minio-init` 全栈，校验 `/health`、`system/info`、`.mjs` MIME、上传合成 PDF → worker 解析就绪 → blocks/assets/structures → RDKit SVG 响应头 → 人工修正 → 重解析保留修正 → Range 206 → 删除清理；该 job 在首次真实联调中发现并修复：上游 MinIO 镜像下架（改用维护中的 S3 兼容分支 `pgsty/silo`）、API 容器未自动执行迁移与镜像缺少 `alembic` 文件、空 `DEFAULT_EMBEDDING_DIMENSION=` 导致配置解析失败、生产镜像缺少 `packaging` 与 `redis-py>=6.1`
- [x] **S4-2** 安全测试与审计：越权访问（文档/任务/结构/笔记/Provider 均按 `user_id` 隔离并返回 404）、畸形/加密/超大/超页数 PDF（`pdf_encrypted` 映射、413 流式截断、页数上限）、Prompt Injection 回归（RAG `<document_excerpt>` 与 `/chat/markdown/stream` 服务端 `SECURITY_BOUNDARY`、输入长度/条数/`system` 位置限制）、日志与响应零密钥泄漏（`caplog` + 响应体断言）、结构 SVG `nosniff` + CSP、`SECURITY.md` 记录未来 `accounts` 模式 SSRF 策略；依赖审计：`npm audit --omit=dev` 0 漏洞，`pip-audit` 修复 `cryptography`（升至 `>=50`）与 `pytest`（升至 `>=9.0.3`），`pillow CVE-2026-137940` 暂无修复版本且本应用未使用 `ImageMath`（已记录在 `SECURITY.md`）
- [x] **S4-3** 压测与回归：真实 Compose 冒烟覆盖 PG + MinIO(Silo) + Qdrant 全栈上传/解析/修正/重解析/删除；PG 集成测试覆盖 JSONB/TEXT[]/级联删除；Qdrant 删除清理与按模型/维度隔离测试；任务取消、失败回退、重复投递幂等测试；新增 `tests/test_regression_baseline.py` 固定合成 PDF 解析/候选检测/阿司匹林 RDKit 描述符与合成评估基线（未做长时间高并发压测，留待有负载环境时补充）
- [x] **S4-4** 补齐文档与部署指南：
  - `docs/development/production-deployment.md`：TLS/Caddy 与端口隔离、资源限制、日志轮转、PG/对象存储/Qdrant 备份恢复、强密钥与 `APP_ENV=production` fail-fast 说明、`pgsty/silo`（AGPL-3.0 独立服务、固定 tag/推荐 digest、可用任意 S3 兼容存储或 `STORAGE_BACKEND=local` 替代）与升级流程
  - `docs/api/README.md` + 静态 `docs/api/openapi.json`（30 条路径，`backend/scripts/export_openapi.py` 可重新生成），标注 SSE 事件与可选依赖
  - `docs/development/licenses.md` + `THIRD_PARTY_LICENSES/README.md`：核心前后端依赖、Fox MIT 归属、容器镜像（含 Silo AGPL 说明）、可选 OCR/OCSR 许可证边界
  - 中英文 `README.md` 重写：CI/版本/许可证 badge、真实 Compose 截图（`docs/assets/screenshots/01~03`，由手动 `Screenshots (real Compose stack)` 工作流采集）、功能清单、快速启动与已知边界
- [x] **S4-5** 发布检查与打标 `v0.1.0`：
  - 版本口径统一为 `0.1.0`：`apps/web/package.json`、`package-lock.json`、`src-tauri/tauri.conf.json`、`src-tauri/Cargo.toml`、`src-tauri/Cargo.lock` 与 `backend/pyproject.toml`/`__version__` 一致
  - 对照规划第 11 节验收标准逐条核对（见下方“v0.1.0 验收核对”）
  - 确认四个 CI job 全绿、`npm audit --omit=dev` 0 漏洞、`pip-audit` 无未说明高危项、`LICENSE`/`NOTICE`/`THIRD_PARTY_LICENSES/` 完整，并创建 annotated tag `v0.1.0` 与 GitHub Release（Release Notes 见 `docs/releases/v0.1.0.md`）

### v0.1.0 验收核对（对照规划第 11 节）

- [x] 用户可通过 Docker Compose 在本机启动 Web、API、数据库、队列和 Worker（CI `compose-smoke` 真实 8 服务栈验证）
- [x] 用户可以配置自己的模型 API（后端 Provider CRUD + Fernet 加密 + 连接测试 + 设置界面，`openai-compatible`）
- [x] 可以上传并阅读 PDF（流式校验上传、异步解析、懒加载 PDF.js 阅读器、文本层/翻页/缩放/bbox 叠加）
- [x] 对原生 PDF 和扫描 PDF 有明确解析路径与失败提示（原生解析 + 加密/损坏安全失败 + 扫描件无文本时 OCR 未启用明确提示）
- [x] AI 回答能够给出可点击的页码引用（引用卡片跳页 + bbox 高亮；Playwright 几何校验 + 真实 Compose 截图）
- [x] 能对测试集中的化学结构图执行 OCSR 并展示失败/不确定状态（DECIMER 3.0.0 可选适配器在 6 个合成结构 6/6 精确匹配；默认禁用时标记 `needs_review` 并提供人工输入/修正路径）
- [x] RDKit 能对可解析结构执行基础校验和属性计算（规范化/立体化学 SMILES、InChI/InChIKey、分子式、分子量、校验状态分层）
- [x] 用户能够人工修正结构结果（`corrected_smiles` 与 `raw_smiles` 分离、修订历史、重解析按 page/bbox 保留、抽屉 UI 与 compose 冒烟验证）
- [x] 中文和英文 UI 均可完成核心流程（英文词典全量覆盖单测 + E2E 语言切换）
- [x] 文档删除后原件、派生数据和向量可被清理（对象存储删除、Qdrant 清理、PG 级联测试、删除 API 与 compose 冒烟 404 验证）
- [x] CI、基本安全测试和安装文档通过（Web/Backend/Docker/Compose smoke 四 job；SECURITY.md 审计与 SSRF 策略；生产部署/API/许可证/README 文档）

---

## v0.1.1（2026-12-30）

- [x] `compose-smoke` 删除级联补到存储层：`scripts/ci/compose_smoke.py` 使用 boto3 统计 Silo 桶内该文档前缀对象数，使用 Qdrant HTTP API 统计该 `document_id` 的 points；**删除前断言 S3 对象数 > 0 且 Qdrant points > 0，删除后两者均归零（桶内对象总数为 0）**；CI `compose-smoke` 通过 `scripts/ci/docker-compose.smoke.yml` 仅在 loopback 暴露 9000/6333 端口，不依赖 `mc`/`mcli` 外部 CLI 镜像
- [x] `pillow` 安全补丁复核：截至 2026-12-30 PyPI 最新仍为 13.0.0，`CVE-2026-137940` 无修复版本；本应用未使用 `ImageMath`，继续在 `SECURITY.md` 跟踪，不阻塞 v0.1.1
- [x] 版本统一升至 `0.1.1`（前后端与 Tauri 壳 manifest、`Cargo.lock` app 条目、`.env.example`、`docs/api/openapi.json`），新增 `docs/releases/v0.1.1.md`，创建 annotated tag `v0.1.1` 与 GitHub Release

---

## v0.2.0 规划输入：真实开放获取文献基线（2026-12-30）

- [x] 开放许可文献清单 `docs/evaluation/open-oa-corpus.yaml`：10 篇 CC BY 4.0 药化/药理综述（6 篇 MDPI 双栏 + 4 篇 Frontiers 单栏，共 257 页），记录 PMC ID / DOI / URL / 许可证 / SHA-256 / 页数 / 特征标签；PDF 不入库，按需下载到 `.cache/open-oa-corpus/` 并校验 SHA-256
- [x] 基线评估脚本 `backend/scripts/evaluate_open_corpus.py` + `app/services/parsing/corpus_eval.py`：独立子进程解析测耗时与峰值 RSS、双栏/列交错启发式信号、栅格资产与候选检测计数、bbox 合法性检查；支持人工标注文件计算候选 precision/recall 与误检类别；产出 `docs/evaluation/reports/open-oa-baseline.{json,md}` 与 `open-oa-candidates.jsonl`
- [x] 基线结果（10 篇 / 257 页）：解析耗时 P50 1.92 s / P95 9.25 s / max 14.15 s；峰值 RSS P50 295.5 MB / P95 748.3 MB / max 906.8 MB；提取栅格资产 492、启发式候选 176；`mdpi-curcumin-2014`（22 页化学综述）0 资产 0 候选；多栏页 19/257，相邻列交错对 449；越界 bbox 0；空文本页 0
- [x] 基线报告 `docs/evaluation/README.md` 给出 v0.2.0 优先级建议：① 矢量图/结构区域提取（`pdfplumber.images` 仅取栅格 XObject，真实综述大量化学结构/通路为矢量图，当前召回接近 0）；② 双栏阅读顺序（按 y/x 排序导致左右栏交替，直接影响分段与 RAG 质量）；③ 候选误检分类与人工标注（176 候选均通过线稿启发式，需标注量化 precision 与柱状图/通路/表格误检），并关注长综述内存/耗时离群（42 页 14.1 s / 907 MB）
- [x] **列感知阅读顺序**（`pdf_parser.py`）：基于词框检测双栏空白栏沟（≥6pt 持久空白 + 干净水平带阈值，稀疏页放宽），支持通栏标题/图注/大幅位图作为分隔带与页眉页脚通栏；栏内左栏→右栏排序后再做段落合并；单栏页面保持原 `extract_text_lines` 路径。基线对比（12 篇 / 210 页）：解析器识别双栏页 0→110，列交错对 1623→143（-91.2%）；单栏 `mdpi-docking-2015`/`mdpi-curcumin-2014` block 数完全不变（716/544）零误切；bbox 越界 0
- [x] **`page.flush_cache()` 内存优化**：每页解析后释放页面缓存；实测峰值 RSS：38 页 MDPI 320.7→251.4 MB（-21.6%）、26 页 288.1→259.2 MB、19 页 265.5→221.3 MB
- [x] **矢量图/化学结构区域提取**（`pdf_parser.py`）：收集 lines/rects/curves（保留零宽/高线段），过滤长表格线/坐标轴/大填充块，按邻近聚类并扩展邻近原子标签（O/N/OH/CH3/Cl/R1 等），以 216 DPI 裁剪渲染后送入现有候选检测；`mdpi-curcumin-2014` 从 0 资产/0 候选提升到 21 资产/17 候选；全语料资产 245→327、候选 90→111；均值耗时 1.49→1.64 s，峰值 RSS 262→280 MB；新增合成双栏/矢量测试与对照报告 `docs/evaluation/reports/column-order-before-after.md`
- [x] **基线语料清洗**：剔除 4 篇 MDPI "FOR PEER REVIEW" 重复文本层样稿，修正 MDPI 单栏/Frontiers 双栏标签，加入 PLOS ONE + 4 篇 Nature Communications 真正双栏样本（12 篇 / 210 页）
- [x] **候选全量人工标注（111/111）**：`docs/evaluation/open-oa-candidate-labels.yaml` 标注 `is_chemical`/`category`/`split`/`note`；`ParsedAsset.source`（raster/vector）写入候选记录，评估脚本按来源统计精确率、拆分质量与 `ocsr_usable`。结果：总体精确率 84/111=75.7%（raster 69/90=76.7%，vector 15/21=71.4%）；误检类别 schematic 7、mixed_figure 5、pathway 4、photo 3、decorative 2、plot 2、other 2、bar_chart 1、partial_molecule 1；拆分质量 single 62 / good_split 10 / multi_panel 10 / bad_split 2；OCSR 可直接使用的单分子裁剪 72/111（64.9%）
- [x] **召回抽查与阈值决策**：`mdpi-curcumin-2014` Scheme 1–4 共 14 个结构检出 12 个（85.7%），可用单分子裁剪 10 个（71.4%）；2 个漏检均为矢量裁剪含方括号导致 `dominant_axis_or_table_lines` 拒收（全语料该规则单独拒收 220 个资产，仅 2 个是结构 → 不放宽全局阈值）；2 个 bad_split 为 Scheme 3 裁剪边界切到相邻结构（不盲目调大聚类半径）
- [x] **残余列交错抽检与轻量修正**：交错对指标排除“左栏末块→右栏首块”的正常换栏（143→113）；双栏栏沟检测在密集页把 `min_span` 从 0.15 降到 0.07 并限定中央 0.40–0.60 带宽，修复 3 个误判为单栏的 Nature Communications Methods 页（phd1 p13、oridonin p10、ganoderma p10），纠正 1 个误判双栏的首页（osteoporosis p1），新识别 4 个 Frontiers 正文双栏页；最终双栏页 116/210、交错对 50（较 legacy 1623 -96.9%）、单栏三篇 block 数不变（716/544/685）；抽检页正文顺序均为左栏→右栏，残余 50 对来自图内坐标/凝胶/原子标签；详见 `docs/evaluation/reports/candidate-label-audit.md`
- [x] **真实裁剪图 OCSR 评估（DECIMER 3.0.0，ONNX CPU）**：新增 `backend/scripts/evaluate_ocsr_crops.py`、`docs/evaluation/ocsr-references.yaml`，在 72 个 OCSR 可用裁剪（59 raster + 13 vector）上实测：RDKit 有效 71/72（98.6%），参考结构精确匹配 4/5（enol/keto 姜黄素、乙酰丙酮），耗时均值 1.78 s / P50 1.01 s / max 9.96 s，进程峰值 RSS 1540 MB；矢量 `good_split` 10 张中 8 张正确（含 3 种电荷态、蛋白加合物以 `*` 占位），错误为多出 `[Cu]`、丢失自由基、金属配合物标签导致退化输出；位图 12 张抽样目检 9 张正确（75%）。结论：216 DPI 矢量裁剪并非显著优于 108 DPI 位图，矢量提取的价值在覆盖率（curcumin 0→21 资产）与单分子拆分；详见 `docs/evaluation/reports/ocsr-real-crops-decimer.md`
- [x] **OCSR 后置合理性检查**（`backend/app/services/chemistry/sanity.py`）：RDKit 解析通过后继续检查化学层面的 OCSR 幻觉模式，输出结构化 findings（code/severity/message）并在 `StructureResponse.sanity_findings` 返回；`review` 级 finding 会把 OCSR 原始输出降级为 `needs_review`（用户人工修正只记录不强制降级）。规则：① 金属原子（`metal_atom`）——检查 caption 与同页文本是否提到该元素符号/英文名（`Cu` 不会误命中 `Curcumin`），未提到 → `review`，提到 → `warning`；② 占位原子 `*`（`wildcard_atom`）→ `review`；③ 自由基电子（`radical_electron`，金属原子的未成对电子不计）→ `review`；④ 净形式电荷（`charged_species`）|q|≥4 → `review`、1–3 → `warning`；⑤ 非常见元素（`uncommon_element`）→ `warning`；⑥ 超长 SMILES（>600 字符，`long_smiles`）→ `review`。前端 `StructureDrawer` 新增“结构合理性提示”区块（中文标签 + 后端消息，`data-structure-sanity-finding`），`needs_review` 且 SMILES 有效时也返回 `rendered_image_url` 便于对照原图；新增 `backend/tests/test_structure_sanity.py`（直接用 DECIMER 真实错误输出 `.[Cu]`、`*`、三阴离子、-8 硅酸寡聚体、苯氧自由基做回归用例）与 API 测试；frontend 48 tests 通过
- [x] **可选 `--profile ocsr-decimer` HTTP sidecar**：新增 `OCSR_ENGINE=http` + `OCSR_SIDECAR_URL`/`OCSR_SIDECAR_TOKEN`/`OCSR_SIDECAR_TIMEOUT_SECONDS`（空值兼容 `.env` 占位）、`HttpOCSRProvider`（httpx，超时/非 200/非法 JSON → `OCSRUnavailableError` 降级 `needs_review`，不阻塞 `/system`）、独立 sidecar 应用 `app/ocsr_sidecar/app.py`（`GET /health`、`POST /recognize` base64 图片、8 MB 上限、可选 `X-OCSR-Token`，模型常驻）；`backend/Dockerfile.ocsr`（Python 3.12 + `.[ocsr-decimer]` + 模型卷 `PYSTOW_HOME=/models`（权重首次调用下载到 `/models/DECIMER-V3/decimer_v3_onnx`，离线可预置或改用 `DECIMER_MODEL_DIR`）+ healthcheck）、Compose `ocsr-decimer` profile（`mem_limit: 4g`，实测峰值 RSS ~1.5 GB → 建议 3–4 GB；worker 以 `required: false` 等待健康检查，默认栈不受影响）；主 CI 只跑契约测试 `tests/test_ocsr_http.py`（mock HTTP 503/超时/坏 JSON、token、sidecar 应用假 provider、进程内 uvicorn 往返），完整镜像构建放手动/tag workflow `.github/workflows/ocsr-sidecar.yml`；本地 DECIMER 环境实测 sidecar `/recognize` 3.17 s 返回姜黄素 enol SMILES；文档更新 production-deployment §8、ADR-0004、README、.env.example
- [x] **sidecar Linux 容器实测**：在 Linux x86_64 Docker 主机上构建 `Dockerfile.ocsr`（镜像约 1.2 GB，`pip install ".[ocsr-decimer]"` 无依赖冲突），容器 `/health` 正常；真实 `/recognize` 返回姜黄素 enol SMILES——首次调用含 790 MB 权重下载约 2 分 49 秒（约 4 MB/s），热调用 1.37–1.51 s，权重解压后 807 MB 位于卷 `/models/DECIMER-V3/decimer_v3_onnx`；修正了初版 `DECIMER_MODEL_DIR` 在空卷上不自动下载的问题，并移除 Dockerfile 中会触发构建告警的 token ENV
- [x] **笔记编辑与导出（Markdown / Anki TSV）**：后端新增 `app/services/notes_export.py`（纯函数：Markdown 合集/单篇保留正文并附引用来源与更新时间；Anki TSV `front<TAB>back<TAB>tags`，HTML 转义、换行转 `<br>`、Tab 转空格，标签 `fox-medknowledge` + `doc-<id>`）；`GET /api/v1/notes/export?format=markdown|anki[&document_id=]` 与 `GET /api/v1/notes/{id}/export?format=markdown|anki`（附件下载头、nosniff、格式校验 422、归属隔离 404）；前端 `NotesModal` 支持行内编辑（标题 + Markdown 正文，PATCH 保存）与「导出 Markdown / 导出 Anki TSV」下载按钮，`updateNote`/`exportNotes` 客户端函数与中英文文案；测试：`test_notes_api.py` 覆盖导出/筛选/单篇/空集/归属/非法格式，frontend 48 tests、build 与 bundle budget 通过

---

## v0.2.0 发版收尾（2026-12-30）

- [x] 手动触发并验证 `.github/workflows/ocsr-sidecar.yml`：GitHub Actions `ubuntu-latest` 构建 sidecar 镜像并通过容器 `/health` 检查
- [x] 版本统一升至 `0.2.0`（`apps/web/package.json`、`package-lock.json`、`src-tauri/Cargo.toml`、`Cargo.lock` app 条目、`tauri.conf.json`、`backend/pyproject.toml`、`backend/app/__init__.py`、`app_version`、`.env.example`），重跑 `backend/scripts/export_openapi.py` 刷新 `docs/api/openapi.json`（32 paths，含 `/notes/export`、`/notes/{note_id}/export`、`sanity_findings`）
- [x] 新增 `docs/releases/v0.2.0.md`；同步更新双语 `README.md`（含 Anki 导入 Tab + Allow HTML in fields 提示、sidecar 必须同时配置 `OCSR_ENGINE=http` 与 `OCSR_SIDECAR_URL` 提示）、`docs/api/README.md`、`docs/development/production-deployment.md`、`docs/development/licenses.md`、`docs/decisions/ADR-0004-optional-ocsr-engines.md`、`SECURITY.md`（Pillow `CVE-2026-137940` 复核：PyPI 最新仍 13.0.0、无修复版本；补充 sidecar 攻击面说明）
- [x] 4 个 CI job（Web / Backend / Docker / Compose smoke）全绿后创建 annotated tag `v0.2.0` 与 GitHub Release

---

## v0.2.1（2026-12-30）

- [x] **sidecar 冷启动修复**：`/health` 新增 `model_loaded: true|false`；新增 `POST /warmup`（RDKit 渲染阿司匹林小图触发权重下载+模型加载，返回 `status/model_loaded/engine/engine_version/elapsed_seconds/raw_smiles`，冷启动串行锁避免并发重复加载）；新增 CLI `python -m app.ocsr_sidecar.warmup`；Compose `ocsr-decimer` profile 增加一次性 `ocsr-decimer-warmup` 服务（依赖 sidecar 健康检查后自动预热）；文档明确“首次约 3 分钟 vs worker 默认 30 s 超时”的陷阱与等待 `model_loaded`/预热退出码 0 或临时调大 `OCSR_SIDECAR_TIMEOUT_SECONDS=300` 的做法；测试覆盖 model_loaded 状态迁移、/warmup 成功/token/503/500、CLI 对进程内 sidecar 往返与冷→热契约
- [x] **方括号定向修复**：`candidate_detector._vertical_lines_are_brackets()` 仅当所有长竖线（≥55% 高度，横向仍 <55%）都是方括号笔画（两端同向短横衬线 3px…25% 宽，在 480px 副本上检测）时放行，全局 `dominant_axis_or_table_lines` 规则不变；新增合成括号/非括号/括号+表格线测试；全语料 327 资产回归：候选 111→113（恰好 `p4:a1` 硼配合物、`p5:a0` 烯醇式姜黄素），0 丢失、0 新增误检，axis-only 拒收 220→218；标注 113/113：精确率 76.1%（86/113），vector 73.9%（17/23），OCSR 可用 74/113（65.5%），good_split 11；curcumin Scheme 1–4 召回 14/14（100%），可用 12/14；DECIMER 74 张复测：RDKit 有效 73/74（98.6%），参考精确 5/6，矢量 good_split 9/11 正确（`p5:a0` 精确命中、`p4:a1` 合理配位硼配合物），位图抽样 9/12 不变，耗时均值 1.76 s，峰值 RSS 1463 MB；报告与标签/预测文件已刷新
- [x] **Pillow 跟踪复核**：截至 2026-12-30 PyPI 最新仍为 13.0.0（2026-10-16 发布），`CVE-2026-137940` 无修复版本；`ImageMath` 仍未被使用，核心镜像与 `ocsr-decimer` sidecar 镜像共用同一 Pillow 版本线，继续在 `SECURITY.md` 跟踪，修复发布后升级并重跑 `pip-audit`
- [x] 版本统一升至 `0.2.1`（前后端与 Tauri 壳 manifest、`Cargo.lock` app 条目、`.env.example`、`docs/api/openapi.json` 32 paths），新增 `docs/releases/v0.2.1.md`，更新双语 README、`docs/evaluation/README.md`、`production-deployment.md` §8、`ADR-0004`、`SECURITY.md`，CI 四 job 全绿后打 annotated tag `v0.2.1` 并发布 GitHub Release

---

## v0.2.1（2026-12-30）

- [x] **sidecar 冷启动修复**：`/health` 新增 `model_loaded: true|false`；新增 `POST /warmup`（RDKit 渲染阿司匹林小图触发权重下载+模型加载，返回 `status/model_loaded/engine/engine_version/elapsed_seconds/raw_smiles`，冷启动串行锁避免并发重复加载）；新增 CLI `python -m app.ocsr_sidecar.warmup`；Compose `ocsr-decimer` profile 增加一次性 `ocsr-decimer-warmup` 服务（依赖 sidecar 健康检查后自动预热）；文档明确“首次约 3 分钟 vs worker 默认 30 s 超时”的陷阱与等待 `model_loaded`/预热退出码 0 或临时调大 `OCSR_SIDECAR_TIMEOUT_SECONDS=300` 的做法；测试覆盖 model_loaded 状态迁移、/warmup 成功/token/503/500、CLI 对进程内 sidecar 往返与冷→热契约
- [x] **方括号定向修复**：`candidate_detector._vertical_lines_are_brackets()` 仅当所有长竖线（≥55% 高度，横向仍 <55%）都是方括号笔画（两端同向短横衬线 3px…25% 宽，在 480px 副本上检测）时放行，全局 `dominant_axis_or_table_lines` 规则不变；新增合成括号/非括号/括号+表格线测试；全语料 327 资产回归：候选 111→113（恰好 `p4:a1` 硼配合物、`p5:a0` 烯醇式姜黄素），0 丢失、0 新增误检，axis-only 拒收 220→218；标注 113/113：精确率 76.1%（86/113），vector 73.9%（17/23），OCSR 可用 74/113（65.5%），good_split 11；curcumin Scheme 1–4 召回 14/14（100%），可用 12/14；DECIMER 74 张复测：RDKit 有效 73/74（98.6%），参考精确 5/6，矢量 good_split 9/11 正确（`p5:a0` 精确命中、`p4:a1` 合理配位硼配合物），位图抽样 9/12 不变，耗时均值 1.76 s，峰值 RSS 1463 MB；报告与标签/预测文件已刷新
- [x] **Pillow 跟踪复核**：截至 2026-12-30 PyPI 最新仍为 13.0.0（2026-10-16 发布），`CVE-2026-137940` 无修复版本；`ImageMath` 仍未被使用，核心镜像与 `ocsr-decimer` sidecar 镜像共用同一 Pillow 版本线，继续在 `SECURITY.md` 跟踪，修复发布后升级并重跑 `pip-audit`
- [x] 版本统一升至 `0.2.1`（前后端与 Tauri 壳 manifest、`Cargo.lock` app 条目、`.env.example`、`docs/api/openapi.json` 32 paths），新增 `docs/releases/v0.2.1.md`，更新双语 README、`docs/evaluation/README.md`、`production-deployment.md` §8、`ADR-0004`、`SECURITY.md`，CI 四 job 全绿后打 annotated tag `v0.2.1` 并发布 GitHub Release

---

## v0.1.0 明确不做（范围保护）

- 临床诊断、治疗建议或处方推荐
- 自动判定药物疗效或安全性
- 自建大规模医学知识图谱
- 自训练基础大模型或化学视觉模型
- 自动保证复杂反应路线、R-group、聚合物、盐形式、混合物及 Markush 结构准确性
- 多租户 SaaS、团队协作、计费系统
- 将识别结果直接标记为“已确认的药物身份”
