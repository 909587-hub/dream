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

想把正文换成 Claude，只改一处：

```json
"writer": { "provider": "anthropic", "model": "claude-opus-4-20250514", "api": "chat" }
```

再在 `.env` 里补上 `ANTHROPIC_API_KEY` 即可；需要换端点时设 `ANTHROPIC_BASE_URL` 覆盖 `config/models.json` 里的 `baseUrl`。其余代码无需改动。

**search / imagePolicy** —— 搜索链路和配图策略，见下。

## 七步流水线

- **选题**：先让 `outline` 角色读原始选题与补充要求，提炼只用于资料搜集的搜集方向（主题与范围、想弄清的核心问题、要避开的方向）并确认；**没确认选题之前，后续步骤是锁住的**，搜集方向只作用于资料搜集，不进入大纲与正文提示词。
- **资料**：先确认搜集方向（主题和核心问题）后再搜集。多角度搜索后先按 URL（忽略协议、`www`、锚点与跟踪参数）和标题去重，再逐篇抓取整页正文保存到 `sources[].content`（单页最多 5 万字，记录抓取成功/失败/空正文状态），同时下载校验网页配图到 `data/assets` 本地素材库并记录远程原图地址；界面可展开查看全文和已保存配图。抓取正文时会去掉页面外壳（导航、推荐、评论、反馈）、社群引流、免责声明/版权、文末相关阅读链接等无关内容，只抓到导航的页面记为“未提取到正文”；不同链接抓到相同正文时只保留第一篇，其余记为“正文与其他资料重复”。资料不够时可以**按缺口补搜**（把归纳出的资料缺口或手动填写的缺口转成检索词再搜一轮，新资料去重抓取后与原资料合并重新归纳）或**手动补充资料**（贴入链接自动抓取正文与配图，或直接粘贴正文），两种补充都不需要重跑整个资料步骤；预览不改动原稿，重新搜集会清除下游成果。
- **大纲**：标题、标题候选（3–5 个，点击可替换主标题）、结尾提问，以及章节、要点、引用资料编号、配图提示、建议字数，全部可在界面上编辑、增删、调序；小标题优先判断句或数字句。文风只读取作者档案（语言风格 / 写作习惯 / 禁止事项 / 创作偏好 / 文风样例），不再使用项目级 `requirements.style` 或大纲 `tone`；素材直接使用资料搜集保存的 `sources[].content` 网页正文，不使用 digest 摘要/要点/引述，按来源数量公平分配字数预算并截断。
- **正文**：整篇一次生成，不再按章节拆写，保证全文连贯；前言用具体事实、场景或问题切入，结尾收在一句判断或大纲给的提问上；同样只按作者档案定文风，把资料搜集保存的全部可用正文交给模型（大纲 `sourceIndexes` 标注的重点素材拿到更高字数配额；旧产物没有正文时才回退检索摘要）。生成后直接返回正文，不自动审读或修订。
- **配图**：先复用资料搜集阶段保存到本地的配图素材，不合适时再按章节检索新闻页/官网原图并校验尺寸，每节给出多个候选，点缩略图换图；可选视觉审核只判断图片是否合适并给出理由，不做数值打分；视觉审核与封面参考使用原始远程地址，正文与界面展示使用本地 `/assets/` 地址
- **排版**：把正文、选定配图、署名和参考资料合成最终 HTML / Markdown，内置多套主题，可预览、可导出
- **封面**：文本模型读完正文提炼画面创意，结合文中真实配图素材，由图片模型出多张变体供挑选

每一步的产物都落在 SQLite（`artifacts` 表，保留版本），刷新页面、重启服务都不丢，也可以单独重做某一步 —— 重做上游会自动清掉下游失效的产物（排版不清封面；换配图只清排版）。

长任务统一走 job：`POST /api/projects/{id}/steps/{step}` 创建任务 → `GET /api/jobs/{id}/events`（SSE）推送 `progress` / `retry` / `done` / `error` / `canceled`，支持断线续传、取消和失败重试。

每一步都是一个带版本的 **Skill**（`topic` / `research` / `outline` / `content` / `illustrate` / `layout` / `cover`）：界面上「查看详情」会展示本次真正会提交给模型的输入、提示词、角色与模型、参数和输出契约（`POST /api/projects/{id}/skills/{skill}/preview`，纯拼装、不调模型），以及最近几次实际提交的快照（`GET /api/projects/{id}/skill-runs`，存 `skill_runs` 表）。

## 选题推荐与模型管理

**选题推荐（首页）**：选一个行业（内置 20 个常见行业，可自行输入），后端并发检索权威新闻、官方网站和社交平台的最新动态，可选参考全网热榜（微博 / 百度 / 今日头条，跨平台聚类、热度分、10 分钟缓存与失败隔离，来源可在 `config/hot_sources.json` 配置），交给 `outline` 角色归纳选题卡片：类型（热点 / 常青 / 高频）、标题与标题候选、切入角度、理由、关键词、推荐框架、点击潜力、工作量、评分拆分与来源。评分按 `热度×0.3 + 相关度×0.4 + 切入价值×0.3` 后端重算，叠加内容风格加成（≤ +2），并执行黑名单过滤、相似标题去重、近 7/30 天历史降权与热点/常青/高频配比。首页可打开「选题偏好」配置关注领域、目标读者、内容风格、黑名单、常青方向、默认是否参考热榜与每次推荐数量（保存在 `data/topic_profile.json`）。检索全部失败或没有结果时会明确标黄提示，不会伪造选题。点击「用这个选题 →」会把标题、角度、理由、来源带入新建选题弹窗，并把 `topicMeta`（关键词 / 类型 / 框架 / 总分）写入项目 `requirements.topicMeta`，供后续历史去重使用。结果头部可点「🔄 换一批」，把已展示标题作为 `exclude` 重新推荐（模型提示避开 + 后端相似度过滤，淘汰数计入 `stats.filteredExcluded`）。首页还会读取 `GET /api/topics/history-stats` 显示历史项目摘要（项目数 / 平均分 / 常用框架）。勾选多个选题后可以「🧩 组合选题」合并成一个新选题，或「📚 拆成系列」按指定篇数（2–8）策划连载，结果同样可一键带入新建弹窗。接口：`POST /api/topics/suggest`（`{ "industry": "...", "includeHot"?: bool, "limit"?: int, "exclude"?: string[] }`）、`POST /api/topics/plan`（`{ "topics": [...], "mode": "combine" | "series", "parts"?: int }`）、`GET/PUT /api/topics/profile`、`GET /api/topics/history-stats`，与步骤任务共用按 IP 的限流。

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

1. 资料阶段已抓取并保存的配图会先进入本节候选（正文/大纲引用的来源图片排前，其余保持资料阶段原始顺序）；没有图片或视觉审核均不合适时，再提取检索词并搜图；
2. 抓取资料页和搜索结果页里的图片 —— 优先 `og:image` 和带 `<figcaption>` 的 `<figure>`；
3. 逐张校验：能否访问、真实宽高（直接读 JPEG/PNG/GIF/WebP 文件头）、是否是图标或埋点像素；
4. 不做图片打分；候选保持原始顺序，开启视觉审核时只判断是否合适（`suitable=true/false`）并给出理由和图注，审核通过的首张图片自动选用，否则继续换词重搜或留给人工确认；
5. 没有合适原图时按本节正文生成 AI 示意图，保留原候选。关闭视觉审核后仅无图时自动生成。可在配图操作栏临时关闭自动生成，或在设置中修改默认值。锁定后重新找图会跳过该节。

抓取前做 SSRF 校验：仅允许 http(s)，DNS 解析结果必须是公网地址，重定向逐跳校验，限制响应体大小。

`config/models.json` 里的 `imagePolicy` 控制这套策略：

- `minWidth: 480` —— 低于此宽度直接淘汰（国内门户正文主图常为 550px，App 下载条和图标多在 440px 以下）
- `trustedDomainHint` —— 旧版权威域名加权清单，现已不参与配图筛选（保留字段兼容旧配置）
- `candidatesPerSection` —— 每节最多保留的候选图数量
- `candidatesPerSection` —— 每节保留几个候选供挑选
- `fallbackToGenerated` —— 置 false 则宁缺毋滥，不用 AI 补图

## 封面：按内容和素材生成

1. 文本模型**读完正文**，提炼出具体可画的画面创意（主体、构图、色调、氛围、负面约束）；
2. 把创意连同**文中选用的真实配图**一起喂给图片模型，让封面主体和配色贴合内容；
3. 一次出多张变体，界面上挑选，选定后排版预览立即带上封面。默认按公众号官方建议的 900×500（9:5）比例出图，实际生成 1800×1000 更清晰，另可选 16:9、4:3、3:4 竖版。

提示词里硬性禁止画面出现文字、水印、logo，并要求上方留出标题叠字的空间；图片下载落盘后由 `app/pipeline/cover_text.py` 用 Pillow 在左上角叠加文章标题与正文关键信息（由文本模型从正文提炼的数字/结论/核心事实，单行显示，不放摘要/副标题；顶部加半透明深色遮罩保证可读，中文逐字折行、超长自动缩字号并截断），叠加失败保留原图。标题放在上方是为了避开公众号信息流在封面底部叠加的标题，粗体无衬线、尽量大，配色控制在 3 种以内。叠加字体可在封面设置里选择（或设为自动按风格匹配），全部为可免费商用的开源字体：思源黑体（Noto Sans CJK）、思源宋体（Noto Serif CJK）、文鼎楷体（Arphic UKai）、文鼎明体（Arphic UMing），以及随仓库内置的 OFL 字体「马善政楷书」「ZCOOL 小薇」「得意黑」（位于 `backend/app/pipeline/fonts/`，附各自 OFL 许可文件）。字体文件缺失时自动回退到黑体；也可用 `COVER_FONT_PATH` 指定单个字体。Docker 镜像已装 `fonts-noto-cjk`、`fonts-arphic-ukai`、`fonts-arphic-uming`、`fonts-wqy-microhei` 与 `fonts-wqy-zenhei`。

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
    pipeline/               七步流水线 research / outline / content / illustrate / layout / cover + topics + handlers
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
docs/topic-selection-plan.md 选题系统开发方案（M1–M3 已实现，M4 部分实现：`pipeline/topics.py` / `topic_scoring.py` / `hotlists.py`、`services/topic_profile.py`、`topic_stats.py`、`config/hot_sources.json`）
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
