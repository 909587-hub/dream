# AI 文章工作台

从一个选题出发，七步做出一篇带配图和封面的成稿：

```
① 确认选题 → ② 搜集资料 → ③ 生成大纲（可编辑） → ④ 撰写正文 → ⑤ 章节配图 → ⑥ 排版 → ⑦ 封面
```

后端 **Python 3.12 + FastAPI + SQLAlchemy + SQLite**，前端 **Vue 3 + TypeScript + Vite + Pinia**。单人本地工具：只绑定 `127.0.0.1`、不做登录，数据落在本机 `data/`。

## 快速开始

### 本地开发

```bash
# 后端
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -e ".[dev]"
cp ../.env.example ../.env        # 填入 API Key
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001
# 启动时自动执行 Alembic 迁移，并启动任务 worker

# 前端（另开一个终端）
cd frontend
npm install
npm run dev                       # → http://localhost:5174，/api 与 /assets 代理到 8001
```

### 构建后单进程运行

```bash
cd frontend && npm run build      # 产物在 frontend/dist（脚本与样式在 /static/）
cd ../backend && .venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8001
# → http://127.0.0.1:8001/ 直接打开工作台；/projects/:id、/settings 由后端回退到 index.html
```

### Docker

```bash
cp .env.example .env              # 填入 API Key
docker compose up --build         # → http://127.0.0.1:8001/
```

镜像分两阶段构建（Node 构建前端 → Python 运行后端），`./data` 挂载为数据卷，`./config/models.json` 只读挂载，换模型不用重新构建。注意：只读挂载下设置页的「模型管理」可以查看和测试，但保存会被拒绝；需要在界面里改模型/供应商时，请把 compose 里该挂载改为可写（例如挂载整个 `./config` 目录），或在宿主机改文件后重启。

### 环境变量

`.env`（参考 `.env.example`，已在 `.gitignore` 中）里各角色的 API Key 之外，还有几个可选开关：

| 变量 | 默认 | 说明 |
|---|---|---|
| `API_PORT` | `8001` | FastAPI 监听端口 |
| `LOG_LEVEL` | `INFO` | 应用日志级别（JSON 行格式，见下） |
| `RATE_LIMIT_PER_MINUTE` | `60` | 每个 IP 每分钟允许启动的步骤任务数，`0` 关闭限流，超限返回 429 `rate_limited` |
| `DATA_DIR` | `<repo>/data` | SQLite 与生成图片的目录 |

### 导入旧版数据

旧版（Node 实现，代码已移除）遗留的 `data/projects/*.json` 可以导入 SQLite（默认跳过已存在的项目）：

```bash
backend/.venv/bin/python backend/scripts/import_json.py [--source DIR] [--overwrite]
```

## 统一模型配置

所有模型调用都从 `config/models.json` 取，**代码里不写死任何模型名**。换模型或换厂商可以改这个文件，也可以在界面左下角进入「模型与服务 → 模型管理」直接切换（见下文「模型管理」）。启动时界面左下角会逐个显示角色就绪状态。

配置分三层：

**providers** —— 服务商端点。内置火山方舟（`openai` 兼容协议）、Anthropic（`anthropic` 协议）、OpenAI 兼容端点三种，`apiKeyEnv` 指向 `.env` 里的变量名。模型调用全部由 `backend/app/providers/llm.py` 用 httpx 直连（`/chat/completions`、`/responses`、`/v1/messages`）。

**roles** —— 按**用途**声明模型，流水线只认角色名，不认具体型号：

| 角色 | 用途 | 说明 |
|---|---|---|
| `research` | 资料搜集 | 需要联网能力，走 `responses` API 带 `web_search` 工具 |
| `outline` | 大纲、资料归纳、封面创意 | 要求稳定输出 JSON |
| `writer` | 正文写作 | 温度高一些，上下文要大 |
| `vision` | 配图审核 | 看图判断是否贴题，需支持图片输入 |
| `image` | 封面与示意图生成 | 图片生成模型 |
| `reviewer` | 正文评审（参考打分） | 独立于写作模型给正文打分；未配置时正文步骤仍可做规则检查，只提示评审模型未出分 |

想把正文换成 Claude，只改一处：

```json
"writer": { "provider": "anthropic", "model": "claude-opus-4-20250514", "api": "chat" }
```

再在 `.env` 里补上 `ANTHROPIC_API_KEY` 即可；需要换端点时设 `ANTHROPIC_BASE_URL` 覆盖 `config/models.json` 里的 `baseUrl`。其余代码无需改动。

**search / imagePolicy** —— 搜索链路和配图策略，见下。

## 七步流水线

- **选题**：先让 `outline` 角色读原始选题与补充要求，给出体裁、主题、切入点、读者、要点等创作方向并确认；**没确认选题之前，后续步骤是锁住的**，只有确认过的方向会带进资料搜集。
- **资料**：先预览创作方向，确认主题和问题后再搜集。预览不改动原稿，重新搜集会清除下游成果。
- **大纲**：章节、要点、引用资料编号、配图提示、建议字数，全部可在界面上编辑、增删、调序
- **正文**：3000 字以内整篇写作，长文分节起草。自动校审检查意图、深度、自然度、逻辑、事实、角色和字数，目标范围 ±10%，低于 90 分、严重问题或超出范围时最多修订两轮。保留较优稿，问题独立显示，不进入排版。审核只对照已有材料，不能替代人工核实。自动修订会增加模型用量。
- **配图**：按章节检索新闻页/官网原图，校验尺寸并打分排序，每节给出多个候选，点缩略图换图
- **排版**：把正文、选定配图、署名和参考资料合成最终 HTML / Markdown，内置多套主题，可预览、可导出
- **封面**：文本模型读完正文提炼画面创意，结合文中真实配图素材，由图片模型出多张变体供挑选

每一步的产物都落在 SQLite（`artifacts` 表，保留版本），刷新页面、重启服务都不丢，也可以单独重做某一步 —— 重做上游会自动清掉下游失效的产物（排版不清封面；换配图只清排版）。

长任务统一走 job：`POST /api/projects/{id}/steps/{step}` 创建任务 → `GET /api/jobs/{id}/events`（SSE）推送 `progress` / `retry` / `done` / `error` / `canceled`，支持断线续传、取消和失败重试。除七步外，`review` 也可以作为任务步骤发起（正文评审），不占步骤条位置，不算进七步进度。

每一步都是一个带版本的 **Skill**（`topic` / `research` / `outline` / `content` / `illustrate` / `layout` / `cover` / `review`）：界面上「查看详情」会展示本次真正会提交给模型的输入、提示词、角色与模型、参数和输出契约（`POST /api/projects/{id}/skills/{skill}/preview`，纯拼装、不调模型），以及最近几次实际提交的快照（`GET /api/projects/{id}/skill-runs`，存 `skill_runs` 表）。

## 选题推荐、正文评审与模型管理

**选题推荐（首页）**：选一个行业（内置 20 个常见行业，可自行输入），后端并发检索权威新闻、官方网站和社交平台的最新动态，可选参考全网热榜（微博 / 百度 / 今日头条，跨平台聚类、热度分、10 分钟缓存与失败隔离，来源可在 `config/hot_sources.json` 配置），交给 `outline` 角色归纳选题卡片：类型（热点 / 常青 / 高频）、标题与标题候选、切入角度、理由、关键词、推荐框架、点击潜力、工作量、评分拆分与来源。评分按 `热度×0.3 + 相关度×0.4 + 切入价值×0.3` 后端重算，叠加内容风格加成（≤ +2），并执行黑名单过滤、相似标题去重、近 7/30 天历史降权与热点/常青/高频配比。首页可打开「选题偏好」配置关注领域、目标读者、内容风格、黑名单、常青方向、默认是否参考热榜与每次推荐数量（保存在 `data/topic_profile.json`）。检索全部失败或没有结果时会明确标黄提示，不会伪造选题。点击「用这个选题 →」会把标题、角度、理由、来源带入新建选题弹窗，并把 `topicMeta`（关键词 / 类型 / 框架 / 总分）写入项目 `requirements.topicMeta`，供后续历史去重使用。接口：`POST /api/topics/suggest`（`{ "industry": "...", "includeHot"?: bool, "limit"?: int }`）、`GET/PUT /api/topics/profile`，与步骤任务共用按 IP 的限流。

**正文评审（正文步骤内，「评审（参考）」卡片）**：对已生成的正文做两件事——
- 确定性规则检查：套话/模板腔、小标题样式、收尾段句式重复、段落长短变化、`[n]` 引用标注、跨节重复片段、破折号密度、章节字数偏离大纲，共 8 项；
- 独立评审模型打分：由 `reviewer` 角色读大纲与正文，给出 1–5 分总分、分维度得分与理由、写得好的地方、问题与修改建议。分数只用于横向比较提示词效果，不作权威结论。

评审结果存为 `review` 产物；重做资料、大纲或正文会清掉旧评审（避免分数对不上新正文），单独重做评审则覆盖。`reviewer` 未配置或调用失败时规则检查结果照常返回，界面提示「评审模型未出分」。

**模型管理（设置页 /「模型与服务」）**：
- 角色区：为每个角色切换供应商和模型（测试连接后返回的模型列表会作为输入框候选）；
- 供应商区：改显示名称、接口类型（`openai` / `anthropic`）、Base URL、API Key，可测试连通性（只拉 `/models` 列表，不产生生成费用）、删除未被角色占用的供应商，以及新增供应商；
- 密钥只写入 `.env`（文件权限 600）并更新当前进程环境变量，配置文件里只保留环境变量名；任何接口响应都不回显密钥原文。
- 接口：`GET /api/models`、`PUT /api/models/roles/{name}`、`PUT/DELETE /api/models/providers/{name}`、`POST /api/models/providers/{name}/test`。

## 可观测与运维

- **结构化日志**：应用日志是每行一个 JSON（`ts` / `level` / `logger` / `message` / `requestId` + 任务字段 `jobId`、`projectId`、`step`、`durationMs` 等）。每个 HTTP 请求读入或生成 `X-Request-ID` 并回写响应头，日志里用同一个 `requestId` 串联；任务 runner 记录 `job_started` / `job_succeeded` / `job_failed` / `job_canceled` / `job_crashed`。
- **用量统计**：每次成功的模型调用（三种文本协议 + 图片生成）按 role / provider / model 记录 token 用量到 `usage` 表，失败或取消的任务也会把已产生的调用记下来。`GET /api/projects/{id}/usage` 返回按角色汇总（`calls`、`inputTokens`、`outputTokens`、`costUsd`；`costUsd` 暂记 0，未内置价目表）。
- **限流**：步骤任务创建接口与选题推荐接口按客户端 IP 做滑动窗口限流（默认 60 次/分钟，`RATE_LIMIT_PER_MINUTE=0` 关闭），防止误点或脚本把付费调用打爆；单进程内存实现，多 worker 时需换共享存储。

## 配图：优先真实原图

1. 从章节正文和配图提示提取中英文检索词，优先抓取本节引用的资料页；
2. 抓取这些页面里的图片 —— 优先 `og:image` 和带 `<figcaption>` 的 `<figure>`；
3. 逐张校验：能否访问、真实宽高（直接读 JPEG/PNG/GIF/WebP 文件头）、是否是图标或埋点像素；
4. 打分排序：权威域名、政府/教育站点、有图注、尺寸大、横图、关键词匹配都会加权；
5. 默认视觉复核，按语义 45%、主体 25%、画质 15%、来源 10%、时间 5% 评分。默认 85 分自动选用，未达标时尝试换词重搜；
6. 默认无图或复核后仍未达标时按本节正文生成 AI 示意图，保留原候选。关闭视觉审核后仅无图时自动生成。可在配图操作栏临时关闭自动生成，或在设置中修改默认值。锁定后重新找图会跳过该节。

抓取前做 SSRF 校验：仅允许 http(s)，DNS 解析结果必须是公网地址，重定向逐跳校验，限制响应体大小。

`config/models.json` 里的 `imagePolicy` 控制这套策略：

- `minWidth: 480` —— 低于此宽度直接淘汰（国内门户正文主图常为 550px，App 下载条和图标多在 440px 以下）
- `trustedDomainHint` —— 加权的权威域名清单，可自行增删
- `candidatesPerSection` —— 每节保留几个候选供挑选
- `fallbackToGenerated` —— 置 false 则宁缺毋滥，不用 AI 补图

## 封面：按内容和素材生成

1. 文本模型**读完正文**，提炼出具体可画的画面创意（主体、构图、色调、氛围、负面约束）；
2. 把创意连同**文中选用的真实配图**一起喂给图片模型，让封面主体和配色贴合内容；
3. 一次出多张变体，界面上挑选，选定后排版预览立即带上封面。

提示词里硬性禁止画面出现文字、水印、logo，并要求留出标题叠字的空间。

## 资料可溯源

正文里用到的数据带 `[n]` 标注，对应资料清单的编号；排版时文末自动附上实际引用到的参考资料列表。写作提示词里明确要求：**资料里没有的数字一律不写**，宁可留白也不编造。

## 目录结构

```
config/models.json          统一模型配置 —— 要改模型只改这里
backend/
  app/
    main.py                 FastAPI 入口、lifespan、SPA 静态托管
    settings.py             pydantic-settings 读取 .env
    model_config.py         加载并校验 config/models.json
    db.py                   SQLAlchemy async engine / session / 迁移
    models.py               ORM：Project, Artifact, Job, JobEvent, Asset, Usage
    schemas.py              Pydantic 请求模型
    logging_setup.py        JSON 结构化日志 + 请求 ID
    api/                    routers：health, projects, jobs, pipeline, usage, models, topics, skills
    services/               业务编排：projects / jobs / artifacts / importer / usage / rate_limit / search_status / models_admin / skill_runs
    pipeline/               七步流水线 research / outline / content / illustrate / layout / cover + review / topics + handlers
    skills/                 每步一个 Skill：MANIFEST + 提交预览（复用 pipeline 的提示词，不调模型）
    providers/              llm.py（chat / responses / anthropic）、search.py、scrape.py、image.py
    workers/                asyncio 任务 runner、handler 注册表
  migrations/               Alembic
  scripts/import_json.py    导入旧版 data/projects/*.json
  tests/                    pytest（含黄金基准、E2E 专用后端 e2e_app.py）
frontend/
  src/
    api/                    HTTP 客户端（projects / jobs / health）
    stores/                 Pinia：projects、job（SSE 进度）、ui、health
    composables/            useStepJob
    router/                 Vue Router：/、/projects/:id、/settings
    views/                  HomeView、WorkbenchView、SettingsView
    components/             AppSidebar、NewTopicModal、七个 Step* 面板、OutlineSectionEditor、ModelAdminPanel、SkillPanel 等
    utils/                  steps、markdown
    styles/main.css
  e2e/                      Playwright 用例与 E2E 后端启动脚本
  playwright.config.ts
data/                       运行时数据：app.db + assets/（gitignore）
docs/architecture.md        技术框架与阶段说明
docs/topic-selection-plan.md 选题系统开发方案（M1–M3 已实现：`pipeline/topics.py` / `topic_scoring.py` / `hotlists.py`、`services/topic_profile.py`、`config/hot_sources.json`）
Dockerfile                  多阶段镜像：Node 构建前端 → Python 运行后端
docker-compose.yml          单容器编排（127.0.0.1:8001，挂载 data/ 与 config/models.json）
.github/workflows/ci.yml    后端 / 前端 / 镜像构建三组 CI 任务
```

## 测试与检查

```bash
# 后端
cd backend
.venv/bin/pip install -r requirements-dev.lock   # 或 pip install -e ".[dev]"
.venv/bin/pytest                 # 全部单测 + 接口测试（不访问外部网络）
.venv/bin/ruff check .
.venv/bin/ruff format --check .
.venv/bin/pyright

# 前端
cd frontend
npm run typecheck                # vue-tsc
npm test                         # Vitest（只跑 src/ 下的用例）
npm run test:e2e                 # 先 vite build，再用 Playwright 跑主流程
```

依赖用锁文件固定版本：`backend/requirements.lock`（运行时，镜像用）、`backend/requirements-dev.lock`（运行时 + 测试/检查工具，开发与 CI 用）、`frontend/package-lock.json`。`.github/workflows/ci.yml` 在每次 push 到 `main` 和 PR 时跑三组任务：后端（ruff / ruff format / pyright / pytest）、前端（vue-tsc / Vitest / Playwright）、镜像构建（`docker build`，不推送）。

E2E 不碰 `data/`、不花钱：`e2e/server.sh` 用临时 `DATA_DIR` 和端口 8011 启动 `backend/tests/e2e_app.py`，复用真实的 FastAPI / SQLite / 任务 runner / SSE / 排版 / 导出，只把调用外部模型与搜索的函数换成确定性假数据。

## 已知限制

**联网搜索依赖方舟 `web_search` 插件。** 该插件是独立计费的内容插件（开通地址：https://console.volcengine.com/common-buy/CC_content_plugin ）。**当前环境已开通并实测可用**：检索走真实结果（左下角「联网搜索」显示 `✓`，`/api/health` 里 `ark.probed=true, degraded=false`）。若换到未开通的环境，接口会返回 `ToolNotOpen`，搜索链路自动降级到占位数据：流程能完整跑通，但资料和配图不是真实检索结果，界面和资料页会明确标黄提示。左下角「联网搜索」有三档状态，不会拿凭证齐全冒充可用：`待实测 ?`、`✓`（实测成功）、`未开通（占位兜底）!`。想换别的搜索源，在 `backend/app/providers/search.py` 里加一个 provider，并在 `config/models.json` 的 `search.chain` 里排上即可。

**部分站点抓不到图。** 境外站点可能受网络限制连不上；少数站点的图片完全由 JS 渲染，静态 HTML 里没有图片地址。这类页面会自然落空，由其他候选页或 AI 兜底补上。

**单进程任务队列。** worker 跑在应用进程内（Uvicorn 单 worker），同项目同一时间只允许一个任务；要横向扩展需改成独立 worker + Redis，见 `docs/architecture.md` 的暂缓项。
