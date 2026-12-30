# transparent-umbrella

[![CI](https://github.com/encoY3332333/transparent-umbrella/actions/workflows/ci.yml/badge.svg)](https://github.com/encoY3332333/transparent-umbrella/actions/workflows/ci.yml)

> 智能旅游规划系统（SmartTrip）——输入出发地、目的地、时间与预算，结合天气、历史游览人数与当地活动，自动编排一份可执行、可调整的旅行行程。

![status](https://img.shields.io/badge/status-v0.3.0--delivered-brightgreen)
![course](https://img.shields.io/badge/course-软件工程与项目管理-green)
![license](https://img.shields.io/badge/license-MIT-yellow)

---

## 这是什么

自由行游客规划一次 2–5 天的中短途旅行，通常要在多个 App 之间反复切换、手工拼行程，耗时 2 小时以上，而且容易踩坑：把户外景点排在暴雨天、把两个通勤 90 分钟的景点塞进同一个上午、玩到一半发现超预算。

SmartTrip 把这些重复劳动自动化。用户只需输入少量条件，系统即综合**天气、历史人流量、当地活动、通勤距离、预算**五类约束，生成 1–3 套可行行程，并给出推荐理由、拥挤度提示与预算明细；行程支持拖拽调整、锁定必去项后重排、只读分享与日历导出。

**差异化定位**：现有产品各有一项能力，但没有一个把「天气 + 人流量 + 预算」同时纳入自动排程的约束体系。本项目就做这一件事。

## 功能特性

| 编号 | 功能 | 优先级 | 状态 |
|---|---|---|---|
| F1 | 游客登录与偏好建档 | P0 | ✅ 已上线（演示档免短信） |
| F2 | 出行条件录入与校验 | P0 | ✅ 已上线（未知城市回可用清单） |
| F3 | 智能行程生成（核心） | P0 | ✅ 已上线（必去必落位、排不进显式告警） |
| F4 | 行程可视化与预算明细 | P0 | ✅ 已上线（时间轴 / 地图 / 四类费用 / 降本建议） |
| F5 | 行程局部调整 | P1 | ✅ 已上线（上移下移、换、删、锁定后落库） |
| F6 | 行程收藏与分享 | P1 | ✅ 已上线（保存到我的行程、7 天只读链接、导出 .ics） |
| F7 | 规划反馈 | P1 | ✅ 已上线（标签 + 备注，落库可按行程查） |
| F8 | POI 与活动数据维护 | P2 | ✅ 18 城 511 条种子 + 地图自建景点（`custom_pois`）+ `/admin/poi` 维护后台（覆盖层/CSV 导入/变更日志，#83） |
| F9 | 推荐策略参数配置 | P2 | ✅ 已上线（`/admin/strategy` 调权重并发布版本） |

详细需求见 [`docs/srs/`](./docs/srs/)。

### 两条主入口

- **地图选点**（`/explore`）：在地图上看整座城的景点（18 城 511 条，含门票、开放时间、建议游览时长与介绍），勾选想去的几个即可生成行程。地图上没有的地方点「＋ 添加景点」→ 点地图定位 → 填名称/类别/门票/时长/营业时间，保存后进入列表并自动勾选（存 `custom_pois`，不动种子数据，可删）。
- **表单生成**（`/conditions/new`）：直接填目的地、日期、预算、人数与偏好，必去/必避可写景点名称。

按地图勾选生成时，结果页会明说「这套行程是按你在地图上勾的景点排的」，列出每个必去项落在第几天几点；排不进去的会写明是哪几个、为什么，时间轴对应项带「必去」标记。

### 排程的两条硬约束

- **按片区排、不按评分硬塞**：同一天的活动必须落在同一个地理片区里——单日片区半径 15 公里，单段直线跨距上限 50 公里。超出的景点不会被"凑"进当天，而是改排到另一天；只有最后一天一只排得出 0–1 个点时，才把半径放宽到 40 公里，避免整趟行程少一天。距离也不是查表缺失就给个固定值：通勤时间按 18 km/h + 5 分钟固定开销从直线距离估算，45 公里的两个点在旧实现里和 5 公里一样算 30 分钟，现在算 130 分钟，自然排不进同一个半天。结果页的理由里会写「按片区排程：08-01 的活动集中在 6.4 公里内，跨区景点已拆到不同天」。
- **天气进排程，不是装饰**：生成时按 城市 + 日期 取天气预报，填进引擎的 `weather_by_day`——暴雨 / 大风 / 高温天（BR-08）不排户外景点，天气在评分里占 0.25 权重。数据源是 OpenWeatherMap（`WEATHER_API_KEY`）；没配 Key 或请求失败时自动切到**确定性演示预报**（同一城市同一天永远同一个结果，方便复现），并在接口 `degraded` 里标 `weather:demo`、页面天气标签后面写「演示天气」，不会把模拟数据冒充真实预报。想接真实源：在 `.env` 填 `WEATHER_API_KEY=<你的 key>` 即可，无需改代码。
- **历史人流量进排程，不是空转**：按 POI 承载量取历史客流，经 `engine.crowd` 公式转成拥挤度（`CrowdIndex = 100 × 历史人流量 / 承载量`），拥挤度 ≥ 80 的景点在 10:00–15:00 高峰错峰（BR-09），在评分里占 0.23 权重。真实服务优先（`TRAFFIC_API_KEY` + 非占位 `TRAFFIC_BASE_URL`）；没配或请求失败时切**确定性演示人流**（按景点与出发日哈希，同一组合永远同一个结果），并在接口 `degraded` 里标 `traffic:demo`、页面拥挤标签与抽屉写「演示」，不把模拟数据冒充真实客流。

## 当前进度

| 里程碑 | 内容 | 状态 |
|---|---|---|
| 文档基线 | SRS v1.0（14 张 UML 图已嵌入）、架构说明、接口清单、7 份 ADR | ✅ 已冻结 |
| 协作规范 | 附件 3 协作规范、Issue/PR 模板、CODEOWNERS、Commit 信息校验、交叉评审指南 | ✅ 已生效 |
| 任务拆分 | 21 个 Issue 全部关闭，分入 5 个 Milestone，已指派到 3 人 | ✅ 已创建并全部关闭 |
| 工程基线 | `backend/` FastAPI + Jinja2 单体、**417 个测试用例**（覆盖率 92.7%，engine ≥ 73% / services ≥ 82%）、5 个 CI job（含 mypy 硬门禁） | ✅ 已跑通 |
| 协作实跑 | 截至 2026-12-30：**49 个已合并 PR** / 13 个关闭未合并 / 0 个开放、行内评审 77 条 | ✅ 达标 |

- 版本发布：[`v0.3.0`](https://github.com/encoY3332333/transparent-umbrella/releases/tag/v0.3.0)（2026-12-30，第三阶段交付，附 Windows 免安装包与源码包） · 早期 [`v0.1.0`](https://github.com/encoY3332333/transparent-umbrella/releases/tag/v0.1.0)（需求基线 + 工程规范）
- 任务看板：[Issues](https://github.com/encoY3332333/transparent-umbrella/issues) · [Milestones](https://github.com/encoY3332333/transparent-umbrella/milestones)
- 考核项对照：[`docs/assessment-checklist.md`](./docs/assessment-checklist.md)（A1–A8 / B1–B7 逐项自查）
- 评审与互评：[`docs/guides/评审与互评操作指南.md`](./docs/guides/评审与互评操作指南.md)（交叉评审安排、6 条下限、互评表）
- 会议记录：[`docs/meetings/`](./docs/meetings/) · 进展报告：[`docs/reports/`](./docs/reports/) · 架构决策：[`docs/adr/`](./docs/adr/)
- 软件设计规格说明书：[`docs/sdd/`](./docs/sdd/)（第 2 阶段交付物，8 章 + 追踪矩阵）

## 技术栈

**纯 Python 技术栈**，前后端同仓同语言，一条 `pip install` 即可跑起来，不需要 Node、JDK 或数据库服务。

| 层 | 技术选型 | 选型理由 |
|---|---|---|
| 表现层 | Jinja2 模板 + HTMX + Alpine.js | 服务端渲染，改完刷新即见效果；HTMX 用 HTML 属性做局部刷新，省掉一套前端状态同步 |
| 业务层 | Python 3.11 + FastAPI | 类型注解即校验：Pydantic v2 直接承载 SRS 的 24 条业务规则；自动生成 OpenAPI 文档 |
| 排程引擎 | 纯 Python（标准库） | 算法写成无副作用的纯函数，不碰数据库，单测不需要 mock，覆盖率好拉 |
| 数据层 | SQLAlchemy 2.0 + Alembic | 声明式模型 + 版本化迁移；开发用 SQLite 零配置，生产切 MySQL 只改一行 `DATABASE_URL` |
| 质量工具 | Ruff + Mypy + Pytest | Ruff 一个工具承担 lint 与格式化；Mypy 卡住类型漂移；Pytest 的 fixture 便于构造行程测试数据 |
| CI/CD | GitHub Actions | 与课程要求的 PR 门禁、状态检查天然集成 |

> **为什么不用 Java / Vue**：初版设计是 Spring Boot + Vue 3，后来全组评估后改成纯 Python。决策记录见 [ADR-007](./docs/adr/ADR-007-switch-to-python-stack.md)——里面写了切换的代价（重写架构文档与 14 个 Issue 的技术备注）和收益（三人无需切换语言、CI 从 2 套运行时降到 1 套、本地环境从「JDK + Maven + Node + MySQL」降到「Python + SQLite」）。

架构说明与 ADR 见 [`docs/architecture.md`](./docs/architecture.md)、[`docs/adr/`](./docs/adr/)。

## 快速开始

> ✅ **当前已具备完整主链路**：登录与偏好、条件录入与校验、行程生成、结果页（时间轴 + 地图 + 预算）、
> 行程调整、保存/分享/ICS、规划反馈、管理员策略。演示登录页与产品首页已随 #74 合并；
> 行程调整真实化、必去项必落位、中文景点名等演示修复见 PR #81。

### 环境要求

- **Python >= 3.11**（唯一必需项）
- 可选：MySQL >= 8.0（不装则用 SQLite，零配置）
- 可选：Docker Desktop（用于演示环境 `docker compose up`）

### 启动步骤

```bash
git clone https://github.com/encoY3332333/transparent-umbrella.git
cd transparent-umbrella/backend

# 1. 虚拟环境与依赖
python -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

# 2. 配置环境变量
cp ../.env.example .env            # 默认 SQLite，无需改任何值即可启动

# 3. 建表（Alembic 迁移）
alembic upgrade head

# 4. 启动
uvicorn app.main:app --reload --port 8000
```

打开 http://localhost:8000 即可访问。接口文档在 http://localhost:8000/docs（FastAPI 自动生成，与 `docs/api.md` 同源）。

> 首次启动会自动创建 SQLite 文件；切换到 MySQL 只需把 `.env` 里的 `DATABASE_URL` 改成 `mysql+pymysql://...` 并 `pip install -e ".[mysql]"`，再执行一次 `alembic upgrade head`。
> 演示 POI 数据在 `backend/app/seed/pois.json`；POI 表不可用时后端会直接读该文件兜底，UC-08 的正式导入/维护仍待做。

### 常用命令

```bash
pytest -q --cov=app            # 跑测试并输出覆盖率
ruff check app tests --fix     # 静态检查并自动修复
ruff format app tests          # 格式化
mypy app                       # 类型检查
python ../scripts/check-templates.py   # 检查 Jinja2 模板语法与静态资源引用
```


### 演示账号

| 角色 | 账号 | 密码 |
|---|---|---|
| 游客 | 任意 11 位手机号 + 验证码；验证码见 `POST /api/auth/sms-code` 响应里的 `debugCode`（仅 dev/test/demo 档位返回，生产为 null） | — |
| 运营管理员 | `admin` | 见 `.env` 中的 `ADMIN_INIT_PASSWORD` |

> **演示（`docker compose up`）的两条硬约束**
> 1. 必须单 worker：验证码与登录失败计数存在进程内，多 worker 会「A 发码、B 校验」→ 登录随机失败。`backend/Dockerfile` 已固定 `--workers 1`。
> 2. 必须用 `APP_ENV=demo`：`prod` 会启用 Secure Cookie（明文 HTTP 不落地，局域网 IP 访问时登录态丢失）且隐藏 `debugCode`（现场拿不到验证码）。`docker-compose.yml` 已设为 `demo`，仅限受控网络访问。

## 项目结构

```
transparent-umbrella/
├── README.md                    项目说明（本文件）
├── LICENSE                      MIT
├── CONTRIBUTING.md              分支 / Commit / PR / 评审规范
├── CHANGELOG.md                 按版本记录变更
├── .gitignore
├── .env.example                 环境变量样例（不含真实密钥）
├── .github/
│   ├── workflows/ci.yml         CI：backend / templates / lint-repo / ci-summary 四段
│   ├── ISSUE_TEMPLATE/          feature.md / bug.md
│   ├── pull_request_template.md
│   ├── CODEOWNERS               路径 → 负责人映射
│   └── BRANCH_PROTECTION.md     组长手动配置清单（分支保护 / Labels / Milestones）
├── docker-compose.yml           演示环境：MySQL 8 + web（开发不用它）
├── backend/                     Python 应用（Issue #1 已落地）
│   ├── pyproject.toml           依赖与工具配置（Ruff / Mypy / Pytest 均在此）
│   ├── Dockerfile               演示镜像：python:3.11-slim + uvicorn
│   ├── alembic.ini              数据库迁移配置
│   ├── app/
│   │   ├── main.py              应用入口，挂载路由与中间件
│   │   ├── core/                配置、异常、安全、日志、依赖注入
│   │   ├── api/                 路由层，一个用例一个模块
│   │   ├── services/            业务编排，唯一的事务边界
│   │   ├── engine/              排程算法（纯函数，不依赖数据库）
│   │   ├── adapters/            7 个外部系统代理（超时 / 缓存 / 降级）
│   │   ├── models/              SQLAlchemy 模型
│   │   ├── schemas/             Pydantic 模型（请求 / 响应 / 校验）
│   │   ├── templates/           Jinja2 模板
│   │   ├── static/              CSS、HTMX、Alpine.js
│   │   └── seed/                演示数据
│   ├── migrations/              Alembic 版本文件
│   └── tests/                   单元测试 + 接口测试
├── docs/
│   ├── srs/                     软件需求规格说明书（基线 V1.0）+ 基线管理说明
│   ├── architecture.md          架构说明（分层、数据流、ADR 索引）
│   ├── api.md                   接口清单（9 个用例、30 个错误码）
│   ├── diagrams/                UML 图源文件（PlantUML）：用例图 / 9 张顺序图 / 类图 / 3 张状态图
│   ├── adr/                     架构决策记录（ADR-001 ~ 007）
│   ├── issues/                  14 个 Issue 的完整正文
│   ├── meetings/                会议纪要（md + docx 双份）
│   ├── contributions/           个人工程贡献说明书模板
│   ├── guides/                  协作规范、需求获取问卷与访谈提纲
│   ├── reports/                 项目进展报告存档
│   ├── release-notes/           版本发布说明
│   ├── PUSH_GUIDE.md            首次推送与仓库配置的操作指引
│   └── 附件5_需求清单与Issue拆分表.xlsx
└── scripts/
    ├── check-templates.py       CI 调用：模板语法与静态资源引用检查
    └── render-diagrams.py       PlantUML 渲染（生成 SRS 插图）
```


## 团队与分工

| 成员 | 角色 | 主要职责 | GitHub |
|---|---|---|---|
| A（组长） | Maintainer / Tech Lead | 架构、排程引擎、仓库治理、CI、评审、发布 | @encoY3332333 |
| C（组员1） | Requirements / 页面与交互 | 需求获取与用例建模、Jinja2 模板与 HTMX 交互、评审 | @star-X09 |
| B（组员2） | QA & Data / 接口与数据 | 外部数据源适配、SQLAlchemy 模型、路由与 Schemas、测试与覆盖率 | @richkoijx |

评审交叉安排：A 的 PR 由 C 评审，C 的 PR 由 B 评审，B 的 PR 由 A 评审——**任何 PR 都不允许自评自合**。

## 贡献流程

所有改动都必须走：`Issue → Branch → Commit → Push → PR → Review → CI → Merge → 删除分支`。

```bash
git switch main && git pull origin main
git switch -c feature/12-itinerary-schedule
# ... 开发 ...
git commit -m "feat(schedule): add greedy packing for daily activities"
git push -u origin feature/12-itinerary-schedule
```

详细规范（分支命名、Commit 类型、PR 模板、评审 6 维度清单、6 条硬性约束）见 [`CONTRIBUTING.md`](./CONTRIBUTING.md)。

**main 分支受保护**（ruleset `protect-main`，2026-11-12 开启）：禁止直推，至少 1 名他人 Approve、CI 必须通过、评审线程全部解决；配置见 `docs/evidence/protect-main-ruleset.json`，截图见 `docs/evidence/branch-protection-20261112.png`。

## 版本规划

| 版本 | 时间 | 内容 |
|---|---|---|
| v0.1.0 Alpha | 第 8 周 | 工程基建 + F1/F2/F3/F4 可用 |
| v0.2.0 Beta | 第 12 周 | F5/F6/F7 完成，覆盖率 ≥ 40% |
| v0.3.0 | 第 13 周 | F8 POI 维护后台（#83）/ F9 策略参数 |
| v1.0.0 | 第 16 周 | P0 全完成、P1 ≥ 70%，文档齐全 |

**第三阶段（2026-12-30）实际状态**：F1–F9 全部上线并现场演示——F8 的 POI 维护后台随 #83 合入（`/admin/poi`：列表筛选、新增/编辑、发布下架、CSV 导入、变更日志，写操作落覆盖层）。演示形态为 Windows 免安装包（内置 runtime，双击 `START.bat` 即用），源码形态见「快速开始」。

## 许可证

[MIT](./LICENSE)
