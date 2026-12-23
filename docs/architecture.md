# 技术框架（Python + FastAPI + Vue）

> 目标：在保留现有产品能力与核心设计（角色化模型配置、七步流水线、原图优先配图、产物落盘与下游失效、SSE 进度）的前提下，把原型升级为可维护、可测试、可部署的完整项目。

## 1. 定位与默认假设

- **默认形态**：单人本地工具，本机运行、数据在本地，服务只绑定 `127.0.0.1`，不做登录。
- 预留升级点：将来要多用户/私有部署，只换三处 —— PostgreSQL、会话鉴权、独立 worker/队列（arq + Redis）。
- 保留 `config/models.json` 为唯一模型配置源，代码里不写死模型名。

## 2. 总体架构

```
dream/
├── backend/                      Python 3.12+
│   ├── app/
│   │   ├── main.py               FastAPI 入口、lifespan、请求 ID 中间件、SPA 静态托管
│   │   ├── settings.py           pydantic-settings 读取 .env
│   │   ├── model_config.py       加载并校验 config/models.json
│   │   ├── db.py                 SQLAlchemy async engine / session / 启动时跑迁移
│   │   ├── models.py             ORM：Project, Artifact, Job, JobEvent, SkillRun, Asset, Usage
│   │   ├── schemas.py            Pydantic 请求/响应模型
│   │   ├── logging_setup.py      JSON 结构化日志
│   │   ├── errors.py             统一错误类型与错误响应
│   │   ├── api/                  routers：health, projects, jobs, pipeline, usage, models, topics, skills（限流依赖在 api/deps.py）
│   │   ├── services/             业务编排：projects / jobs / artifacts / importer / usage / rate_limit / search_status / models_admin / skill_runs
│   │   ├── pipeline/             七步流水线 research / outline / content / illustrate / layout / cover + review / topics + handlers
│   │   ├── skills/               每步一个 Skill（MANIFEST + 提交预览）；只拼装输入/提示词，不调模型
│   │   ├── providers/            llm.py（chat / responses / anthropic）、search.py、scrape.py、image.py
│   │   └── workers/              asyncio 任务 runner、handler 注册表、context / errors
│   ├── migrations/               Alembic
│   ├── scripts/import_json.py    旧 data/projects/*.json 导入 SQLite（CLI）
│   ├── tests/                    pytest（含 golden/ 黄金基准、e2e_app.py E2E 专用后端）
│   ├── pyproject.toml
│   └── requirements.lock / requirements-dev.lock
├── frontend/                     Vue 3 + TypeScript + Vite
│   ├── src/
│   │   ├── api/                  HTTP 客户端（client / projects / jobs / health / models / topics / skills）
│   │   ├── stores/               Pinia：projects、job（SSE 进度）、ui、health
│   │   ├── composables/          useStepJob
│   │   ├── router/               Vue Router：/、/projects/:id、/settings
│   │   ├── views/                HomeView、WorkbenchView、SettingsView
│   │   ├── components/           步骤面板、大纲编辑、配图选择、预览、弹层等
│   │   ├── utils/                steps、markdown
│   │   ├── types/
│   │   └── styles/main.css
│   ├── e2e/                      Playwright 用例与 E2E 后端启动脚本
│   └── playwright.config.ts
├── config/models.json            统一模型配置（唯一模型配置源）
├── data/                         运行时数据：app.db + assets/（gitignore）
├── Dockerfile / docker-compose.yml
├── .github/workflows/ci.yml      CI：后端检查 / 前端检查与 E2E / 镜像构建
└── docs/architecture.md
```

> 迁移前的旧版 Node 实现（原 `server/`、`web/` 与根目录 `package.json`）已删除，需要对照时见 git 历史 `380a1ab`。`data/projects/*.json` 旧数据仍可用 `backend/scripts/import_json.py` 导入。

## 3. 后端选型

| 用途 | 选型 | 说明 |
|---|---|---|
| 语言与包管理 | Python 3.12+、venv + pip、`pyproject.toml` | 依赖锁定用 `requirements.lock`（运行时）与 `requirements-dev.lock`（开发/CI），由干净 Python 3.12 环境 `pip freeze` 生成 |
| Web 框架 | **FastAPI** + Uvicorn | 自动 OpenAPI、Pydantic 校验、原生 async；SSE 用 `StreamingResponse` 或 `sse-starlette` |
| 配置 | Pydantic v2 + **pydantic-settings** | `.env` 与 `config/models.json` 启动时强校验，fail fast |
| 数据库 | **SQLAlchemy 2.0（async）+ aiosqlite + Alembic** | 单文件 `data/app.db`；模型迁移有版本；Drizzle 等价物即 Alembic |
| 任务执行 | **持久化 jobs 表 + 应用内 asyncio worker** | lifespan 启动；事件写库供 SSE 重放；支持取消、重试退避、幂等 |
| HTTP 客户端 | **httpx**（async）+ **tenacity** | 统一超时、重试退避、限流 |
| 网页解析 | **BeautifulSoup4 + lxml**；图片宽高直接解析 JPEG/PNG/GIF/WebP 文件头 | 替换正则解析；不引 Pillow |
| 排版渲染 | 沿用 `_HTML_TEMPLATE` 字符串模板 + 手写 `esc()` 转义（迁移前实现的设计） | 与黄金基准逐字一致，不引 Jinja2 / markdown-it |
| 模型调用 | 全部 **httpx** 直连：OpenAI 兼容 `/chat/completions`、`/responses`，Anthropic `/v1/messages`；tenacity 重试 408/409/429/5xx 与网络错误（当前 openai/anthropic SDK 已改用 httpx2、参数集合随版本变动，不引入） | 统一 `Provider` 接口，能力声明：vision / json / web_search / stream |
| 可观测 | stdlib logging + JSON formatter（`app/logging_setup.py`）、请求 ID 中间件（`X-Request-ID` 透传/生成） | 日志结构化、可检索；任务日志带 jobId / projectId / step |
| 测试 | **pytest + pytest-asyncio + httpx ASGITransport + respx** | respx mock 外部 HTTP，测试不花钱 |
| 代码质量 | **Ruff**（lint + format）、**Pyright**（standard 模式）、GitHub Actions（`.github/workflows/ci.yml`） | CI：lint + typecheck + 单测 + E2E + docker build |

## 4. 前端选型

| 用途 | 选型 | 说明 |
|---|---|---|
| 框架 | **Vue 3（`<script setup>`）+ TypeScript + Vite** | 组件化实现七步工作台（`frontend/src`） |
| 路由 | Vue Router | 项目列表 / 工作台 / 设置 |
| 状态 | Pinia | 项目数据、任务进度、健康状态 |
| UI 组件 | 不引第三方 UI 库 | 沿用迁移前界面的视觉语言（`src/styles/main.css` 自定义 CSS），体积小、无额外构建配置 |
| Markdown | 自写轻量渲染 `src/utils/markdown.ts` | 先转义再产出白名单标签（标题/引用/列表/粗体/代码/引用角标），单测覆盖 XSS |
| 进度推送 | 创建 job 后用 **EventSource** 订阅 `GET /api/jobs/{id}/events` | 支持 `Last-Event-ID` 断线续传 |
| 质量 | Vitest + Vue Test Utils、Playwright（e2e）、`vue-tsc` | CI 同后端（未引 ESLint / Prettier） |

## 5. API 设计

长任务统一走 **job**，与 HTTP 连接解耦：

- `GET /api/health` — 角色就绪、搜索状态、主题、封面风格、配图策略
- `GET/POST /api/projects`，`GET/PUT/DELETE /api/projects/{id}`
- `POST /api/projects/{id}/steps/{step}` → `202 { "job_id": ... }`；与已有活动任务冲突返回 409 `job_conflict`；带 `idempotencyKey` 重复提交返回同一任务
- `GET /api/jobs/{id}` — 状态、进度、结果摘要
- `GET /api/jobs/{id}/events` — SSE，事件 `progress` / `retry` / `done` / `error` / `canceled`，每条带序号 `id`；支持 `Last-Event-ID` 请求头或 `?after=` 断线续传
- `POST /api/jobs/{id}/cancel` — 取消排队中或运行中的任务
- `POST /api/jobs/{id}/retry` — 失败/已取消的任务重新入队（新 job 保留历史）
- 同步/轻量操作保留直接接口：
  - `POST /api/projects/{id}/layout`（纯函数，立即返回）
  - `PUT /api/projects/{id}/outline`（保存前端编辑的大纲）
  - `PUT /api/projects/{id}/illustrate/{section_id}/choose`
  - `PUT /api/projects/{id}/cover/choose`
  - `POST /api/projects/{id}/brief/preview`（选题步骤“分析创作方向”，调 `outline` 角色拆敏感题目，不改动原稿）、`PUT /api/projects/{id}/brief`（保存确认后的创作方向，供资料步骤使用，需先有 research 产物）
- 选题（第 0 步）：确认创作方向后写入 `projects.requirements`（`topic` / `notes` / `requirements.brief`）；未确认之前前续步骤在前端锁定，且只有确认过的方向会传给资料步骤
- 选题推荐：`POST /api/topics/suggest`（`{ "industry": "...", "includeHot"?: bool, "limit"?: int }`）→ 并发检索 + 可选热榜（`pipeline/hotlists.py`）→ `outline` 角色归纳选题卡片 → 后端评分/黑名单/去重/历史降权/配比（`pipeline/topic_scoring.py`），返回 `profileApplied` / `hotClusters` / `stats`；与步骤任务共用按 IP 限流
- 选题偏好：`GET/PUT /api/topics/profile`（`services/topic_profile.py`），保存在 `data/topic_profile.json`，默认配置 `config/hot_sources.json`；新项目的 `requirements.topicMeta`（关键词/类型/框架/评分）用于近 30 天历史去重
- 模型管理：`GET /api/models`（角色/供应商脱敏视图）、`PUT /api/models/roles/{name}`（切供应商/模型）、`PUT /api/models/providers/{name}`（新增/修改供应商，`apiKey` 写 `.env`）、`DELETE /api/models/providers/{name}`（被角色占用时 400）、`POST /api/models/providers/{name}/test`（拉模型列表测连通性，不生成内容）
- 技能：`GET /api/skills`（列出每个步骤对应的 Skill 及其版本）、`POST /api/projects/{id}/skills/{skill}/preview`（纯拼装本次会提交给模型的输入/提示词/角色与模型/参数/输出契约，不调模型）、`GET /api/projects/{id}/skill-runs?skill=&limit=`（最近几次实际提交的快照）
- 导出与预览：`GET /api/projects/{id}/export.html`、`export.md`、`preview`
- 用量：`GET /api/projects/{id}/usage` —— 按角色汇总模型调用的次数与 token
- 限流：`POST /api/projects/{id}/steps/{step}` 与 `POST /api/topics/suggest` 按客户端 IP 限流（`RATE_LIMIT_PER_MINUTE`，默认 60，0 关闭），超限返回 429 `rate_limited`
- 静态资源：`GET /assets/{name}`（映射到 `data/assets/`）；前端构建产物在 `/static/`（`GET /` 与前端 history 路由由 `SPAStaticFiles` 托管，找不到文件时回退 `index.html`，未知 `/api/*` 仍返回 404）
- 错误格式统一：`{ "error": { "code", "message", "details" } }` + 合适的 HTTP 状态码
- OpenAPI 由 FastAPI 自动生成；前端类型可用 `openapi-typescript` 生成，保持契约一致

## 6. 数据模型（SQLite）

| 表 | 关键字段 | 说明 |
|---|---|---|
| `projects` | id, topic, notes, requirements(JSON), created_at, updated_at | 项目主表 |
| `artifacts` | id, project_id, step, version, data(JSON), created_at | 每步产物，保留历史版本；上游重做时在事务内删除/失效下游；`review` 也作为产物步存储（不占步骤条，重做 research / outline / content 时清除） |
| `jobs` | id, project_id, step, status, params(JSON), attempts, error, created_at, started_at, finished_at | 状态：queued / running / succeeded / failed / canceled |
| `skill_runs` | id, job_id(唯一), project_id, skill, skill_version, status, params(JSON), snapshot(JSON), artifact_version, error, created_at / started_at / finished_at | 每个 job 实际提交给模型的输入、提示词、角色模型、参数与产物版本快照；`snapshot` 结构与 Skill 预览一致 |
| `job_events` | job_id, seq, event, payload(JSON), created_at | SSE 重放与审计 |
| `assets` | id, project_id, kind(original/generated), source_url, local_path, width, height, page_url, site_name, caption, credit, sha256, created_at | 图片元数据；原图可溯源 |
| `usage` | id, project_id, job_id, role, provider, model, input_tokens, output_tokens, cost_usd, created_at | token 与费用统计 |

## 7. 核心设计约束

- **任务不依赖 HTTP 连接**：客户端断开不影响执行；服务重启时把残留 running 任务标记为 failed，可重试。
- **并发控制**：同一项目同一时间只允许一个 job 运行（应用锁 + DB 约束）。
- **事务**：产物写入 + 下游失效在同一事务内完成。
- **幂等**：job 带参数哈希/幂等键，避免重复点击重复扣费。
- **SSRF 防护**：`scrape` 请求前先 DNS 解析，拒绝私网/回环/链路本地地址；限制重定向次数、响应大小与 content-type。
- **提示词与步骤同源**：各步骤的提示词就在对应的 `app/pipeline/<step>.py` 里，不集中抽到单独目录；改提示词时同步更新对应的单测 / 黄金用例。
- **LLM 输出校验**：Pydantic 模型校验，失败时带错误信息自动重试一次。
- **凭据**：只从环境变量 / `.env` 读取，不进日志。
- **旧数据迁移**：`backend/scripts/import_json.py` 把 `data/projects/*.json` 导入 `projects` + `artifacts`（默认跳过已存在项目，`--overwrite` 覆盖）。

## 8. 环境与运行

- 开发：
  - 后端 `cd backend && .venv/bin/uvicorn app.main:app --reload --port 8001`（`API_PORT` 默认 8001；本机 8000 被其他项目占用；启动时自动执行 Alembic 迁移并启动任务 worker）
  - 前端 `cd frontend && npm run dev`（Vite 代理 `/api`、`/assets` 到 8001；dev 端口 5174）
  - 后端测试/检查：`.venv/bin/pytest`、`.venv/bin/ruff check .`、`.venv/bin/pyright`；依赖锁定用 `backend/requirements.lock`（运行时）与 `requirements-dev.lock`（开发/CI），由干净 Python 3.12 环境 `pip freeze` 生成
- 可观测相关环境变量：`LOG_LEVEL`（默认 `INFO`）、`RATE_LIMIT_PER_MINUTE`（默认 60，0 关闭）
- 前端测试/检查：`npm run typecheck`、`npm test`（Vitest）、`npm run test:e2e`（先 `vite build`，再 Playwright 跑主流程）
- Docker：根目录 `Dockerfile` + `docker-compose.yml`（`docker compose up --build` → `http://127.0.0.1:8001/`）
- 生产：`vite build` 产物由 FastAPI 的 `SPAStaticFiles` 托管（history 路由回退到 `index.html`），单容器；`data/` 作为卷持久化
- 静态资源前缀：前端构建产物放 `/static/`（`vite.config.ts` 的 `build.assetsDir`）；`/assets/` 留给运行时图片（`data/assets/`），两者不冲突
- 进程模型：Uvicorn 单 worker（应用内 worker）；横向扩展时改为独立 worker 进程 + Redis
- 健康检查：`/api/health`；优雅退出：lifespan 取消运行中任务并落库

## 9. 迁移路线与验收

| 阶段 | 内容 | 验收 | 状态 |
|---|---|---|---|
| 0 脚手架 | FastAPI 工程、models.json Pydantic 校验、Vue + Vite 工程、`/api/health` | 前后端能启动联通 | ✅ 完成 |
| 1 数据与任务 | SQLite/Alembic、JSON 导入脚本、jobs + SSE 重放、取消/重试 | 旧项目可导入；创建 job 断线重连仍能看到进度 | ✅ 完成 |
| 2 Provider 与流水线 | 按现有逻辑 1:1 移植七步；pytest 黄金用例（排版输出、图片尺寸解析、打分、宽松 JSON 解析） | 核心函数测试全绿 | ✅ 完成 |
| 3 前端 | 七步工作台组件化：选题、资料、大纲编辑、正文、配图换图、排版预览、封面选择、导出 | Playwright 走通主流程 | ✅ 完成 |
| 4 加固交付 | SSRF、限流、结构化日志、usage 统计、Dockerfile/compose、CI | 单容器启动；CI 全绿 | ✅ 完成 |

> 阶段 2 说明：`app/pipeline/handlers.py` 在启动时注册 research / outline / content / illustrate / cover / review 六个任务 handler；layout 是纯函数，走同步接口，选题步骤走 `brief/preview` 同步接口、不是 job（确认后把创作方向存回 `projects.requirements`）。
> 失效规则：重做 research / outline / content / illustrate 会清掉下游产物；重做 research / outline / content 会清掉旧 `review` 产物；排版不清封面；重出封面或换封面时若已排版则按原主题重排；换配图只清排版。
> 缺上游产物时启动步骤返回 400（"请先生成大纲" / "请先生成正文"）。抓图前做 SSRF 校验（仅 http(s)、DNS 结果须为公网地址、重定向逐跳校验、限制响应体大小）。
> 黄金基准：`backend/tests/golden/golden.json` 由迁移前的 Node 实现生成（该实现已从仓库删除，见 git 历史 `380a1ab`），排版 / 大纲归一化 / 字数 / 图片尺寸逐字对比。

> 阶段 3 说明：`frontend/src` 全部为 Vue 3 `<script setup>` + TypeScript 组件：`AppSidebar`（项目列表、健康状态）、`NewTopicModal`、`StepTabs`、七个步骤面板（`StepTopic` / `StepResearch` / `StepOutline` / `StepContent` / `StepIllustrate` / `StepLayout` / `StepCover`）、`SkillPanel`、`ModelAdminPanel`、`OutlineSectionEditor`、`ProgressBox`、`DegradedNote`、`LightboxView`、`ToastHost`；Pinia stores：`projects`（项目与产物）、`job`（EventSource 进度、取消、断线兜底查询）、`ui`（toast / 弹层 / 新建选题预填）、`health`（含 `applyRoles` 就地刷新角色状态）。
> 长任务统一走 `useStepJob().runStep()`：POST 启动 → EventSource 订阅 → 完成后刷新项目与列表；取消弹「任务已取消」，失败弹错误信息。样式不再依赖第三方 UI 库，沿用迁移前界面的视觉语言并对齐新类名。
> 大纲编辑在本地副本上进行（`JSON` 深拷贝，避免 `structuredClone` 无法克隆 Vue 响应式代理），保存后回写项目。
> E2E：`frontend/playwright.config.ts` 启动 `frontend/e2e/server.sh`（临时 `DATA_DIR`、端口 8011、`backend/tests/e2e_app.py`），后者复用真实的 FastAPI / SQLite / 任务 runner / SSE / 排版 / 导出，只把会调用外部模型与搜索的流水线函数换成确定性假数据；E2E 用冻结的 `backend/tests/fixtures/models.json`（`CONFIG_PATH` 覆盖仓库配置，真实 Key 在启动时被替换成假值）；`e2e/workbench.spec.ts` 覆盖新建校验、选题确认、七步主流程（含改大纲、换图、换主题、选封面、导出 HTML/MD、预览、刷新持久化、删除）、取消运行中任务与失败提示。Vitest 用例只跑 `src/**/*.{test,spec}.ts`，不跑 `e2e/`。

> 选题与 Skill 说明：**选题**是第 0 步，`StepTopic.vue` 先调 `POST /api/projects/{id}/brief/preview`（`outline` 角色给出体裁/主题/切入点/读者/要点/避坑等创作方向），用户确认后写入 `requirements.brief`，没确认之前后续步骤在前端锁定；确认过的方向由 `handle_research` 以 `confirmed=` 传给 `run_research`。每一步都是带版本的 **Skill**（`app/skills/`：`topic` / `research` / `outline` / `content` / `illustrate` / `layout` / `cover` / `review`，每个目录有 `MANIFEST` 和 `preview()`，复用 `pipeline/` 里的提示词拼装、不调模型）；任务 runner 在每次提交时把输入、提示词、角色模型与参数快照写入 `skill_runs` 表，界面「查看详情」即读 `skill-runs` 与 `preview` 接口。
> 阶段 4 说明：结构化日志用标准库 `logging` + JSON formatter，每条带 `requestId`（请求中间件读 `X-Request-ID` 或生成，并回写响应头）；任务 runner 记录开始/结束/失败日志（jobId、projectId、step、durationMs）。
> 用量统计：provider 层（`providers/llm.py` 的三种协议与 `providers/image.py`）在每次成功调用后通过 `app/services/usage.py` 的上下文收集器上报 role / provider / model / input_tokens / output_tokens，worker 在任务收尾（成功、失败、取消、重试前）统一写入 `usage` 表；`GET /api/projects/{id}/usage` 返回按角色汇总。
> 限流：`app/services/rate_limit.py` 的进程内滑动窗口限流，挂在步骤任务创建接口上（`RATE_LIMIT_PER_MINUTE`，默认 60，0 关闭），超限 429 `rate_limited`。
> 交付：根目录 `Dockerfile`（Node 22 构建前端 → Python 3.12-slim 运行，依赖从 `backend/requirements.lock` 安装）、`docker-compose.yml`（`127.0.0.1:8001`、`./data` 卷、`config/models.json` 只读挂载）、`.github/workflows/ci.yml`（后端 lint/typecheck/pytest、前端 typecheck/vitest/e2e、docker build）。
> 未做/保持现状：`usage` 的 `cost_usd` 暂记 0（单价随厂商变动，未内置价目表）；限流是单进程内存实现，多 worker 时需换成共享存储；真实模型链路仍需在有 API Key 的环境实测（当前环境已验证方舟连通性与 `web_search` 真实检索可用，七步全链路尚待完整跑通一轮）。
> 清理：旧版 Node 实现（`server/`、`web/`、根目录 `package.json`）已删除，仓库只保留 FastAPI + Vue 一套代码；需要对照迁移前实现时见 git 历史 `380a1ab`。
> 旧版功能回迁：原 Node 版在 `dccf3d0` 里有的「模型管理、正文评审、选题推荐」已 1:1 移植到 FastAPI + Vue —— 后端 `services/models_admin.py` + `api/models.py`、`pipeline/review.py`（`review` job 步骤，8 项规则检查 + `reviewer` 角色独立打分）、`pipeline/topics.py` + `api/topics.py`；前端 `components/ModelAdminPanel.vue`（设置页）、`StepContent.vue` 的评审卡片、`HomeView.vue` 的选题推荐（`ui.openNewTopic(prefill)` 带入新建弹窗）。`config/models.json` 与 `.env` 的读写路径可通过 `app.state.model_admin` 注入，测试与 E2E 都使用临时副本，不触碰仓库文件。
> E2E 补充：`e2e/workbench.spec.ts` 还覆盖首页选题推荐与预填新建、正文步骤的评审卡片（打分/维度/问题/规则检查）、设置页模型管理（切角色模型并刷新侧栏、测试连接并缓存模型候选、校验并增删供应商）。`backend/tests/e2e_app.py` 对模型管理使用临时 `ModelAdmin` 副本，假 `test_provider` 不触网。

## 10. 暂缓项（需要时再加）

- 多用户鉴权与权限（users 表 + 会话/JWT）
- PostgreSQL、独立 worker 队列（arq + Redis）
- 对象存储（S3/OSS）、文章版本 diff、批量生成、模板管理
