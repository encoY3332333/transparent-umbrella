# Changelog

本项目的所有重要变更都记录在此文件中。
格式基于 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，版本号遵循 [语义化版本](https://semver.org/lang/zh-CN/)。

## [Unreleased]

### Added

- **演示 POI 补全江西 9 个热门城市**：`seed/pois.json` 新增南昌、景德镇、九江、上饶、赣州、吉安、宜春、萍乡、鹰潭
  每城 22 条共 198 条（18 城 511 条 → 27 城 709 条），类别、门票、开放时间、容量、标签齐全，坐标取各景点真实位置；
  `app/services/condition_service.py` 的 `CITY_COORDS` 同步补 9 城中心坐标，使城市条件校验与行程生成链路可用。
  现有用例不变（417）。

- **行程地图点击景点定位并高亮橙色地标**：`itinerary/_map.html` 景点列表项带 `data-point-index`
  与键盘可达属性；`itinerary-map.js` 新增 `selectPoint`，点击列表或 marker 时把对应 Leaflet
  地标换成橙色水滴（`trip-pin-active`）并 `flyTo` 居中，同时高亮列表项，切 tab 重建地图后仍生效；
  `app.css` 补橙色水滴与选中态样式。新增 `test_map_legend_items_can_locate_and_highlight_on_map`，
  用例总数 416 → 417。

- **历史人流量演示源接入生成主链路**：`app/adapters/traffic.py` 新增与天气对称的同步
  `TrafficForecastAdapter`（真实服务优先，无 Key/失败切确定性演示人流，标
  `degraded=("traffic:demo",)`）；`PlanContext.history_volume_by_poi` 在 `_context` 填一次，
  `PlanService` 经 `engine.crowd.apply_crowd_index` 转成拥挤度贴到候选，让 BR-09 高峰错峰
  与拥挤度权重 0.23 真正生效。`ActivityOut` 增 `crowdDemo`，页面拥挤标签与抽屉标注「演示」。
  新增 `tests/test_traffic_forecast.py`，用例总数 402 → 416。

## [0.3.3] - 2026-12-31

**「每天玩多久」真正生效。** 0.3.2 加了强度档，但选「标准」生成出来每天只有 2 个点、
3 小时——检查发现是三条旧逻辑把强度压掉了，这一版把它们拆干净，并让三档在结果上真的分得开。

### Fixed

- **勾了「亲子」标签的景点不该等于亲子出行**：`explore` 页会把所选景点的标签聚合进
  `preferenceTags`，而排程用 `"亲子" in preference_tags` 判定亲子模式、每天最多 2 个活动。
  于是「故宫 + 科技馆 + 自然博物馆」这种组合被当成带娃家庭，强度档失效。
  现在亲子只看用户显式选的团型 `party_type`。
- **人数与预算不再决定排几个点**：删掉「人数 ≥ 3 或人均预算紧 → 每天 2 个点」的砍量逻辑。
  预算该管的是「选多少钱的门票」，不是「少看一个地方」。
- **夜场补位收窄 pool 后原地打转的死循环**：只在第一次收窄时重排，收窄后由正常循环继续排。

### Changed

- **三档参数重写**（`PACE_LIMIT_MINUTES` / `PACE_MAX_ACTIVITIES` / 新增 `PACE_VISIT_MINUTES`）：

  | 档位 | 单日窗口 | 活动上限 | 每个点停留 | 实测（北京 3 天、2 人 6000） |
  | --- | --- | --- | --- | --- |
  | 轻松 | 8 小时（09:00–16:40） | 3 | 90 分钟 | 每天 3 个点、景点内约 4.5 小时 |
  | 标准 | 12 小时（09:00–20:30） | 5 | 90 分钟 | 每天 4 个点、景点内约 6 小时 |
  | 密集 | 13.5 小时（09:00–22:30） | 6 | 70 分钟 | 每天 5–6 个点、景点内约 7 小时 |

- **夜场补位**：博物馆 17:00–17:30 就关门，原来 17:30 之后当天就空着。现在白天候选排完、
  窗口还够，就补 20:00 后仍营业的街区/公园/夜市（什刹海、南锣鼓巷、前门大街、朝阳公园…），
  片区放宽到 40 公里。这是「密集」档能排满、标准档能有「晚饭后一个点」的原因。
- **结果页徽标改口径**：`09:00–20:30 · 游览 6.0 小时 · 4 个点`——「在景点里多久」与
  「一天从几点到几点」分开写，不再用一个数含糊过去。
- **三档下拉文案**：改成「景点里约 4.5 / 6 / 7 小时」，与徽标同口径。

### Tests

- `tests/test_pace_repeat.py` 更新：STANDARD 按 12 小时断言，新增「三档严格递增」用例。
- 全量 **432 passed**（`-m "not perf"`，含 #93 人流演示源与 #95 点击定位的用例），`ruff check` / `ruff format` / `mypy app` 通过。

## [0.3.2] - 2026-12-30

**三个「用起来才发现」的问题：一天排太久、调整页不能加点、同一景点只能去一次。**
这一版把节奏、加点、重复都交回给用户，判据写在请求里，不再靠默认值猜。

### Added

- **每日强度 `pace`（LIGHT / STANDARD / INTENSE）**：`PACE_LIMIT_MINUTES` = 6 / 10 / 13 小时，
  `PACE_MAX_ACTIVITIES` = 2 / 5 / 6 个点。与原有「亲子/多人/预算紧 → 2 个点」取更小值，
  所以选「轻松」不会因为标签而被放大，选「密集」也不会越过硬上限。
  结果页每天多一个徽标：`游玩约 3.0 小时 · 2 个点`。
- **调整页「＋ 添加景点」**：每天底部一个按钮，打开同城候选（36 个），选中即插到当天末尾，
  也可以拖动后再保存。新增活动按 POI 坐标估算与上一点的通勤，时长取 90 分钟；
  同一天重复添加会直接拒绝并说明原因。
- **允许重复 `allowRepeat`**：默认仍是一次行程一个景点只去一次；勾上后候选池不剔除已去过的点，
  改为按 `REPEAT_DECAY=0.72` 降权（能重复，但不至于每天都排同一个）。
  真出现重复时，推荐理由第二条会写明「按你的选择允许重复：X 在行程中出现了不止一次」。

### Fixed

- **可行性校验与排程用同一条日上限**：校验器原先写死 600 分钟，引擎按 13 小时排出的方案
  会被自己判成 `PLAN_INFEASIBLE`（表现为「无法生成满足全部硬性约束的方案」）。现在
  `FeasibilityChecker.from_context` 跟着 `pace` 走。
- **「轻松」档从 5 小时调到 6 小时**：5 小时的窗口在含午餐的模型下只够 1 个点，
  与「轻松 = 少走路但仍有得看」的预期相反。
- 复选框继承 `.field input { width: 100% }` 被拉成一条长框，页面上的「景点重复」勾选框错位。

### Tests

- 新增 `tests/test_pace_repeat.py`（9 条）、`tests/test_adjust_add.py`（5 条）；
  全量 416 passed。

## [0.3.1] - 2026-12-30

**排程重写：按片区排，天气真正进约束。** 修的是两个「说明书上有、引擎里没有」的问题——
通勤矩阵缺项一律给 30 分钟，把距离这一维抹平，45 公里外的景点会和市中心挤在同一天；
`weather_by_day` 一直为空，BR-08（暴雨/大风/高温不排户外）与 0.25 的天气权重从未生效。

### Added

- **地理层 `app/engine/geo.py`**（纯函数，不碰数据库）：`haversine_km` / `pair_km` / `nearest_km` /
  `span_km`（片区直径）/ `road_minutes`（18 km/h + 5 分钟固定开销），并剔除 `(0,0)` 与越界坐标。
- **单日片区约束**（`Packer`）：`DAY_RADIUS_KM=15`、`MAX_LEG_KM=50`，单日整体跨度上限为半径 × 1.6；
  `_travel_minutes` 改为「通勤矩阵优先 → 缺项按直线距离估 → 无坐标才退回 30 分钟」；
  加入 `_geo_penalty` 让评分在同等条件下偏向离当天片区近的点。结果页理由新增
  「按片区排程：xx-xx 的活动集中在 N.N 公里内，跨区景点已拆到不同天」。
- **天气适配器 `app/adapters/weather.py`**：OpenWeatherMap `/data/2.5/forecast` 真实源
  （按天取「最差天气」、温度取当天 min/max、超 5 天用末日外推），天气码映射到项目 7 类常量
  （暴雨/雨/大风/高温/晴/多云/阴）；无 Key、请求失败或结构异常时切**确定性演示预报**
  （`sha256(city|date)` + 按月份气候权重），标 `degraded=("weather:demo",)`；
  1 小时 TTL 缓存 + 线程锁 + 进程内单例。
- **天气进生成上下文与页面**：`_context` 取预报填 `weather_by_day`（城市中心坐标可选传入），
  结果页每天 header 增天气 chip（如「暴雨 0–7℃ · 演示天气」），`OutputDay` 增
  `weather` / `weatherText`；详情页按同一 key 命中缓存，不重复请求、不落库（无新迁移）。
- **测试**：`tests/test_geo.py`（距离/估时/片区拆分 3 组）、`tests/test_weather.py`
  （演示确定性、OWM 映射、天数裁剪、缓存、降级标记），用例总数 383 → 402。

### Changed

- **放宽策略收紧**：只有**最后一天**不足 2 个活动时才把半径放宽到 40 公里；前面几天一律严格，
  否则远点会被硬塞进当天，而它本可以留给后面的天。

### Docs

- README 新增「排程的两条硬约束」；测试口径 402。

## [0.3.0] - 2026-12-30

**第三阶段交付版：从「能生成行程」到「能当场演示」。** 这一版补齐了现场演示会暴露的
全部断点（必去被忽略、返回卡死、地图空白、景点太少），并把质量门禁从「本地 pytest 绿」
推到「lint / format / 类型 / 覆盖率四项都硬性通过」。演示形态为 Windows 免安装包。

### Added

- **地图选点页 `/explore`**：Leaflet + 本地资源，底图按「高德 → OpenStreetMap → 无底图」降级；
  整座城景点以 JSON 内嵌，断网也能浏览与生成；勾选写 `sessionStorage`，刷新/返回不丢。
- **用户自建景点**：新表 `custom_pois` 与 `POST /api/pois/custom`、`DELETE /api/pois/custom/{poiId}`。
  在选点页「＋ 添加景点」→ 点地图定位 → 填名称/类别/门票/时长/营业时间/标签即可入清单，
  id 从 900001 起与种子数据隔开，同城同名去重、每城上限 60 条。
- **景点数据 360 → 511 条**：18 城每城 24–40 条，类别、门票、开放时间、标签齐全。
- **结果页「按你选的景点排的」**：`Itinerary.must_visit_json` 落库必去名单，标题加
  「按你选的 N 个景点 ·」，说明条列出每个必去项落在 Day 几几点，排不进去的写明原因，
  时间轴对应项带「必去」徽标。
- **详情页/分享页地图底图**：抽出 `static/js/base-map.js` 与选点页共用，两处地图底图一致。
- **接口文档补 9.5–9.7**：按城市取景点（含 `custom` 标记）、自建/删除景点（完整校验表）、
  地图选点页参数与降级说明。
- **F8 POI 维护后台 `/admin/poi`（#83）**：列表筛选（城市/状态/类别/关键字）、新增与编辑、
  发布/下架、CSV 批量导入（逐行校验、失败带行号）、变更日志（CREATE / UPDATE / STATUS_*，
  含前后快照）。写操作只落「覆盖层」，不改仓库种子文件；只有 `PUBLISHED` 进前台候选池。
  迁移 `0005_poi_admin`；接口文档补 9.8 / 9.9 并把第 9 章权限口径改为演示版。
- `docs/release-notes/v0.3.0.md`：本版发布说明；版本号统一为 `0.3.0`（`/api/health` 与页脚同源）。
- `docs/reports/第3次项目进展报告-第六组-20261224.docx` 入库，报告索引与提交节奏表同步。

### Changed

- **稳定性（演示主链路）**：必去项在装箱阶段加权必落位（`MUST_VISIT_BONUS`），排不进去时
  由可行性校验显式报 `MUST_VISIT_MISSED`；必去/必避支持景点名称（id → 精确名 → 唯一包含 →
  最长公共子串兜底）；未知城市回可用城市清单而不是「景点不足」；启动 `ensure_schema()`
  自动补表（`APP_ENV=prod` 跳过）。
- **行程调整页接真实数据**：按 `itinerary_id` 读数据库行程，`POST /api/itineraries/{id}/adjust`
  真正落库并生成新版本；不存在的编号返回 404 友好页；预计花费与结果页同源。
- **Windows 兼容**：内置 `tzdata`，并在缺 IANA 时区库时回退固定 UTC+8，修复免安装包
  启动即 `ZoneInfoNotFoundError` 的问题。
- **质量门禁收紧**：mypy 从 `continue-on-error` 改为硬门禁（#82），68 个源文件零类型报错；
  全仓 `ruff check` / `ruff format` 清零；测试 210 → **383**，覆盖率 92.7%，
  `engine/` ≥ 73%、`services/` ≥ 82%（门槛 60%）。
- 产品导航移除「接口文档」入口（`/docs` 路由保留，仅开发用）。
- README / 考核自查表口径与实测对齐（功能状态、用例数、PR 计数、会议纪要）。

### Fixed

- 从结果页退回选点页后按钮卡死：`pageshow(bfcache)` 复位状态、生成后 4 秒兜底重启用、
  所有请求带 `AbortController` 超时（生成 90 秒）并给中文提示。
- 地图缩放动画在容器 resize 后报 `Cannot read properties of undefined (reading '_leaflet_pos')`：
  `fitBounds` 改 `animate: false`。
- 自建景点的营业时间被存成默认值：`CustomPoiIn` 同时接受 camelCase（页面传 `openTime`）与
  snake_case。
- 调整页/详情页预算口径不一致（详情页 ¥3255、调整页 ¥375）：统一走 `_to_out` 四类合计。

## [0.2.0] - 2026-12-17

**第二阶段交付版：核心功能闭环 + SDD 八章。** F1–F7、F9 全部可用，行程从「生成」到
「调整 → 保存 → 分享 → 反馈」形成闭环。

### Added

- UC-01 游客登录与偏好建档：手机号验证码登录（演示档回 `debugCode`）、JWT、偏好保存。
- UC-02 出行条件校验接口（日期、预算、人数、偏好组合的字段级错误）。
- UC-03 行程生成：确定性排程引擎（无副作用纯函数）+ 可行性校验 + 预算降本迭代，
  一次生成 1–3 套方案，含推荐理由、拥挤度提示、四类费用与降本步骤。
- UC-04 行程查看：时间轴、地图点位与通勤、预算明细、导出 `.ics`。
- UC-05 行程调整页（本版为本地交互，落库在 0.3.0 完成）。
- UC-06 收藏与分享：保存到我的行程、7 天有效的只读分享链接。
- UC-07 规划反馈：标签 + 备注落库，可按行程查询。
- UC-09 推荐策略参数：管理员页调五项权重、发布版本与回滚、一键归一化。
- 演示登录页与导航入口、18 城 POI 演示数据（每城 20 条）。
- `docs/sdd/`：软件设计规格说明书八章 + 追踪矩阵。
- `docs/guides/评审与互评操作指南.md`：交叉评审安排、评审 6 维度与下限、组内互评 5 项硬指标。
- `docs/contributions/`：A / B / C 三份个人工程贡献说明书。

### Changed

- CI 增加 Templates（Jinja2 编译）与 Repo Conventions（分支名/提交信息/密钥扫描/文档链接）两个 job。
- 覆盖率门禁 `--cov-fail-under=40` 进 CI，`engine/` 与 `services/` 另有 ≥60% 目录门禁。

## [0.1.0] - 2026-11-11
## [0.1.0] - 2026-11-11

**需求基线 + 工程规范正式发布**。这一版交付第一阶段的过程材料与后端工程底座，仍无可交付的业务功能。
详细说明见 [`docs/release-notes/v0.1.0.md`](./docs/release-notes/v0.1.0.md)。


### Added

- **工程脚手架落地（Issue #1）：`backend/` 从空目录变为可运行的 FastAPI 单体应用**
  - `pyproject.toml`：依赖 + Ruff / Mypy / Pytest / Coverage 五套工具配置集中一处
  - `app/main.py`：应用工厂 `create_app()`、静态资源挂载、traceId 中间件、统一异常处理
  - `app/core/`：`config.py`（pydantic-settings，字段与 `.env.example` 一一对应）、`errors.py`（30 个错误码 + `BusinessError`）、`handlers.py`、`security.py`（JWT + HMAC 分享令牌）、`db.py`、`deps.py`、`logging.py`
  - `app/api/`：`health.py`（`GET /api/health`）、`pages.py`（`GET /` 服务端渲染）、`router.py`
  - `app/adapters/base.py`：外部调用统一封装——超时 / 重试 / TTL 缓存 / 降级标记 / BR-10 调用计数
  - `app/templates/`：`base.html` + `index.html`；`app/static/`：本地化 HTMX 2.0.4 与 Alpine.js 3.14.5（不引 CDN）
  - `alembic.ini` + `migrations/`：迁移链路可用，连接串从 `Settings` 读取；基线版本 `0001`
  - `tests/`：7 个测试文件，覆盖配置、错误码、令牌、适配器、数据库与页面
  - `docker-compose.yml` + `backend/Dockerfile` + `docs/docker/mysql-init.sql`：演示环境一条命令起 MySQL 8 + web
- `docs/adr/ADR-007-switch-to-python-stack.md`：技术栈切换的决策记录，含被否决的三个方案与切换代价
- `scripts/check-templates.py`：Jinja2 模板编译与静态资源引用检查，接入 CI（默认路径改为按仓库根解析，任意目录执行都可用）
- `scripts/render-diagrams.py`：PlantUML 批量渲染脚本（此前为手动命令）
- `docs/reports/`：项目进展报告入库
- `docs/assessment-checklist.md`：A1–A8 / B1–B7 逐项自查表

### Changed

- **技术栈整体切换为 Python**（ADR-007）
  - 后端：Spring Boot 3.2 + Java 17 → **Python 3.11 + FastAPI + Pydantic v2 + SQLAlchemy 2.0**
  - 前端：Vue 3 + Vite + TypeScript → **Jinja2 模板 + HTMX + Alpine.js**（服务端渲染，取消前后端分离）
  - 数据库：MySQL 8（唯一） → **SQLite 开发 / MySQL 生产**，切换只改 `DATABASE_URL`
  - 测试：JUnit 5 + Mockito + JaCoCo → **Pytest + pytest-cov**
  - Lint：Checkstyle + Spotless → **Ruff**（lint 与格式化二合一）
- CI 的 `Frontend (Node 22)` job 改为 `Templates (Jinja2)`，新增 `scripts/check-templates.py` 检查模板语法与静态资源引用
- `.github/BRANCH_PROTECTION.md` 中必需状态检查的名称同步更新（**改名不会自动迁移旧规则**，须重新勾选）
- ADR-001 补充复核节：JWT 载体由 `Authorization` 头改为 HttpOnly Cookie（跨域约束消失后，顺带消除 localStorage 的 XSS 风险）
- 14 个 Issue 的技术备注、`docs/architecture.md` 的分层与包结构、`.env.example`、README 快速开始同步改写
- `.gitignore` 移除 Java/Maven/Node 规则，新增 Python 规则（`__pycache__`、`.venv`、`.pytest_cache`、`*.db` 等）
- `docs/api.md` 与脚手架对齐：健康检查由 `/actuator/health` 改为 `/api/health`、分页示例统一从 `page=1` 起、错误码数量校正为 30

### 计划中

- 分支保护必需检查重新勾选、组员 2 邀请、Issue 指派（#14）
- UC-01 游客登录与偏好建档（#2）
- UC-02 出行条件录入与校验（#3）
- UC-04 行程结果页（#8）

---

## [0.0.1] - 2026-11-09

### Added

- 仓库初始化：README、LICENSE、CONTRIBUTING、CHANGELOG、.gitignore、.env.example
- `.github/` 协作配置：CI 工作流（backend / frontend / lint-repo / ci-summary）、Issue 模板（feature / bug）、PR 模板、CODEOWNERS、分支保护操作手册
- `docs/` 文档体系
  - `srs/` 需求规格说明书（基线 V1.0）+ 基线管理与变更流程说明
  - `architecture.md` 三层架构、模块划分、两条主链路数据流、数据模型、降级策略
  - `api.md` 9 个用例的完整接口契约、统一响应体、39 个错误码
  - `adr/` 6 份架构决策记录（JWT / 排程拆分 / 贪心算法 / 服务端代理 / 副本调整 / 统计拥挤度）
  - `diagrams/` 15 张 PlantUML 源文件：用例图 1、顺序图 9、分析类图 1、状态图 3
  - `issues/` 14 个 Issue 完整正文（含任务清单、验收标准、依赖关系）
  - `meetings/` 前两次会议纪要（md + docx 双份）
  - `contributions/` 个人工程贡献说明书模板与硬性数据自查表
  - `guides/` 协作规范、需求获取问卷与访谈提纲
  - `release-notes/v0.0.1.md`
- 需求基线 V1.0：9 个功能（F1–F9）、9 个用例（UC-01–UC-09）、24 条业务规则（BR-01–BR-24）

### Notes

- 本版本仅包含文档与工程配置，**不含可运行代码**；代码将从 v0.1.0 Alpha 开始交付。
- CI 的 `backend` / `frontend` job 通过 `guard` 步骤探测目录是否存在，当前会被主动跳过，`#1` 合入后自动生效。
- `docs/` 中的 `【组长】【组员1】【组员2】【GitHub用户名】` 为占位符，由组长统一替换。

---

<!-- 版本链接占位，仓库地址确定后由组长补充 -->
[Unreleased]: https://github.com/encoY3332333/transparent-umbrella/compare/v0.0.1...HEAD
[0.0.1]: https://github.com/encoY3332333/transparent-umbrella/releases/tag/v0.0.1
