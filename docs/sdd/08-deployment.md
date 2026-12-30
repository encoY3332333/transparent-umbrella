# 第 8 章 部署与运维

> 负责人：B（刘婕）｜骨架由 A 搭建，正文由 B 按 `docker-compose.yml`、`backend/Dockerfile`、`.github/workflows/ci.yml`、`scripts/`、`docs/docker/` 真实内容逐项核对补齐。

## 8.1 环境矩阵

| 环境 | 组成 | 数据库 | 启动 | 用途 |
|---|---|---|---|---|
| 开发 | 本地 uvicorn `--reload` | SQLite 文件（`./smarttrip.db`，不入库） | `uvicorn app.main:app --reload` | 日常开发 |
| CI | GitHub Actions `ubuntu-latest` + Python 3.11 | SQLite `:memory:` | `pytest` | 每次 push / PR |
| 演示 | `docker compose up --build`（db + web） | MySQL 8（`character-set-server=utf8mb4`） | compose 一条命令 | 答辩现场 |

**环境差异只有 `DATABASE_URL` 一个变量**（详见 `docs/architecture.md` 第 7 节）：开发 `sqlite:///./smarttrip.db`，CI `sqlite+pysqlite:///:memory:`，演示 `mysql+pymysql://smarttrip:smarttrip@db:3306/smarttrip?charset=utf8mb4`。

## 8.2 容器化

| 服务 | 镜像 | 关键配置 |
|---|---|---|
| `db` | `mysql:8.0` | `utf8mb4` / `utf8mb4_unicode_ci`；初始化脚本 `docs/docker/mysql-init.sql`；数据卷 `db-data`；端口映射 `3307:3306`（避开本地已占用的 3306）；`healthcheck` 用 `mysqladmin ping`（5s 间隔、20 次重试） |
| `web` | `python:3.11-slim` | `depends_on: db`（`condition: service_healthy`）；生产不用 `--reload`；启动前跑 `alembic upgrade head`；`healthcheck` 打 `/api/health` |

**`web` 服务实际启动命令**（`backend/Dockerfile` 的 `CMD`，逐字）：

```dockerfile
CMD ["sh", "-c", "alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1"]
```

- **迁移先行**：`alembic upgrade head && uvicorn ...`——`&&` 保证迁移失败就直接退出，不带半套 schema 起服务（否则错误会以 500 散落在业务里，难排查）。
- **`--workers 1` 是硬约束，不是性能取舍**：验证码与登录失败计数存在 `services/auth_service.py` 的模块级字典里（进程内状态）。多 worker 时「worker A 发码、worker B 校验」会读到空表导致登录随机失败，失败计数也会被分流绕过锁定。这与第 2 章「FastAPI 单进程（`uvicorn --workers 1`）」一致。业务接口本身无状态，但要横向扩展必须先把这份状态挪到共享存储（Redis / `sms_code` 表），那是独立 Issue。
- **依赖层缓存**：Dockerfile 先 `COPY pyproject.toml` 再 `pip install -e ".[mysql]"`，改业务代码时依赖层命中缓存。演示环境连 MySQL 所以要带 `pymysql` 驱动（`[mysql]` extra）。

**首次启动顺序**：

1. **建库 + 建账号**（自动）：容器首次启动时 `docker-entrypoint-initdb.d/init.sql` 执行 `docs/docker/mysql-init.sql`，建 `smarttrip` 库（`utf8mb4`）并创建应用账号 `smarttrip`（只授予本库权限，不给 root）。⚠️ 仅首次、且 `db-data` 卷为空时执行——已有卷不会重跑。
2. **迁移**（自动）：`web` 启动命令里的 `alembic upgrade head`，按 `0001→0002→0003→0004` 建 5 张表（见第 5 章）。
3. **种子数据**：POI 来自 `backend/app/seed/pois.json`（**360 条演示 POI，覆盖 `CITY_COORDS` 全部 18 个城市、每城 20 条**，满足 selector 的 `min_candidates=20`），由 `poi_repository` 读取，**不走数据库迁移**。`read_pois()` 先查 `poi` 表，表不存在或无数据时回退直读种子 JSON（当前演示阶段 `poi` 表尚未建，见 5.4，实际都走 JSON）。因此"迁移完成"不等于"有 POI 可查"，也无独立 `seed` 命令——演示靠种子 JSON 提供候选。城市坐标与种子 POI 保持一致：新增城市用城市中心 + 确定性偏移生成近似坐标（演示口径，坐标是近似值，景点名称为真实知名景点）。

> 一句话：`docker compose up --build` → MySQL 建库建账号 → web 跑迁移 → uvicorn 起 2 worker → 种子 POI 由 JSON 直读。打开 `http://localhost:8000`。

**演示环境密码清单（⚠️ 仅演示用，不可用于生产）**：

| 变量 | 演示值 | 说明 |
|---|---|---|
| `MYSQL_ROOT_PASSWORD` | `root_in_demo_only` | MySQL root 口令，名字已自证"仅演示" |
| 应用账号 | `smarttrip` / `smarttrip` | 只授予 `smarttrip.*` 权限 |
| `SECRET_KEY` | `demo-secret-change-me` | 占位，必须替换 |
| `JWT_SECRET` | `demo-jwt-secret-change-me` | 占位，泄露即可伪造登录态 |
| `SHARE_SIGN_SALT` | `demo-share-salt-change-me` | 占位，泄露即可伪造分享链接 |
| `ADMIN_INIT_PASSWORD` | `demo-admin-pass-change-me` | 占位，且管理接口当前无鉴权（见 7.6），双重风险 |

> 这些值均写在 `docker-compose.yml`（`*.yml` 被 CI 密钥扫描排除），是**故意的演示占位**。**生产环境必须通过 `.env` / 密钥管理替换全部占位值**，并给 admin 接口补鉴权。CI 的硬编码扫描会放过 `*.yml`、`.env.example`、`docs/`、`backend/tests/`，其余路径出现 16 位以上疑似密钥即失败。

## 8.3 CI 流水线

`ci.yml` 共 5 个 job（名称逐字）：

| Job（name） | 内容 | 失败意味着 |
|---|---|---|
| `backend` → **Backend (Python 3.11)** | Ruff check → Ruff format --check → Mypy（**#82 起硬门禁**）→ pytest（`--cov`，`--cov-fail-under=40`）→ engine/services 覆盖率门禁 → 上传 coverage artifact | 代码规范、类型或测试/覆盖率不过，不能合 |
| `templates` → **Templates (Jinja2)** | `python scripts/check-templates.py` 编译全部模板 + 静态资源引用检查 | 页面渲染会报错 |
| `lint-repo` → **Repo Conventions** | 分支名 regex / Conventional Commits / 硬编码密钥扫描 / `check-doc-links.py` | 命名、提交信息、密钥或文档链接不合规范（仅 PR 触发） |
| `perf` → **Perf Baseline** | `pytest -m perf -s`，仅 main push / workflow_dispatch 运行 | 性能退化，但不阻塞合并 |
| `ci-summary` → **CI Summary** | `needs: [backend, templates]`，任一 failure 即整体红 | 汇总门禁 |

**必需检查**：`Backend (Python 3.11)` + `CI Summary` 为 `protect-main` 规则集的必需状态检查，未通过不能合并到 `main`。`mypy app` 的 `continue-on-error: true` 已随 #82 删除，类型检查现在是硬门禁（生效后暴露的 1 处冗余 cast 已修），72 个源文件零报错。

**覆盖率门禁的真实口径**（从 `ci.yml` + `scripts/check-coverage-floor.py` 抄出）：

- 全局：`pytest --cov=app --cov-fail-under=40`（40%）。
- 核心模块：engine + services ≥ 60%，由 `Coverage floor (engine/services >= 60%)` 步骤用 `check-coverage-floor.py coverage.xml` 单独校验；该步骤先判断 `coverage.xml` 是否存在，区分"pytest 没跑起来"与"覆盖率不达标"两种红。
- **当前实际覆盖率**（v0.3.0 终态）：全局 **92.7%**，engine ≥ **73%** / services ≥ **82%**（来自 CI `coverage.xml` 的 `term-missing` 报告），均高于 40% / 60% 门禁。`pytest -m "not perf"` 全量 **383 个用例全绿**（含参数化展开，2026-12-30 核验）；`perf` 由独立的 Perf Baseline job 跑。

**Perf Baseline 测量项与结果位置**（`backend/tests/perf/test_plan_performance.py`）：

| 项 | 值 |
|---|---|
| 规模 | 200 个候选 POI × 7 天行程 |
| 指标 | 5 次运行的**中位数**耗时 ≤ 10s（NFR-P1，不含外部接口——引擎不触网，通勤矩阵由调用方传入） |
| 为什么中位数 | CI 机器波动大，单次绝对耗时必然 flaky；中位数对偶发慢运行有韧性，失败时打印全部 5 次便于判断"整体变慢"还是"一次抖动" |
| 附带断言 | 方案数 ∈ [1,3]，每天至少 1 个活动（顺带查功能退化） |
| 触发 | `@pytest.mark.perf`，PR 上跳过，只在 main / workflow_dispatch 跑 |
| 结果位置 | CI `perf` job 的 `pytest -m perf -s` 输出（stdout 打印各次耗时与中位数）；无独立报告文件 |

## 8.4 分支保护与发布流程

| 项 | 配置 |
|---|---|
| 规则集 | `protect-main`（id 27102459），`enforcement=active` |
| 要求 | 至少 1 个 approving review；push 后旧 approval 自动失效（`dismiss_stale_reviews_on_push`）；评论线程必须 resolve；禁删除；禁强推 |
| 证据 | `docs/evidence/protect-main-ruleset.json`、`docs/evidence/branch-protection-20261112.png` |
| 发布 | 功能分支 `feature/<issue>-<slug>` → PR → 评审 → Squash merge 到 `main` |
| 分支名规范（CI 校验） | `^(feature\|bugfix\|hotfix)/[0-9]+-[a-z0-9-]+$` 或 `chore/[a-z0-9-]+` 或 `dependabot/`、`renovate/` 前缀 |
| 提交信息规范（CI 校验） | Conventional Commits：`feat\|fix\|docs\|test\|refactor\|perf\|style\|chore\|build\|ci\|revert`，可带 `(scope): `，正文 ≥ 3 字符 |

**已知约束**：PR 作者不能自己 Approve 自己的 PR；跨 fork 的 PR 若需改动，必须由 fork 所有者推分支，不能替对方开替代 PR（第一阶段 #48 的教训）。`dismiss_stale_reviews_on_push=true` 意味着任何 push 都会作废已有 Approve，合并前若又推了代码需请评审人重新 Approve（#49 曾因此卡住）。评论线程未 resolve 会挡住合并，需逐个 `resolveReviewThread`（#38 曾一次 resolve 7 个线程）。

## 8.5 备份与回滚

| 场景 | 手段 |
|---|---|
| 数据回滚 | Alembic `downgrade`（每次迁移必须验证 `upgrade→downgrade→upgrade` 往返） |
| 应用回滚 | `main` 上 revert 对应 squash commit；因禁强推，历史永远可追溯 |
| 演示环境重建 | `docker compose down -v && docker compose up --build`（`-v` 会删数据卷，回到空库重新建库/迁移/种子） |

**演示库备份建议（`mysqldump`）**：

```bash
# 演示前几天，在改动数据前做一次基线备份（容器名以 compose 生成的为准，可用 docker compose ps 查看）
docker compose exec db mysqldump -uroot -proot_in_demo_only \
  --single-transaction --routines --triggers smarttrip > backup-$(date +%Y%m%d).sql

# 需要恢复时（先在空的 smarttrip 库上执行）
docker compose exec -T db mysql -uroot -proot_in_demo_only smarttrip < backup-20261116.sql
```

- **何时跑**：① 首次填好演示数据后（固定一份"干净基线"）；② 每次大规模改动演示数据前；③ 答辩当天开始前。
- `--single-transaction` 保证 InnoDB 一致性快照、不锁表；`--routines --triggers` 连同存储过程/触发器一起导出（本项目虽未用到，保留以防后续加）。
- 备份文件 `.sql` 含演示口令交互，别提交入库；放到 `.gitignore` 覆盖的目录或本地。

**演示前 30 分钟检查清单**：

- [ ] `docker compose down -v && docker compose up --build`，确认从空卷能一条命令起全栈
- [ ] `docker compose ps`：db 与 web 均 `healthy`（db healthcheck 20 次重试、web healthcheck 打 `/api/health`）
- [ ] `curl http://localhost:8000/api/health` 返回 `status: ok`、正确的 `version` 与 `env: prod`
- [ ] 打开首页，跑一遍主链路：填条件 → 生成 → 看到 1–3 套方案 → 切换方案 → 查看预算环图
- [ ] 确认降级提示正常：未配 Key 时页面出现"部分数据不可用"黄条，而非静默估算
- [ ] 确认 admin 接口风险已被知晓（见 7.6）：演示时不要公开 `POST /api/admin/strategies`
- [ ] 若改过代码：确认相关 PR 的 CI 全绿、review thread 全 resolve、有新的 Approve（push 会作废旧 approval）
- [ ] 备份一份当前演示库（见上 `mysqldump`）

## 8.6 运维观测

| 观测点 | 现状 |
|---|---|
| 健康检查 | `GET /api/health`，返回 `status: ok` + `version` + `env`（`api/health.py::HealthOut`）；刻意不依赖数据库，库挂了探针能立刻发现 |
| 日志 | 结构化 + `traceId`（见第 7.5 节），凭响应头 `X-Trace-Id` 追到日志 |
| 外部调用计数 | `adapters/call_budget.py::current()` 可读取当前上下文已用量，`budget(limit=...)` 设上限 |
| 部署探针 | compose 两个 healthcheck：`db` 用 `mysqladmin ping`、`web` 用 `/api/health`；CI 冒烟测试也打 `/api/health` |
| 错误率 / APM | ○ 暂未接入监控，靠日志 + `traceId` 人工排查 |

> **错误率监控的取舍**：课程项目规模小（单实例、8 个页面），引入 Prometheus/Grafana 的运维成本高于收益；且 `INTERNAL_ERROR` 的堆栈已落日志、每请求有 `traceId`，人工排查够用。待接入真实外部系统、需要 SLO 告警时再补 APM。这是有意的技术债，不是遗漏。

## 8.7 本章自检清单

- [x] 环境矩阵与 `docker-compose.yml` 实际内容一致（含端口 3307、账号 smarttrip）
- [x] `web` 启动命令逐字抄自 Dockerfile（`alembic upgrade head && uvicorn ... --workers 1`），并说明依据
- [x] 首次启动顺序（建库 → 迁移 → 种子）与种子 JSON 现状一致
- [x] CI job 名称与 `ci.yml` 一致（Backend / Templates / Repo Conventions / Perf Baseline / CI Summary）
- [x] 覆盖率数字来自 CI `coverage.xml`（约 93%），非估计；门禁口径 40% / 60% 有据
- [x] Perf Baseline 测量项（200 POI × 7 天、中位数 ≤ 10s）与结果位置（perf job stdout）明确
- [x] 「演示环境密码」明确标注不可用于生产
- [x] `mysqldump` 备份建议与演示前 30 分钟检查清单齐全
