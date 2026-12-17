# DFY — Personal AI Collaboration Terminal

**一个以个人为中心的 AI 协作终端。连接云端大模型与本地执行环境，让 AI 不仅能够对话，还能够理解上下文、管理知识、调用工具、辅助决策，并逐步形成持续进化的个人工作系统。**

DFY 是一个基于 Python、FastAPI、React、LangChain 和 Docker 构建的个人 AI 全栈项目。

项目采用云端大模型与本地 AI 协作的架构：

- **云端大模型**负责复杂推理、信息分析、任务规划和日常交互。
- **本地 AI 模型**负责知识整理、信息提取、分类和候选知识生成。
- **DFY 后台**负责工具调用、数据管理、知识检索、任务调度和实际操作。
- **用户**始终掌握最终决策权和关键操作授权权。

DFY 的目标不是简单地搭建一个 AI 聊天界面，而是建立一个能够持续积累知识、理解项目状态、管理长期上下文、辅助决策并在获得授权后执行任务的个人 AI 工作环境。

---

## ✨ 核心设计理念

DFY 围绕四个核心原则构建。

### 1. 云端思考，本地协作

利用云端大模型的推理能力，同时保留本地模型、本地数据和执行环境的独立性。

### 2. 知识持续积累

通过历史对话、项目资料和其他授权来源，逐步构建可检索、可追溯、可更新的个人知识体系。

### 3. AI 分析，用户决策

AI 可以独立分析信息、识别问题并提出建议，但不能将自己的判断视为用户授权。

### 4. 执行与授权分离

正式知识变更和关键操作必须经过明确的用户确认。AI 的建议、操作提案和实际执行是三个不同的环节。

---

## ✨ 核心功能

### 1. AI 多轮对话与流式交互

FastAPI 后端 + React 前端，前后端通过 SSE 流式通信。

主要能力：

- FastAPI 提供后端 API 服务，React 前端独立部署，由 Nginx 反代 `/api/` 到后端容器。
- SSE（Server-Sent Events）实时流式响应，含心跳帧保活。
- 前端手写流解析，支持工具调用状态提示与打字机节流。
- SQLModel + SQLite 持久化对话记录，支持历史消息读取与会话恢复。
- 模块化 System Prompt 管理，系统角色与行为规范拆分为独立 Markdown 模块加载。
- 主路由统一处理日常交互。

主路由是 DFY 的核心交互入口，负责理解用户需求、组织上下文、调用工具和生成回答。

### 2. AI 工具调用系统

通过 LangChain 将云端大模型与 DFY 后台工具连接，采用手写原生 Tool Calling 多步循环（支持连续多次工具调用）。

主路由根据用户当前需求，自主判断是否需要调用工具。

| 工具 | 主要用途 |
|---|---|
| `get_weather` | 天气查询 |
| `tavily_tool` | 网络搜索与外部信息检索 |
| `read_prompt_file` | 读取获准的提示词资料 |
| `read_knowledge_candidates` | 读取本地 AI 生成的候选知识 |
| `propose_knowledge_operation` | 创建待确认的知识操作 |
| `list_pending_knowledge_operations` | 查询待确认的知识操作 |
| `search_knowledge` | 按语义/关键词只读检索正式知识库 |
| `get_knowledge` | 按 knowledge_id 读取正式知识全文 |

工具采用独立模块组织，通过主路由统一注册和执行。

工具系统遵循最小权限原则：

- 只注册当前确实需要的工具。
- 读取工具与写入操作严格区分；检索类工具全部只读。
- 修改/删除必须持有真实的 knowledge_id，禁止编造。
- 模型不能调用未注册的工具。
- 工具执行结果必须以后台实际返回为准。
- 涉及正式知识变更时，不允许模型绕过用户确认。

### 3. 多模态图片理解

支持将图片与文本问题结合提交给 AI。

- 用户上传图片，一次对话可提交多张。
- 图片交由视觉模型分析，支持图片与文本联合输入。
- 根据请求类型选择相应的模型处理路径。
- 历史回灌时只保留最近一张图片的 Base64，其余降级为文字占位，避免上下文膨胀。

### 4. RAG 正式知识检索系统

DFY 使用本地向量存储构建正式知识检索能力。

核心技术：

- Redis Stack 向量存储。
- Ollama 本地模型服务。
- BGE-M3 Embedding 模型。
- 语义检索与上下文注入。

主路由在处理用户问题时，根据需要从正式知识库检索相关内容，将检索结果作为参考上下文交给大模型；模型也可通过 `search_knowledge` / `get_knowledge` 主动检索。

主要设计：

- 正式知识与候选知识分开存储。
- 返回结果带相似度分数，可设阈值过滤，避免凑数噪音。
- 保留知识来源和必要元数据。
- 限制检索结果数量与摘要长度，控制上下文规模。
- 检索失败时不应无条件阻断正常聊天。

### 5. 本地 AI 知识管理系统

本地 AI 知识管理员使用 Ollama 运行本地 Qwen 模型，承担知识整理工作。

主要职责：

- 分析授权采集的历史对话与项目资料。
- 提取具有长期价值的信息，整理知识结构。
- 识别重复、过时和相互矛盾的内容。
- 生成知识新增、修改、删除和保留建议。
- 保留知识来源和必要的关联信息。
- 将整理结果提交给 DFY 后台保存。

本地 AI 负责知识整理，不负责最终批准正式知识变更。

### 6. 候选知识与正式知识分离

DFY 将知识管理划分为两个独立层次。

**候选知识层**：保存本地 Qwen 生成的知识整理结果，属于待评估数据，不等同于正式知识。

**正式知识层**：保存经过用户确认、正式纳入知识体系的内容，由向量索引支撑语义检索。

两者相互独立，避免未经审核的模型输出直接污染正式知识库。

### 7. 知识操作审核与执行机制

提案、确认、执行相互分离：

1. Qwen 分析知识来源并生成候选记录。
2. DFY 后台保存候选知识。
3. 主路由读取候选记录并独立评估。
4. 主路由提出新增、修改或删除建议。
5. 后台创建待确认操作（独立存储，含操作类型、目标知识、前后内容、有效期）。
6. 前端展示具体操作内容。
7. 用户审核并明确确认。
8. 后端验证确认请求并执行正式知识库操作。
9. 后端返回实际执行状态。

权限边界：

- Qwen 负责分析和提出候选。
- 主路由负责独立评估和提出操作建议。
- 前端负责展示操作详情并收集用户最终确认。
- 后端负责验证确认请求并执行正式知识变更。
- 用户拥有最终审核权和授权权。

AI 创建待确认操作不代表操作已经批准，更不代表正式知识已经写入。

### 8. 云端推理与本地执行协作

| 组成部分 | 主要职责 |
|---|---|
| 云端大模型 | 日常对话、复杂推理、分析、规划和建议 |
| 本地 Qwen 模型 | 知识整理、分类、提取和候选生成 |
| DFY 主路由 | 统一交互、上下文组织、工具调用和任务协调 |
| DFY 后台 | 数据管理、知识检索、任务执行和操作验证 |
| 用户 | 最终决策、授权和关键操作确认 |

协作模式：

**理解任务 → 获取上下文 → 分析问题 → 制定方案 → 用户确认 → 后台执行 → 结果反馈 → 知识积累**

---

## 🏗️ 系统架构

前后端分离、模块化组织、Docker 容器化部署，由 Docker Compose 编排。

```text
                          用户
                           │
                           ▼
                    React 前端（Nginx）
                      /api/ 反代 ▼
                      FastAPI 后端（backend:8000）
                           │
               ┌───────────┼───────────┐
               ▼           ▼           ▼
            主聊天路由    RAG 检索     知识管理路由
               │           │           │
               │           ▼           ▼
               │       Redis Stack   操作管理模块
               │           │           │
               │        BGE-M3       用户确认接口
               │           │           │
               │        Ollama         ▼
               │                  正式知识库
       ┌───────┼───────────┐
       ▼       ▼           ▼
    云端模型   工具系统    Celery Worker
       │       │           │
       ▼       ▼           ▼
    外部 API  外部 API   Qwen3:8B → 候选知识
                           │
                           ▼
                        AI 回答

       SQLite / SQLModel · Redis · Docker Compose
核心数据流
日常聊天：用户 → React 前端 → FastAPI 主路由 → 上下文与 RAG 检索 → 云端大模型 → SSE 流式响应 → 用户

知识整理：历史对话及授权资料 → 本地 Qwen → 候选知识 → 候选区 → 主路由独立评估

正式知识变更：主路由提出建议 → 创建待确认操作 → 前端展示 → 用户确认 → 确认接口 → 正式知识库操作 → 结果验证

🛠️ 技术栈
分类	技术
开发语言	Python / TypeScript
后端框架	FastAPI
前端	React 18、TypeScript、Vite、Ant Design
前端部署	Nginx（静态资源 + /api/ 反向代理）
数据模型与校验	SQLModel、Pydantic
AI 编排	LangChain
云端大模型	DeepSeek API
本地模型运行	Ollama
本地语言模型	Qwen3:8B
本地 Embedding	BGE-M3
向量数据库	Redis Stack
后台任务	Celery
关系型数据存储	SQLite
网络搜索	Tavily
数据传输	SSE
容器化部署	Docker、Docker Compose
📂 项目目录
text
复制
DFY/
├── frontend/
│   ├── ui.py                    # 旧版 Streamlit 入口（保留，不参与容器运行）
│   └── web/                     # React 18 + TS + Vite 前端
│       ├── src/
│       │   ├── api/             # 接口封装（knowledge / history）
│       │   ├── assets/          # 头像、吉祥物等静态资源
│       │   ├── components/      # Mascot / MessageContent / Sidebar
│       │   ├── styles/          # markdown.css / mascot.css
│       │   └── utils/           # 图片压缩等工具
│       ├── public/
│       ├── Dockerfile
│       ├── nginx.conf           # 静态资源 + /api/ 反代 + SSE 免缓冲
│       ├── .env.example
│       └── package.json
├── core/
│   ├── RAG/
│   │   ├── ai_config.py
│   │   ├── knowledge_store.py
│   │   ├── knowledge_operations.py
│   │   ├── chat_history_collector.py
│   │   ├── celery_app.py
│   │   └── tasks.py
│   ├── Tookls/
│   │   ├── weather.py
│   │   ├── search.py
│   │   ├── knowledge.py
│   │   └── update.py
│   ├── config.py
│   ├── context_budget.py        # 上下文裁剪与预算控制
│   ├── image_utils.py
│   ├── logger.py
│   ├── middlewares.py
│   ├── prompt_loader.py
│   ├── response.py
│   └── exceptions.py
├── crud/                        # 数据访问层（chat / kb）
├── db/                          # 数据库连接与会话
├── models/                      # SQLModel 数据模型（chat / kb / knowledge）
├── routers/
│   ├── chat_router.py
│   ├── history_router.py
│   └── knowledge_router.py
├── schemas/                     # Pydantic 校验模型
├── tests/                       # 本地测试目录，不随仓库发布
├── prompts/                     # 不在仓库中，需自行创建（见下）
├── main.py                      # FastAPI 后端入口
├── requirements.txt
├── requirements-dev.txt
├── pytest.ini
├── Dockerfile
├── docker-compose.yml
├── .env.example
├── .gitignore
├── .dockerignore
├── LICENSE
└── README.md
实际目录以项目当前代码为准。

## prompts 目录说明

`prompts/` 不在本仓库中。该目录存放模块化的 System Prompt Markdown（身份规则、行为规范、工具使用说明等），属于个人定制内容，请自行创建并放入所需文件。启动前需保证 `prompts/` 目录存在且包含 `prompt_loader` 所需的 Markdown 文件。

🚀 部署与运行
环境要求
Windows、Linux 或 macOS
Python 3.11+
Docker Desktop 或 Docker Engine、Docker Compose
可用的云端大模型 API Key
启用本地模型和 Embedding 还需要 Ollama、Qwen3:8B、BGE-M3。

1. 获取项目
bash
复制
git clone https://github.com/YlT89/DFY.git
cd DFY
2. 配置环境变量
bash
复制
cp .env.example .env
填写云端模型 API Key、模型服务地址、Redis 连接配置等。请勿提交真实密钥。

前端环境变量在 frontend/web/ 下：

文件	加载时机	是否进构建产物
.env.development.local	仅 npm run dev	否
.env.local	所有模式，包括 npm run build	是，会被打进产物
.env.example	不加载，仅作模板	否
VITE_API_BASE_URL 留空即走相对路径，由 Nginx 的 /api/ 反代转发到后端容器——生产构建推荐留空。不要把任何密钥写进 .env.local 或任何 VITE_ 变量，Vite 注入的变量在构建产物里是明文。

3. 启动服务
bash
复制
docker compose up -d --build
只改 .py 或前端源码（挂载同步）：docker compose restart backend。改端口 / environment / healthcheck 等 compose 配置：docker compose up -d。

4. 访问
text
复制
前端：前端：http://localhost:18501
后端 API：后端 API：http://localhost:8001
端口与服务名以当前 docker-compose.yml 为准。

🔐 安全与数据管理
DFY 将 AI 的分析能力与实际执行权限分离。

主要原则：

API Key 等敏感信息通过环境变量管理，不在源代码中硬编码。
正式提示词与临时资料分开管理。
候选知识与正式知识独立存储，采集保留来源信息。
主路由不直接修改正式知识；模型不能批准自己的操作建议。
正式知识变更必须经用户明确确认，后台执行前验证操作状态，结果以实际返回为准。
不得将操作提案、用户初步要求或 AI 判断当作最终授权。

当前项目定位为**本地单用户环境，不引入身份认证与权限校验**：

- 后端 API 仅绑定 `127.0.0.1:8001`，不对外暴露。
- 前端默认监听 `0.0.0.0:18501`，如需限制为仅本机，可将 `docker-compose.yml` 中前端端口映射改为 `127.0.0.1:${FRONTEND_PORT:-18501}:80`。
- 因此，**不要把 DFY 直接暴露到公网**。若部署到云端或公网，必须先补充：用户身份认证、服务端授权校验、接口访问控制、操作审计。

🧭 后续方向
1. 自动化知识采集与增量管理
从历史对话和授权资料中持续提取，做去重、来源追踪、冲突识别，避免无意义膨胀。

2. 检索质量优化
当前相似度分布偏扁，需要按查询类型调阈值和重排策略，减少同域条目的假命中。

3. 分层上下文管理
按任务动态加载核心规则、领域知识和具体项目资料，降低无关上下文干扰。

4. 智能任务执行
扩展本地工具与后台任务能力，让 AI 从分析、建议走向经授权的实际执行。

5. 长期上下文与协作反馈闭环
让 DFY 持续追踪项目状态与历史决策，并把执行结果和后续反馈重新纳入知识整理。

🎯 项目愿景
DFY 希望成为一个真正属于个人的 AI 工作终端。

它不只是一个聊天机器人，也不只是一个 API 中转站。它应该逐步具备：

理解个人长期上下文的能力。
积累和管理个人知识的能力。
理解项目结构与当前状态的能力。
调用工具和协助完成实际任务的能力。
根据历史信息辅助分析和决策的能力。
在用户授权后执行具体操作的能力。
根据执行结果持续完善自身知识体系的能力。
让云端 AI 负责思考，让本地系统负责执行与积累，让用户始终掌握最终决策权。

DFY — Your Personal AI Collaboration Terminal.

Think with AI. Work with DFY. Stay in control.

```

## 📄 License

[MIT](./LICENSE)