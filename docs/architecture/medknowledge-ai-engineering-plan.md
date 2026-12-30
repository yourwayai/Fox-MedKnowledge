# MedKnowledge AI --- 正式工程实施方案

> 版本：0.1.0 规划稿\
> 日期：2026-12-26\
> 产品形态：Web 优先、桌面浏览器适配\
> 部署形态：Docker Compose 本地部署 / 自托管\
> 首版重点：AI PDF 阅读 + 化学结构识别\
> 产品语言：中文 / English
>
> **更新说明（2026-12-27）**：前端技术栈已由 [ADR-0001](../decisions/ADR-0001-architecture.md) 决策调整为复用 `yourwayai/fox` 的 Vite + React 18 + TypeScript + Tailwind + Zustand（`apps/web/`）。本文中出现的 Next.js / shadcn/ui 为初始规划快照，实际实现以 ADR-0001 为准。
>
> **解析引擎更新（2026-12-27）**：PDF 解析/渲染默认栈已由 [ADR-0003](../decisions/ADR-0003-pdf-parsing-license.md) 调整为 `pdfplumber` + `pypdfium2`（MIT / BSD-3-Clause / Apache-2.0），不随镜像分发 AGPL 许可的 PyMuPDF；文中 PyMuPDF 相关描述仅作初始规划参考。
>
> **化学识别更新（2026-12-30）**：核心化学闭环采用 RDKit（BSD-3-Clause）做 SMILES 校验与 `MolDraw2DSVG` 纯矢量 2D 渲染；候选检测使用 Pillow 启发式；DECIMER / MolScribe 作为可选 OCSR 引擎默认禁用且不进入核心镜像，隔离与许可证核验策略见 [ADR-0004](../decisions/ADR-0004-optional-ocsr-engines.md)。

------------------------------------------------------------------------

## 1. 项目定义

### 1.1 产品定位

MedKnowledge AI
是面向药学、临床医学、基础医学、生物医学、生命科学及相关专业学生的开源
AI 学习工具。首版聚焦专业 PDF
阅读、文档问答、化学结构图识别和结构结果核验。

它不是临床决策系统，也不以替代医生、药师或教师为目标。AI
输出用于学习和研究辅助，必须展示可追溯来源，并明确识别不确定性。

### 1.2 首版目标

**必须交付（P0）** 1. Docker Compose 一键启动核心服务。 2. Web 上传
PDF、阅读 PDF、查看解析状态。 3. 提取 PDF
文本、页面、图片和基础布局信息。 4. 对文档进行分块、索引和检索。 5.
用户配置自己的 LLM / Embedding API。 6. 基于当前 PDF
进行带页码引用的问答。 7. 检测文档中的化学结构候选图片。 8.
将候选图片交给 OCSR 引擎，输出 SMILES / MOL 等结构结果。 9. 使用 RDKit
对结构进行语法解析、标准化和基础校验。 10.
在阅读器中显示识别结果、置信/校验状态和人工修正入口。 11. 中英文
UI、提示词和专业术语字段。 12. 单元测试、集成测试、示例文档和安全说明。

**首版不做** - 临床诊断、治疗建议或处方推荐。 -
自动判定药物疗效或安全性。 - 自建大规模医学知识图谱。 -
自训练基础大模型或化学视觉模型。 -
自动处理所有复杂反应路线、手性结构和低质量扫描件。 - 多租户
SaaS、团队协作、计费系统。 - 将识别结果直接写成"已确认的药物身份"。

### 1.3 核心用户流程

1.  学生启动自托管服务并配置模型 API。
2.  上传一份有权使用的医学 / 药学 PDF。
3.  后台解析 PDF，保留页码、文本块、坐标和图片区域。
4.  学生打开阅读器，选择文本或页面区域提问。
5.  系统先检索当前文档证据，再调用 LLM 生成回答。
6.  回答中的每条关键陈述关联文档页码和文本片段。
7.  系统识别可能的化学结构图片，展示结构候选。
8.  学生查看结构图、SMILES、分子式及校验状态；必要时手动修正。
9.  学生可将问答和结构结果保存为学习笔记。

------------------------------------------------------------------------

## 2. 架构决策

### 2.1 总体架构

采用 **模块化单体 + 独立异步 Worker +
可插拔引擎适配器**。首版不采用微服务集群，避免过早引入服务治理成本。

``` text
┌─────────────────────────────────────────────────────────┐
│                     Web (Next.js)                       │
│ PDF Reader | AI Panel | Structure Viewer | Settings     │
└──────────────────────────┬──────────────────────────────┘
                           │ REST / SSE
┌──────────────────────────▼──────────────────────────────┐
│                    API (FastAPI)                        │
│ Auth | Documents | Chat | Retrieval | Structures        │
│ Provider Settings | Notes | Health                      │
└──────────────┬──────────────────────┬────────────────────┘
               │                      │
       ┌───────▼────────┐     ┌───────▼──────────────────┐
       │ PostgreSQL     │     │ Redis / Task Queue       │
       │ metadata       │     │ job status / queue       │
       └────────────────┘     └──────────┬───────────────┘
                                         │
                               ┌─────────▼──────────┐
                               │ Worker             │
                               │ PDF parse / OCR    │
                               │ image extraction   │
                               │ OCSR / RDKit       │
                               │ embedding / index  │
                               └──────┬─────────────┘
                                      │
                 ┌────────────────────┼──────────────────┐
                 │                    │                  │
          ┌──────▼──────┐      ┌──────▼──────┐    ┌──────▼──────┐
          │ MinIO       │      │ Qdrant      │    │ AI Provider │
          │ files       │      │ vectors     │    │ user API    │
          └─────────────┘      └─────────────┘    └─────────────┘
```

### 2.2 技术选型

  --------------------------------------------------------------------------------------
  层级                    首选                    说明
  ----------------------- ----------------------- --------------------------------------
  Web                     Next.js + TypeScript    桌面浏览器优先，响应式布局

  UI                      Tailwind CSS +          可访问、可定制
                          shadcn/ui               

  PDF 阅读                PDF.js                  页面渲染、文本层、坐标定位

  前端数据请求            TanStack Query          缓存、轮询任务状态

  后端                    Python + FastAPI        Python 科学计算生态

  ORM / Migration         SQLAlchemy 2 + Alembic  数据模型和迁移

  主数据库                PostgreSQL              用户、文档、任务、引用、结构元数据

  向量库                  Qdrant                  文档片段向量检索

  队列 / 缓存             Redis + Celery          长耗时解析任务

  对象存储                MinIO                   PDF、页面图、结构裁剪图

  PDF 解析                PyMuPDF + Docling       文本、布局、表格和页面元素

  OCR                     PaddleOCR（可选管线）   扫描件文字识别

  OCSR                    DECIMER / MolScribe     化学结构图识别；分别评估部署与许可证
                          适配器                  

  化学处理                RDKit                   SMILES 解析、分子属性和标准化

  分子展示                Ketcher / RDKit 生成 2D 编辑与展示分层设计
                          图                      

  LLM 接入                Provider Adapter；可选  OpenAI-compatible 与主流提供商
                          LiteLLM                 

  部署                    Docker Compose          本地自托管

  测试                    Pytest / Playwright     后端与端到端测试
  --------------------------------------------------------------------------------------

**重要工程约束** - 不将 DECIMER、MolScribe
的模型权重或容器假设为"开箱即用"。通过 `OCSRProvider`
接口隔离，部署时由用户选择安装对应引擎。 -
Docling、PaddleOCR、DECIMER、MolScribe
的模型权重、依赖和许可证分别核验；主项目许可证不能覆盖第三方组件。 -
首版默认不要求 GPU。CPU 模式可运行但处理速度可能较慢；GPU 是可选增强。 -
Embedding 模型必须与向量维度配置一致。更换模型时重建对应
collection，不能混用向量。 - API Key 不进入前端 bundle、日志、任务
payload 或普通数据库明文列。

### 2.3 模块边界

-   `document`: 文件上传、PDF 元数据、页面、文本块、图像区域。
-   `parsing`: PDF 解析、OCR、版面检测和解析结果统一化。
-   `chemistry`: 化学结构候选检测、OCSR、结构标准化和校验。
-   `retrieval`: 分块、Embedding、Qdrant 写入和混合检索。
-   `llm`: Provider 管理、模型能力声明、调用和流式输出。
-   `chat`: 会话、消息、引用、文档范围问答。
-   `learning`: 笔记和学习卡片（首版可只做最小数据模型）。
-   `storage`: 本地 / S3 兼容对象存储抽象。
-   `jobs`: 异步任务、重试、幂等和状态管理。

------------------------------------------------------------------------

## 3. 仓库目录结构

建议采用 Monorepo：

``` text
medknowledge-ai/
├── apps/
│   └── web/                         # Next.js 前端
│       ├── app/
│       │   ├── [locale]/
│       │   │   ├── library/
│       │   │   ├── documents/[id]/
│       │   │   └── settings/
│       │   └── api/                 # 仅必要的 Next 路由
│       ├── components/
│       │   ├── reader/
│       │   ├── chat/
│       │   ├── chemistry/
│       │   └── settings/
│       ├── lib/
│       ├── messages/                # en.json / zh-CN.json
│       └── tests/
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── api/
│   │   │   ├── deps.py
│   │   │   └── v1/
│   │   │       ├── documents.py
│   │   │       ├── jobs.py
│   │   │       ├── chat.py
│   │   │       ├── structures.py
│   │   │       └── settings.py
│   │   ├── core/                    # config, security, logging
│   │   ├── db/                      # session, base, migrations
│   │   ├── models/                  # SQLAlchemy models
│   │   ├── schemas/                 # Pydantic schemas
│   │   ├── services/
│   │   │   ├── documents/
│   │   │   ├── parsing/
│   │   │   ├── chemistry/
│   │   │   ├── retrieval/
│   │   │   ├── chat/
│   │   │   └── providers/
│   │   ├── adapters/
│   │   │   ├── storage/
│   │   │   ├── vectorstore/
│   │   │   ├── ocr/
│   │   │   ├── ocsr/
│   │   │   └── llm/
│   │   └── workers/
│   ├── alembic/
│   ├── tests/
│   └── pyproject.toml
├── packages/
│   └── api-client/                  # generated TS client (optional)
├── infra/
│   ├── docker/
│   ├── qdrant/
│   └── scripts/
├── docs/
│   ├── architecture/
│   ├── decisions/                   # ADRs
│   ├── api/
│   ├── development/
│   └── evaluation/
├── examples/
│   ├── sample.env
│   └── sample-documents/            # only openly licensed examples
├── scripts/
├── .github/
│   ├── workflows/
│   ├── ISSUE_TEMPLATE/
│   └── PULL_REQUEST_TEMPLATE.md
├── .env.example
├── docker-compose.yml
├── Makefile
├── LICENSE
├── README.md
├── CONTRIBUTING.md
├── SECURITY.md
└── CODE_OF_CONDUCT.md
```

------------------------------------------------------------------------

## 4. 数据库 Schema

使用 PostgreSQL 保存业务元数据；PDF
原件、页面图和结构裁剪图放对象存储；Embedding 放
Qdrant。不要把大文件或向量直接塞进 PostgreSQL。

### 4.1 核心实体关系

``` text
users
  ├── provider_configs
  ├── documents
  │     ├── document_pages
  │     ├── document_blocks
  │     ├── document_assets
  │     └── chemical_structures
  ├── chat_sessions
  │     └── chat_messages
  │            └── message_citations
  ├── jobs
  └── notes
```

### 4.2 表结构

#### `users`

  字段            类型           约束 / 说明
  --------------- -------------- ----------------------
  id              UUID           PK
  email           VARCHAR(320)   UNIQUE，可选登录模式
  password_hash   TEXT           仅启用账号密码时使用
  display_name    VARCHAR(120)   
  locale          VARCHAR(10)    默认 `en` 或 `zh-CN`
  created_at      TIMESTAMPTZ    
  updated_at      TIMESTAMPTZ    

单用户自托管模式可先采用安装级管理员或本地单用户模式，但仍保留 user_id
归属，避免未来迁移困难。

#### `provider_configs`

  字段                类型            说明
  ------------------- --------------- -------------------------------------------
  id                  UUID            PK
  user_id             UUID            FK users
  provider            VARCHAR(50)     openai-compatible / anthropic / gemini 等
  display_name        VARCHAR(120)    用户自定义名称
  base_url            TEXT            可选
  model_name          VARCHAR(160)    
  capabilities        JSONB           chat / vision / embedding
  encrypted_api_key   BYTEA 或 TEXT   应用层加密后保存
  is_default          BOOLEAN         
  created_at          TIMESTAMPTZ     

加密密钥通过部署环境变量提供，不存入数据库。若采用纯本地 BYO-key
模式，可由浏览器本地保存，但要明确浏览器存储风险；更稳妥的默认方案是后端加密保存。

#### `documents`

  ------------------------------------------------------------------------
  字段                    类型                    说明
  ----------------------- ----------------------- ------------------------
  id                      UUID                    PK

  user_id                 UUID                    FK users

  filename                TEXT                    原始文件名

  mime_type               VARCHAR(120)            

  file_size               BIGINT                  

  sha256                  CHAR(64)                文件完整性 / 去重辅助

  storage_key             TEXT                    对象存储 key

  title                   TEXT                    可从 PDF 元数据提取

  language                VARCHAR(20)             en / zh / mixed /
                                                  unknown

  page_count              INTEGER                 

  status                  VARCHAR(30)             uploaded / queued /
                                                  processing / ready /
                                                  failed

  parse_version           VARCHAR(40)             解析器版本

  error_message           TEXT                    面向用户的安全错误摘要

  created_at              TIMESTAMPTZ             

  updated_at              TIMESTAMPTZ             
  ------------------------------------------------------------------------

#### `document_pages`

  字段                 类型      说明
  -------------------- --------- --------------
  id                   UUID      PK
  document_id          UUID      FK documents
  page_number          INTEGER   从 1 开始
  width                FLOAT     页面坐标宽
  height               FLOAT     页面坐标高
  rendered_image_key   TEXT      可选
  text_content         TEXT      页面纯文本
  parse_metadata       JSONB     解析器信息

唯一约束：`(document_id, page_number)`。

#### `document_blocks`

  ----------------------------------------------------------------------------------
  字段                    类型                    说明
  ----------------------- ----------------------- ----------------------------------
  id                      UUID                    PK

  document_id             UUID                    FK

  page_id                 UUID                    FK document_pages

  block_index             INTEGER                 页面内顺序

  block_type              VARCHAR(30)             paragraph / heading / table /
                                                  caption / formula

  text_content            TEXT                    

  bbox                    JSONB                   页面坐标，统一定义坐标原点和单位

  section_path            TEXT\[\]                章节路径

  language                VARCHAR(20)             

  metadata                JSONB                   

  created_at              TIMESTAMPTZ             
  ----------------------------------------------------------------------------------

#### `document_assets`

  字段              类型          说明
  ----------------- ------------- ------------------------------------------
  id                UUID          PK
  document_id       UUID          FK
  page_id           UUID          FK
  asset_type        VARCHAR(30)   image / table_image / chemical_candidate
  storage_key       TEXT          裁剪图或资源 key
  bbox              JSONB         
  caption           TEXT          
  source_block_id   UUID          可选
  created_at        TIMESTAMPTZ   

#### `chemical_structures`

  -----------------------------------------------------------------------
  字段                    类型                    说明
  ----------------------- ----------------------- -----------------------
  id                      UUID                    PK

  document_id             UUID                    FK

  page_id                 UUID                    FK

  asset_id                UUID                    FK document_assets

  ocsr_engine             VARCHAR(40)             decimer / molscribe /
                                                  other

  engine_version          VARCHAR(80)             

  raw_smiles              TEXT                    原始识别结果

  canonical_smiles        TEXT                    RDKit 规范化结果

  isomeric_smiles         TEXT                    保留立体化学信息

  inchi                   TEXT                    可空

  inchikey                VARCHAR(64)             可空

  molecular_formula       VARCHAR(120)            可空

  molecular_weight        NUMERIC(14,5)           可空

  validation_status       VARCHAR(30)             valid / invalid /
                                                  uncertain /
                                                  needs_review

  validation_details      JSONB                   错误、警告、校验信息

  user_corrected          BOOLEAN                 是否人工修正

  created_at              TIMESTAMPTZ             
  -----------------------------------------------------------------------

不要把识别引擎输出的分数直接当成概率或结构正确率。保留原始输出、引擎版本、校验状态和人工修订记录。

#### `chat_sessions`

  字段          类型          说明
  ------------- ------------- --------------------
  id            UUID          PK
  user_id       UUID          FK
  document_id   UUID          可空，文档范围会话
  title         TEXT          
  created_at    TIMESTAMPTZ   
  updated_at    TIMESTAMPTZ   

#### `chat_messages`

  字段             类型           说明
  ---------------- -------------- ---------------------------
  id               UUID           PK
  session_id       UUID           FK
  role             VARCHAR(20)    system / user / assistant
  content          TEXT           
  model_provider   VARCHAR(50)    
  model_name       VARCHAR(160)   
  token_usage      JSONB          可空
  created_at       TIMESTAMPTZ    

#### `message_citations`

  字段              类型      说明
  ----------------- --------- ------------------
  id                UUID      PK
  message_id        UUID      FK chat_messages
  document_id       UUID      FK documents
  page_number       INTEGER   
  block_id          UUID      可空
  quote_text        TEXT      原文短摘录
  bbox              JSONB     可空
  relevance_score   FLOAT     可空

#### `jobs`

  -----------------------------------------------------------------------
  字段                    类型                    说明
  ----------------------- ----------------------- -----------------------
  id                      UUID                    PK

  user_id                 UUID                    FK

  document_id             UUID                    可空

  job_type                VARCHAR(40)             parse_pdf /
                                                  detect_structures /
                                                  index_document

  status                  VARCHAR(20)             queued / running /
                                                  succeeded / failed /
                                                  cancelled

  progress                SMALLINT                0--100

  stage                   VARCHAR(80)             

  attempts                INTEGER                 

  error_code              VARCHAR(80)             

  error_message           TEXT                    安全摘要

  started_at              TIMESTAMPTZ             

  finished_at             TIMESTAMPTZ             

  created_at              TIMESTAMPTZ             
  -----------------------------------------------------------------------

#### `notes`

  字段          类型          说明
  ------------- ------------- ----------
  id            UUID          PK
  user_id       UUID          FK
  document_id   UUID          可空
  title         TEXT          
  content_md    TEXT          Markdown
  source_refs   JSONB         引用来源
  created_at    TIMESTAMPTZ   
  updated_at    TIMESTAMPTZ   

### 4.3 数据库工程要求

-   所有表使用 UUID 主键。
-   所有用户资源查询都必须校验 `user_id`，防止越权访问。
-   文件删除时同步清理对象存储、Qdrant point 和关联记录。
-   使用 Alembic 管理迁移。
-   为
    `documents(user_id, created_at)`、`document_blocks(document_id, page_id)`、`jobs(status, created_at)`
    建索引。
-   对 `chemical_structures.inchikey`
    建普通索引；如需跨用户全局缓存，必须先设计许可和隐私隔离。
-   Qdrant point payload 至少包含
    `user_id`、`document_id`、`page_number`、`block_id`、`language`、`embedding_model`。
-   文档删除、用户删除、重建索引都要实现幂等任务。

------------------------------------------------------------------------

## 5. API 接口设计

统一前缀：`/api/v1`。使用 JSON；上传文件使用
multipart/form-data；问答流式输出使用 SSE。

### 5.1 Health / System

  Method   Path                         用途
  -------- ---------------------------- ----------------------
  GET      `/health`                    存活探针
  GET      `/api/v1/system/info`        版本、可用能力
  GET      `/api/v1/system/providers`   支持的 Provider 类型

### 5.2 Provider 配置

  Method   Path                                     用途
  -------- ---------------------------------------- --------------------------------
  GET      `/api/v1/settings/providers`             获取当前用户配置（不返回密钥）
  POST     `/api/v1/settings/providers`             新增 Provider
  PATCH    `/api/v1/settings/providers/{id}`        更新配置
  DELETE   `/api/v1/settings/providers/{id}`        删除配置
  POST     `/api/v1/settings/providers/{id}/test`   测试连接

创建配置示例：

``` json
{
  "provider": "openai-compatible",
  "display_name": "My LLM",
  "base_url": "https://api.example.com/v1",
  "model_name": "model-name",
  "api_key": "provided-by-user",
  "capabilities": ["chat"]
}
```

密钥只在创建 / 更新请求中接收，响应中永不回传明文。

### 5.3 Documents

  Method   Path                                    用途
  -------- --------------------------------------- --------------------
  POST     `/api/v1/documents`                     上传 PDF
  GET      `/api/v1/documents`                     文档列表
  GET      `/api/v1/documents/{id}`                文档详情
  DELETE   `/api/v1/documents/{id}`                删除文档及派生数据
  GET      `/api/v1/documents/{id}/pages/{page}`   页面信息
  GET      `/api/v1/documents/{id}/blocks`         文档块分页查询
  POST     `/api/v1/documents/{id}/reprocess`      重新解析
  GET      `/api/v1/documents/{id}/assets`         页面图片和候选结构

上传成功返回：

``` json
{
  "document_id": "uuid",
  "status": "queued",
  "job_id": "uuid"
}
```

### 5.4 Jobs

  Method   Path                         用途
  -------- ---------------------------- ----------------
  GET      `/api/v1/jobs/{id}`          获取任务状态
  POST     `/api/v1/jobs/{id}/cancel`   取消可取消任务

任务状态示例：

``` json
{
  "id": "uuid",
  "status": "running",
  "stage": "chemical_structure_recognition",
  "progress": 65
}
```

### 5.5 Chat / RAG

  Method   Path                                    用途
  -------- --------------------------------------- --------------
  POST     `/api/v1/chat/sessions`                 创建会话
  GET      `/api/v1/chat/sessions`                 会话列表
  GET      `/api/v1/chat/sessions/{id}`            会话详情
  POST     `/api/v1/chat/sessions/{id}/messages`   非流式问答
  POST     `/api/v1/chat/sessions/{id}/stream`     SSE 流式问答
  DELETE   `/api/v1/chat/sessions/{id}`            删除会话

提问示例：

``` json
{
  "question": "Explain the mechanism described in this section.",
  "document_id": "uuid",
  "page_scope": [4, 5, 6],
  "language": "en",
  "answer_level": "undergraduate"
}
```

回答结构建议：

``` json
{
  "message_id": "uuid",
  "answer": "…",
  "citations": [
    {
      "document_id": "uuid",
      "page_number": 5,
      "block_id": "uuid",
      "quote": "…"
    }
  ],
  "limitations": [],
  "model": {
    "provider": "openai-compatible",
    "name": "model-name"
  }
}
```

SSE
事件类型：`message_start`、`token`、`citation`、`message_end`、`error`。客户端必须处理断线重连、取消和重复事件。

### 5.6 Chemical Structures

  Method   Path                                  用途
  -------- ------------------------------------- -----------------------
  GET      `/api/v1/documents/{id}/structures`   获取文档结构识别结果
  GET      `/api/v1/structures/{id}`             结构详情
  POST     `/api/v1/structures/{id}/validate`    重新校验
  PATCH    `/api/v1/structures/{id}`             人工修正 SMILES
  POST     `/api/v1/structures/parse`            解析用户输入的 SMILES
  GET      `/api/v1/structures/{id}/image`       获取结构渲染图

人工修正请求：

``` json
{
  "smiles": "user-corrected-smiles",
  "note": "Corrected stereochemistry after checking the source figure."
}
```

服务端应保留
`raw_smiles`，将人工修正写入独立审计记录或版本字段，不可覆盖原始识别证据。

------------------------------------------------------------------------

## 6. 文档与化学结构处理 Pipeline

### 6.1 PDF Pipeline

``` text
PDF Upload
   |
   v
File Validation (MIME / size / page limit / malware policy)
   |
   v
Store Original File
   |
   v
PDF Metadata + Page Rendering
   |
   v
Text & Layout Extraction
   |
   +----> OCR fallback for scanned pages
   |
   +----> Extract tables / figures / captions
   |
   v
Normalize Blocks (page, bbox, type, text)
   |
   v
Chunk by headings / paragraphs
   |
   +----> Embedding -> Qdrant
   |
   +----> Detect chemical image candidates
               |
               v
          OCSR Adapter
               |
               v
          RDKit Parse / Sanitize
               |
               v
          Structure Result + Review UI
```

### 6.2 文档块设计原则

每个文本块都必须保留： - `document_id` - `page_number` - `block_id` -
`block_type` - `text` - `bbox` - `section_path` - `parser_version`

不要只保存拼接后的全文。没有页面和坐标信息，阅读器就无法可靠定位引用。

### 6.3 化学结构识别原则

1.  先检测结构候选区域，不要把所有图片都送入 OCSR。
2.  保留原始裁剪图、页面号和 bounding box。
3.  OCSR 输出必须保存原始字符串和引擎版本。
4.  RDKit 负责解析、sanitization、计算属性；解析成功不代表结构识别正确。
5.  对识别失败、低质量和立体化学不确定的结果标记 `needs_review`。
6.  提供人工修正，并保留修订历史。
7.  分子式或分子量只能作为辅助核验，不能单独证明分子身份。
8.  反应箭头、R-group、聚合物、盐形式、混合物和 Markush
    结构需要独立能力，不纳入首版准确性承诺。

### 6.4 OCSR Adapter 接口

``` python
from dataclasses import dataclass
from typing import Protocol

@dataclass
class OCSRResult:
    raw_smiles: str | None
    engine: str
    engine_version: str | None
    score: float | None
    warnings: list[str]

class OCSRProvider(Protocol):
    def recognize(self, image_bytes: bytes) -> OCSRResult:
        ...

class ChemistryValidator(Protocol):
    def validate(self, smiles: str) -> dict:
        ...
```

通过配置启用 DECIMER 或
MolScribe。若某引擎未安装，系统应显示能力不可用，而不是让整条 PDF
解析任务失败。

------------------------------------------------------------------------

## 7. Docker Compose 部署

以下 Compose 是开发 / 个人自托管起点。正式发布前应锁定镜像版本或
digest、设置强密码、启用备份并评估网络暴露面。`latest` 不适合生产环境。

### 7.1 `.env.example`

``` dotenv
# Application
APP_ENV=development
APP_SECRET_KEY=replace-with-long-random-secret
APP_ENCRYPTION_KEY=replace-with-32-byte-key
APP_BASE_URL=http://localhost:3000
LOG_LEVEL=INFO

# PostgreSQL
POSTGRES_DB=medknowledge
POSTGRES_USER=medknowledge
POSTGRES_PASSWORD=change-this-password
DATABASE_URL=postgresql+psycopg://medknowledge:change-this-password@postgres:5432/medknowledge

# Redis
REDIS_URL=redis://redis:6379/0

# Qdrant
QDRANT_URL=http://qdrant:6333
QDRANT_API_KEY=

# MinIO
MINIO_ROOT_USER=medknowledge
MINIO_ROOT_PASSWORD=change-this-minio-password
S3_ENDPOINT=http://minio:9000
S3_BUCKET=medknowledge
S3_ACCESS_KEY=medknowledge
S3_SECRET_KEY=change-this-minio-password
S3_REGION=us-east-1

# AI defaults (optional; users can configure in UI)
DEFAULT_LLM_PROVIDER=openai-compatible
DEFAULT_LLM_BASE_URL=
DEFAULT_LLM_MODEL=
DEFAULT_EMBEDDING_MODEL=
```

生成独立强随机密钥，不要在真实部署中复用示例值。若使用
Fernet，密钥格式应由应用初始化脚本生成，而不是直接把任意 32
字符字符串当作 Fernet key。

### 7.2 `docker-compose.yml`

``` yaml
services:
  web:
    build:
      context: .
      dockerfile: apps/web/Dockerfile
    environment:
      NEXT_PUBLIC_API_BASE_URL: http://localhost:8000
    ports:
      - "3000:3000"
    depends_on:
      api:
        condition: service_healthy
    restart: unless-stopped

  api:
    build:
      context: .
      dockerfile: backend/Dockerfile
    env_file: .env
    command: >
      sh -c "alembic upgrade head &&
             uvicorn app.main:app --host 0.0.0.0 --port 8000"
    ports:
      - "8000:8000"
    depends_on:
      postgres:
        condition: service_healthy
      redis:
        condition: service_healthy
      qdrant:
        condition: service_started
      minio:
        condition: service_started
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://localhost:8000/health')"]
      interval: 20s
      timeout: 5s
      retries: 5
    restart: unless-stopped

  worker:
    build:
      context: .
      dockerfile: backend/Dockerfile
    env_file: .env
    command: celery -A app.workers.celery_app worker --loglevel=INFO
    depends_on:
      api:
        condition: service_healthy
      redis:
        condition: service_healthy
    restart: unless-stopped

  postgres:
    image: postgres:16
    environment:
      POSTGRES_DB: ${POSTGRES_DB}
      POSTGRES_USER: ${POSTGRES_USER}
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD}
    volumes:
      - postgres_data:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U ${POSTGRES_USER} -d ${POSTGRES_DB}"]
      interval: 10s
      timeout: 5s
      retries: 10
    restart: unless-stopped

  redis:
    image: redis:7
    command: ["redis-server", "--appendonly", "yes"]
    volumes:
      - redis_data:/data
    healthcheck:
      test: ["CMD", "redis-cli", "ping"]
      interval: 10s
      timeout: 3s
      retries: 10
    restart: unless-stopped

  qdrant:
    image: qdrant/qdrant:v1.12.5
    volumes:
      - qdrant_data:/qdrant/storage
    # 本地开发可映射端口；生产自托管建议仅内部网络访问
    expose:
      - "6333"
    restart: unless-stopped

  minio:
    image: minio/minio:RELEASE.2024-12-18T13-15-44Z
    command: server /data --console-address ":9001"
    environment:
      MINIO_ROOT_USER: ${MINIO_ROOT_USER}
      MINIO_ROOT_PASSWORD: ${MINIO_ROOT_PASSWORD}
    volumes:
      - minio_data:/data
    expose:
      - "9000"
      - "9001"
    restart: unless-stopped

volumes:
  postgres_data:
  redis_data:
  qdrant_data:
  minio_data:
```

**Compose 注意事项** -
上述镜像版本是示例锁定值，发布前应核对官方兼容性、安全公告并更新到经过测试的版本。 -
`worker` 依赖 API 健康检查只是简化启动顺序；更合理的生产配置是让 API 和
worker 共用后端镜像，但分别启动，不应要求 worker 必须依赖 API 服务。 -
MinIO bucket 创建应通过独立 init job 完成，确保 bucket
存在后再接受上传。 - Next.js 浏览器端不能使用 Docker 内部服务名访问
API。开发环境可使用 `localhost`；反向代理部署时推荐统一 `/api`
域名路径。 - 如果浏览器直连 API，配置严格
CORS；如果走同源反向代理，优先使用同源路径。 - 默认不将
PostgreSQL、Redis、Qdrant、MinIO 管理端口暴露到公网。 - 为生产部署添加
Nginx / Caddy、TLS、备份、资源限制、日志轮转和只读容器策略。 -
若暂时不需要 MinIO，可用 Docker volume +
本地存储适配器简化开发，但必须保留 `StorageProvider` 抽象。

### 7.3 启动命令

``` bash
cp .env.example .env
# 编辑 .env，替换所有默认密码和密钥

docker compose build
docker compose up -d

docker compose ps
docker compose logs -f api worker
```

访问： - Web：`http://localhost:3000` - API
文档：`http://localhost:8000/docs` -
Health：`http://localhost:8000/health`

------------------------------------------------------------------------

## 8. 前端页面与交互

### 8.1 页面结构

``` text
/
├── /[locale]/library
├── /[locale]/documents/[documentId]
├── /[locale]/settings/models
├── /[locale]/settings/storage
└── /[locale]/about
```

### 8.2 阅读器布局

桌面端采用三栏可调整布局：

``` text
┌──────────────────────────────────────────────────────────────┐
│ Topbar: Document title | Search | Language | Settings        │
├───────────────┬──────────────────────────┬───────────────────┤
│ Outline       │ PDF Page                 │ AI Study Assistant│
│               │                          │                   │
│ Page list     │ Original document        │ Ask about selection│
│ Thumbnails    │ Text / image selection   │ Answer + citations│
│ Search hits   │ Chemical structure pins  │ Follow-up prompts │
│               │                          │                   │
└───────────────┴──────────────────────────┴───────────────────┘
```

### 8.3 化学结构交互

点击页面上的结构候选标记后，右侧抽屉显示： - 原始裁剪图片。 - OCSR
引擎和版本。 - 原始 SMILES。 - 规范化 SMILES（若成功）。 -
分子式、分子量（仅在可计算时展示）。 - 校验状态与警告。 -
"在结构编辑器中修正"操作。 - "询问 AI 解释该结构"操作。

所有字段应区分"机器识别""RDKit
计算""数据库匹配"和"用户确认"，避免把不同来源混为一谈。

### 8.4 国际化

-   默认支持 `en` 和 `zh-CN`。
-   UI 文案放在 locale JSON，不写死在组件。
-   数据库保留原始语言，不默认覆盖原文。
-   专业术语采用术语表：首选术语、同义词、英文、中文、来源。
-   AI 回答语言由用户选择；药品名、基因符号、蛋白质符号等保持规范写法。
-   数值、单位和小数格式按 locale 展示，但数据库保存标准数值和单位。

------------------------------------------------------------------------

## 9. 安全、隐私与合规

1.  PDF 是不可信输入。限制文件大小、页数、解压后资源规模和解析超时。
2.  校验 MIME、文件签名，不只相信扩展名。
3.  在隔离 Worker 中解析文件；限制 CPU、内存和网络访问。
4.  防止 PDF prompt
    injection：文档内容只能作为不可信证据，不能覆盖系统指令或触发工具权限。
5.  API Key 加密保存；日志中屏蔽密钥、Authorization header 和敏感 URL。
6.  用户数据按 user_id 隔离；每个文档、会话、任务、对象存储 key
    都要检查归属。
7.  删除文档必须清理原件、衍生图片、文本块、向量和缓存。
8.  默认本地自托管；若调用外部模型，上传内容会离开本机，必须在设置中明确告知。
9.  不上传或分发没有授权的教材、论文全文和商业数据库内容。
10. 对医学资料输出"学习用途，不构成诊疗建议"的提示；临床相关内容要求用户核对权威指南和原始文献。
11. 对第三方数据集、模型权重、字体和前端组件逐项记录许可证及归属。
12. 提供 `SECURITY.md` 和漏洞披露流程。

------------------------------------------------------------------------

## 10. 测试与质量评估

### 10.1 测试分层

-   Unit：解析器适配器、权限、分块、结构校验、Provider。
-   Integration：PostgreSQL、Redis、Qdrant、对象存储。
-   E2E：上传 PDF → 解析 → 阅读 → 提问 → 查看引用 → 结构识别。
-   Regression：固定样本文档的解析结果回归。
-   Security：越权访问、恶意 PDF、超大文件、提示词注入、密钥泄漏。

### 10.2 首版评估集

准备一组有明确授权的测试文档，覆盖： - 原生文本 PDF。 - 扫描 PDF。 -
双栏论文。 - 含表格、图注和公式的论文。 - 含清晰二维小分子结构的页面。 -
低分辨率结构图。 - 含手性键、杂环和多官能团的结构。 -
含多个结构并排的页面。

### 10.3 评估指标

  模块       指标
  ---------- -------------------------------------------------
  PDF 解析   页面文本完整度、块顺序、坐标定位准确性
  OCR        CER / WER
  RAG        Recall@k、引用命中率
  回答       事实正确性、引用支持率、无依据陈述率
  OCSR       分子图精确匹配率、原子/键识别率、立体化学准确率
  RDKit      解析成功率、sanitize 失败率
  系统       上传成功率、任务失败率、P50/P95 处理时间

不要只用"SMILES 字符串完全相同"衡量
OCSR。应使用分子图规范化比较，并单独评估立体化学；对
Markush、盐、混合物和反应图分开统计。

------------------------------------------------------------------------

## 11. 12 周开发任务拆解

### Sprint 0：工程准备（第 1 周）

-   [ ] 建仓库、分支策略、代码规范。
-   [ ] 初始化 Next.js / FastAPI。
-   [ ] 配置 Docker Compose 和 CI。
-   [ ] 建立环境变量和配置管理。
-   [ ] 写 ADR：模块化单体、存储、模型接入、OCSR 适配器。

### Sprint 1：文档基础（第 2--3 周）

-   [ ] 上传 PDF、文件校验和对象存储。
-   [ ] 文档列表、详情和删除。
-   [ ] PDF.js 阅读器。
-   [ ] PyMuPDF / Docling 解析。
-   [ ] 页面、文本块、bbox 入库。
-   [ ] 后台任务状态和失败重试。

### Sprint 2：AI 阅读（第 4--5 周）

-   [ ] Provider Adapter。
-   [ ] 用户配置 API Key / Base URL / Model。
-   [ ] 文档分块和 Embedding。
-   [ ] Qdrant 索引。
-   [ ] 文档范围问答。
-   [ ] SSE 流式输出。
-   [ ] 引用页码和原文定位。
-   [ ] 中英文 UI。

### Sprint 3：化学结构（第 6--8 周）

-   [ ] 页面图片和图表区域提取。
-   [ ] 化学结构候选检测。
-   [ ] OCSRProvider 抽象。
-   [ ] DECIMER 适配器实验和部署说明。
-   [ ] MolScribe 作为可选适配器评估。
-   [ ] RDKit 解析和结构属性计算。
-   [ ] 结构结果 UI 和人工修正。
-   [ ] 建立 OCSR 评估集。

### Sprint 4：稳定性与发布（第 9--12 周）

-   [ ] 端到端测试。
-   [ ] 文件安全和权限测试。
-   [ ] 删除级联和存储清理。
-   [ ] 任务重试、幂等和取消。
-   [ ] Docker 自托管文档。
-   [ ] 英文 README。
-   [ ] 中文文档。
-   [ ] Demo GIF / 截图。
-   [ ] 发布 `v0.1.0`。

### 12 周验收标准

-   用户可以通过 Docker Compose 在本机启动 Web、API、数据库、队列和
    Worker。
-   用户可以配置自己的模型 API。
-   可以上传并阅读 PDF。
-   对原生 PDF 和扫描 PDF 有明确的解析路径与失败提示。
-   AI 回答能够给出可点击的页码引用。
-   能对测试集中的化学结构图执行 OCSR，并展示识别失败或不确定状态。
-   RDKit 能对可解析结构执行基础校验和属性计算。
-   用户能够人工修正结构结果。
-   中文和英文 UI 均可完成核心流程。
-   文档删除后原件、派生数据和向量可被清理。
-   CI、基本安全测试和安装文档通过。

------------------------------------------------------------------------

## 12. GitHub 首版 README（可直接使用）

以下内容建议保存为仓库根目录 `README.md`。

------------------------------------------------------------------------

# MedKnowledge AI

**An open-source AI learning workspace for medicine, pharmacy,
chemistry, and life sciences.**

[English](#english) \| [简体中文](#简体中文)

> Learn from scientific documents. Understand molecular structures.
> Connect life-science knowledge.

MedKnowledge AI is an open-source, self-hosted AI learning assistant for
students in medicine, pharmacy, biomedical science, chemistry, and
related life-science disciplines.

The first release focuses on two workflows:

-   **AI PDF Reading** --- read scientific documents, ask questions, and
    trace answers back to source pages.
-   **Chemical Structure Recognition** --- detect chemical structure
    figures, convert recognition outputs into machine-readable formats,
    and validate structures with cheminformatics tools.

MedKnowledge AI is an educational tool. It is not a clinical decision
support system and does not provide diagnosis or treatment
recommendations.

## Features

### AI PDF Reader

-   Upload and read PDF documents.
-   Extract text, page structure, figures, and selected tables.
-   Ask questions about the current document.
-   Receive answers with page-level citations.
-   Support configurable LLM providers and models.

### Chemical Structure Intelligence

-   Detect candidate chemical structure regions in PDF pages.
-   Integrate Optical Chemical Structure Recognition (OCSR) engines.
-   Convert recognized structures into SMILES or other supported
    representations.
-   Validate and calculate molecular properties with RDKit.
-   Review and manually correct uncertain recognition results.

### Self-hosted and BYO API

-   Run locally with Docker Compose.
-   Configure your own model provider, API endpoint, and API key.
-   Keep document storage under your control.
-   Use optional local or remote AI services.

### Bilingual Interface

-   English and Simplified Chinese.
-   Original document text is preserved.
-   AI explanations can be requested in the preferred language.

## Project Status

**Early development --- planned v0.1.0**

The project is under active development. APIs, database schema,
deployment configuration, and supported engines may change before the
first stable release.

## Architecture

``` text
Web App (Next.js)
       |
       v
API (FastAPI)
       |
       +---- PostgreSQL: users, documents, jobs, citations
       |
       +---- Redis: background task queue
       |
       +---- Object Storage: PDF and extracted assets
       |
       +---- Qdrant: document embeddings
       |
       +---- Worker:
                PDF parsing / OCR
                Chemical image extraction
                OCSR adapters
                RDKit validation
                Embedding and indexing
       |
       +---- User-configured AI Providers
```

## Tech Stack

  Area                             Technology
  -------------------------------- -------------------------------
  Frontend                         Next.js, TypeScript
  UI                               Tailwind CSS, shadcn/ui
  PDF Viewer                       PDF.js
  Backend                          Python, FastAPI
  PDF Parsing                      PyMuPDF, Docling
  OCR                              PaddleOCR (optional pipeline)
  Chemical Structure Recognition   DECIMER / MolScribe adapters
  Cheminformatics                  RDKit
  Vector Search                    Qdrant
  Database                         PostgreSQL
  Task Queue                       Redis, Celery
  Object Storage                   MinIO
  Deployment                       Docker Compose

Third-party engines and model weights are optional integrations. Their
licenses, installation requirements, and model availability must be
checked independently.

## Quick Start

### Requirements

-   Docker Engine
-   Docker Compose plugin
-   Git
-   A model provider API key (optional for basic document parsing;
    required for LLM features)

### 1. Clone the repository

``` bash
git clone https://github.com/YOUR_ORG/medknowledge-ai.git
cd medknowledge-ai
```

### 2. Configure environment

``` bash
cp .env.example .env
```

Edit `.env` and replace all example passwords and secrets with strong
random values.

### 3. Start services

``` bash
docker compose build
docker compose up -d
```

### 4. Open the application

-   Web: http://localhost:3000
-   API: http://localhost:8000
-   API docs: http://localhost:8000/docs

> The initial setup may require database migrations and object-storage
> bucket initialization. Follow the deployment guide in `docs/` for the
> current release.

## Configure an AI Provider

Open **Settings → Models** and configure:

-   Provider type
-   API Base URL
-   API key
-   Model name
-   Model capabilities

Never commit API keys to Git. Do not share logs containing credentials
or authorization headers.

## Chemical Structure Recognition

The chemistry pipeline is designed around pluggable OCSR providers:

``` text
PDF page
   |
   v
Chemical candidate detection
   |
   v
OCSR provider (DECIMER / MolScribe)
   |
   v
SMILES / MOL output
   |
   v
RDKit parsing and validation
   |
   v
Structure preview and human review
```

A successful SMILES parse does not prove that the recognized structure
matches the source figure. Stereochemistry, salts, mixtures, Markush
structures, reaction schemes, and low-resolution scans may require
manual review.

## Roadmap

-   [x] Product scope and initial architecture
-   [ ] Docker-based development environment
-   [ ] PDF upload and reader
-   [ ] PDF text and layout extraction
-   [ ] User-configurable LLM providers
-   [ ] Document-grounded Q&A with citations
-   [ ] Chemical image candidate extraction
-   [ ] OCSR provider integration
-   [ ] RDKit validation and molecular properties
-   [ ] Structure review and correction UI
-   [ ] English and Simplified Chinese UI
-   [ ] `v0.1.0` self-hosted release

See [`docs/`](docs/) for the detailed engineering plan.

## Privacy and Safety

-   Documents are processed by your self-hosted services unless you
    configure an external provider.
-   When an external LLM or embedding provider is used, relevant
    document content may be sent to that provider.
-   Do not upload confidential, copyrighted, or personal data unless you
    have the right and authorization to do so.
-   AI-generated explanations may be incomplete or incorrect. Verify
    important statements against original sources and authoritative
    references.
-   This project is for education and research assistance, not
    diagnosis, prescribing, or treatment decisions.

## Contributing

Contributions are welcome.

Before opening a pull request:

1.  Read `CONTRIBUTING.md`.
2.  Add or update tests.
3.  Document changes to APIs and configuration.
4.  Do not include copyrighted medical documents or private data in test
    fixtures.
5.  Disclose new third-party dependencies and their licenses.

Please use GitHub Issues for bug reports and feature proposals.

## License

This project is intended to use the Apache License 2.0. The final
repository must include the license text and third-party attribution
notices. Individual model weights, datasets, and integrated tools may
have separate licenses.

## Acknowledgements

MedKnowledge AI builds on the work of the open-source scientific and
biomedical communities, including projects such as:

-   PyMuPDF
-   Docling
-   PaddleOCR
-   DECIMER
-   MolScribe
-   RDKit
-   Qdrant
-   PDF.js

All trademarks and project names belong to their respective owners.

------------------------------------------------------------------------

## 简体中文

**面向医学、药学、化学和生命科学专业学生的开源 AI 学习工作台。**

> 从专业文献中学习，理解分子结构，连接生命科学知识。

MedKnowledge AI 是一个开源、自托管的 AI
学习助手，服务于医学、药学、生物医学、化学及相关生命科学专业学生。

首版聚焦两个核心工作流：

-   **AI PDF
    阅读**：阅读专业文档、针对文档提问，并追溯回答对应的原文页码。
-   **化学结构识别**：检测 PDF
    中的化学结构图，将识别结果转换为机器可读格式，并使用化学信息学工具进行校验。

MedKnowledge AI
用于教育和研究辅助，不是临床决策系统，不提供诊断或治疗建议。

### 核心功能

**AI PDF 阅读** - 上传和阅读 PDF。 -
提取文本、页面结构、图片和部分表格。 - 基于当前文档向 AI 提问。 -
回答提供页码级引用。 - 支持用户配置模型服务商和模型。

**化学结构智能识别** - 检测 PDF 页面中的化学结构候选区域。 - 集成 OCSR
化学结构识别引擎。 - 将识别结果转换为 SMILES 等格式。 - 使用 RDKit
进行结构解析、基础校验和分子属性计算。 -
支持查看和人工修正不确定的识别结果。

**自托管与自带 API** - 通过 Docker Compose 本地部署。 -
自定义模型服务商、API 地址和 API Key。 - 文档存储由用户控制。 -
可使用本地或远程 AI 服务。

**中英文界面** - 支持英文和简体中文。 - 保留原始文档语言。 - 可选择 AI
解释语言。

### 项目状态

**早期开发阶段，计划发布 v0.1.0。**

API、数据库结构、部署配置和支持的引擎可能在首个稳定版本发布前调整。

### 快速开始

环境要求： - Docker Engine - Docker Compose 插件 - Git - AI 模型服务 API
Key（基础文档解析可不配置，AI 问答需要配置）

``` bash
git clone https://github.com/YOUR_ORG/medknowledge-ai.git
cd medknowledge-ai

cp .env.example .env
# 编辑 .env，替换示例密码和密钥

docker compose build
docker compose up -d
```

访问： - Web：http://localhost:3000 - API：http://localhost:8000 - API
文档：http://localhost:8000/docs

### 化学结构识别流程

``` text
PDF 页面
   |
   v
化学结构候选区域检测
   |
   v
OCSR 引擎（DECIMER / MolScribe）
   |
   v
SMILES / MOL 输出
   |
   v
RDKit 解析和校验
   |
   v
结构预览与人工核验
```

SMILES
解析成功不代表识别结果一定与原图一致。立体化学、盐形式、混合物、Markush
结构、反应路线和低分辨率扫描件可能需要人工核验。

### 路线图

-   [x] 产品范围与初始架构
-   [ ] Docker 开发环境
-   [ ] PDF 上传与阅读器
-   [ ] PDF 文本和版面解析
-   [ ] 用户自定义 LLM Provider
-   [ ] 带引用的文档问答
-   [ ] 化学结构候选区域提取
-   [ ] OCSR 引擎集成
-   [ ] RDKit 结构校验和分子属性
-   [ ] 结构查看与人工修正
-   [ ] 中英文界面
-   [ ] 发布 `v0.1.0`

### 隐私与安全

-   默认由用户自托管服务处理文档。
-   使用外部模型或 Embedding
    服务时，相关文档内容可能会发送给服务提供商。
-   未经授权，不要上传保密、受版权保护或包含个人信息的资料。
-   AI 生成内容可能不完整或不准确，重要结论应回到原文和权威资料核验。
-   本项目用于教育和研究辅助，不用于诊断、处方或治疗决策。

### 参与贡献

欢迎提交 Issue 和 Pull Request。

提交前请阅读
`CONTRIBUTING.md`，补充必要测试和文档，并说明新增依赖及其许可证。不要将受版权保护的医学文献或私人数据放入测试样本。

### 许可证

项目计划采用 Apache License
2.0。正式仓库应包含许可证全文和第三方归属声明。集成的模型权重、数据集和工具可能具有独立许可证。
