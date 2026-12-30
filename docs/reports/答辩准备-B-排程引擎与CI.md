# 答辩准备材料 — B：排程引擎与 CI 门禁

> 用途：B（刘婕 / `richkoijx`）答辩时被问到**排程引擎（#6、#7）**与 **CI 门禁（#14）**的回答底稿。
> 口径：每个数字、每个分支名都能在 GitHub 仓库或 SDD / ADR 里指到；不写"差不多""大概"。
> 维护日期：2026-12-30（按 v0.3.0 发布终态复核）。代码以 `main` 实际内容为准，本文引用的行号会漂移，**以函数名定位**。

---

## 一、30 秒总述（开场可以背的）

> "我负责两块：一是排程引擎，把候选 POI 变成 1–3 套可执行行程，核心是**综合评分 + 贪心装箱 + 必去项锁定**；二是 CI 门禁和覆盖率基线，让三个人的代码每次 PR 都被同一套规则检查。引擎追求的是**在 10 秒预算内给出可解释、可复现的方案**，不是数学最优——这个取舍写在 ADR-003 里。CI 这边把'评审 + 5 个 job + lint/format/类型/覆盖率四项硬门禁'做成必需检查，任何 PR 红着就合不进来。"

---

## 二、排程引擎（#6 / #7）

### 2.1 引擎做什么、不做什么

- **输入**：候选 POI（含价格 / 类别 / 开放时间 / 标签 / 拥挤度）+ 每日天气 + 通勤分钟矩阵 + 游客偏好（标签、预算、天数）。入口是 `engine/strategy_engine.py::StrategyEngine.plan()`。
- **输出**：1–3 套 `PlanResult`，按「均衡 → 省钱 → 偏好」排序，每套含按天活动、推荐理由、所用权重。
- **纯净层约束**：`engine/` 不 import `adapters/`、`models/`、SQLAlchemy。所有外部数据由编排层（`services/plan_service.py`）注入，引擎只接受普通 dict / dataclass。**答辩价值**：这层隔离让引擎可以脱离数据库和外部 API 单独跑单测和性能基线。

### 2.2 三个关键设计（最可能被追问）

**① 为什么用贪心 + 评分，不用 ILP / 动态规划？**

直接引用 ADR-003 的四条理由，挑两条讲透即可：

- **时间预算是硬约束**：NFR-P1 要求 P95 ≤ 10s，其中外部数据占 3–5s，留给算法只有约 5s。300 POI × 15 天 × 6 时段的 ILP 是 27000 个 0-1 变量，5 秒内拿到有质量保证的解需要专业调优，超出团队能力边界；一旦超时，指标直接失守。
- **"可解释"是产品卖点**：SRS 要求每套方案附推荐理由（F5）。贪心的每一分都能拆开（`因天气晴朗 +`、`因拥挤度 92 −`），ILP 要做事后归因，成本高得多。
- 补充：DP 的状态空间要记录"哪些 POI 已访问"，2^300 不可能，剪枝后本质还是贪心，所以老实写贪心。评分公式：
  `Score(p,d) = w_pref·偏好 + w_weather·天气 − w_crowd·拥挤 − w_travel·通勤/30 − w_cost·价格/预算`，默认权重 `0.10 / 0.25 / 0.23 / 0.14 / 0.28`（来自问卷 Q5 加权排序，和为 1），存 `strategy_parameter` 表可调。

**② 三套方案怎么做到重合度 < 70%（验收标准）？**

这是`strategy_engine.py` 的核心，也是最容易答错的点——**不是靠随机扰动**：

- **主杠杆：换候选池**（硬隔离）。省钱方案只在低价池挑（门票 ≤ 价格中位数 × 0.5），偏好方案只在命中用户标签的池里挑，必去项一律保留（"必去"语义优先于"省钱"）。
- **次杠杆：权重扰动**。在各自池子里再把 `w_cost` +0.15 / `w_pref` +0.20。
- 为什么光调权重不够：POI 价格只有稀疏几档（0/30/60/120/180），把 `w_cost` 从 0.28 提到 0.40 排序几乎不变，实测重合度 0.90–0.95。换池子后实测 0.32–0.57，稳定达标。
- 重合度用「交集 / 较小集合」而不是 Jaccard（`overlap_ratio()`）：3 个活动里 2 个一样，Jaccard 会被分母稀释看着像"低重合"，用较小集合做分母更严格。
- 底线：`_dedupe()` 只剔除重合过高的方案，**不做强制换血重排**——早期试过踢掉低分 POI 重算，在 20 候选 / 4 天时会把方案搞成不足 2 活动/天，反而不达标。宁可少给一套，也不给残缺方案；全被剔除时至少保留第一套。

**③ 必去 POI 怎么保证一定排进去？**

- 预处理 `_prefer_must()` 把必去项排到候选最前，`Packer` 同分时先到先得，让它们在"当天还有空位"时优先落位，避免第 1 天塞满后必去项排到第 3 天却已关门。
- 校验层 `FeasibilityChecker` 另做硬检查；**必去项前置 + 校验兜底**两层保证，不靠单一手段。

### 2.3 可行性校验与三步降本（#7）

`engine/feasibility.py::FeasibilityChecker.validate()` 对 `PlanDraft` 做四类校验，返回结构化 `Conflict`：

| 校验 | 代码 | 级别 | 说明 |
|---|---|---|---|
| 时间冲突 | `TIME_OVERLAP` / `TRANSFER_SHORT` / `DAILY_LIMIT` | ERROR | 重叠、通勤不足、单日跨度超上限 |
| 开放时间 | `OUT_OF_OPEN_HOURS` | ERROR | 早于 open / 晚于 close |
| 天气约束 | `WEATHER_UNSUITABLE` | ERROR | 恶劣天气仍排户外（BR-08） |
| 预算超限 | `BUDGET_EXCEEDED` | WARN | 不拦截，交给降本迭代；未定价门票另报 `PRICE_PENDING` WARN |

- `severity` 语义：**ERROR 硬性不可行，`PlanService.generate()` 丢弃该方案**；WARN 可用但提示。
- 三级校验的上下文（预算 / 天气 / 通勤矩阵）由 `from_context()` 从 `PlanContext` 注入，缺省构造只做不依赖外部的校验，方便纯单测。

三步降本 `engine/budget_iterator.py::BudgetIterator` 顺序**写死不可调换**：

1. 住宿降档（舒适 300 → 经济 180 元/晚/人，同区域）；
2. 付费景点换同类免费景点；
3. 缩短天数（从最后一天往前删，**保留首尾两天**，下限 2 天）。

循环上限 30 次是安全阀，实际每步只能做一次，很快收敛。兜底：**迭代耗尽仍超支不抛异常、不返回空方案**，带 `over_budget=True` + `overspend` 金额返回，结果页显示「已降至最低仍超支 ¥N」。建议基于**原始状态**生成（告诉用户当初能省多少），不是降完后的"已省 ¥0"——这个是容易被追问的细节，答出来加分。

### 2.4 性能基线（背这个数）

- 用例：`backend/tests/perf/test_plan_performance.py`，**200 POI × 7 天 × 5 次**，取中位数，阈值 10s。
- 只在 `main` push 和手动触发时跑（PR 上跳过，避免 runner 波动误伤）。
- 断言顺带查功能没退化：方案数 ∈ [1,3]、第 1 天至少 1 个活动。
- 若被问"实测多少"：以 CI `Perf Baseline` job 当次输出为准（打印了每次耗时和中位数），不要口报一个固定数——每次 runner 不同。

---

## 三、CI 门禁（#14）

### 3.1 五个 job 与依赖

`ci.yml` 的 job：`backend` / `templates` / `lint-repo` / `perf` / `ci-summary`。

- `backend`（Backend, Python 3.11）：装依赖 → `ruff check app tests` → `ruff format --check app tests` → `mypy app`（**#82 起为硬门禁**，已删 `continue-on-error: true`，报错直接让 Backend job 失败）→ `pytest -m "not perf"` 带覆盖率。
- `templates`（Templates, Jinja2）：编译全部模板 + 检查静态资源引用，防止模板写错逃过 Python 测试。
- `lint-repo`（Repo Conventions，仅 PR）：分支命名正则、Conventional Commits 校验、硬编码密钥扫描、文档链接检查。
- `perf`（Perf Baseline，仅 main / 手动）：跑 `-m perf` 性能基线。
- `ci-summary`：`needs: [backend, templates]`，任一 failure 就 `exit 1`。**分支保护把它设为必需状态检查**，所以"CI Summary 红 = 合不进来"。

### 3.2 三个能讲出门道的细节（评审时提过的问题，答辩可反向展示）

1. **区分"pytest 没跑起来"和"覆盖率不达标"**：两者都表现为红，但方向完全不同。`Coverage floor` 步骤先检查 `coverage.xml` 是否存在，不存在就直接报错退出，不让它误报成"覆盖率不足"把排查方向带偏。
2. **commit 校验只查本 PR 新增提交**：用 `git log --no-merges BASE..HEAD`，并且 `fetch-depth: 0` 取完整历史。踩过的坑：`--depth=1` 会把 `origin/main` 变成无父的浅提交，`main..HEAD` 把整部历史算进来，所有人卡在一条改不掉的旧提交上。
3. **perf job 的 guard 用相对路径**：该 job 的 `working-directory` 已经是 `backend`，guard 必须写 `pyproject.toml`，写成 `backend/pyproject.toml` 会变成 `backend/backend/...` 永远为假——这是评审 #33 抓出来的，答辩可当"评审真的发现了问题"的例子。

### 3.3 覆盖率门禁数字

- 全局 `--cov-fail-under=40`（pytest 内强制）；
- engine + services ≥ 60%，由 `scripts/check-coverage-floor.py coverage.xml` 单独校验；
- 当前实测（v0.3.0 终态）：全局 **92.7%**，engine ≥ **73%** / services ≥ **82%**（门槛 60%），`pytest -m "not perf"` 全量 **383 个用例全绿**（含参数化展开）。
- 命令口径要背准：CI 与 README 的 383 口径都是 `pytest -m "not perf"`（含参数化展开），perf 由独立的 Perf Baseline job 跑；本地 `pytest -q` 会把 perf 一起跑、数量略多，答辩一律以 CI 口径为准。

### 3.4 门禁之外的工程治理

- `main` 分支保护 ruleset `protect-main`（2026-11-12 开）：至少 1 人他人 Approve + CI 必过 + 评论线程全解决 + 禁强推。
- 历史坦诚点：**前 12 个 PR 是保护开启前自评自合**的，已如实写进 B.md 的"差距与原因"，不藏。

---

## 四、高频追问速答

| 追问 | 一句话回答 |
|---|---|
| 贪心不保证最优，用户为什么接受？ | SRS 从没承诺最优，要的是"说得通 + 可解释 + 10 秒内"；极端次优用多方案让用户选来缓解，写在 ADR-003。 |
| 权重怎么来的？ | 问卷 Q5 加权排序换算，和为 1，存 `strategy_parameter` 表可运行时调，每次生成记版本号（BR-20）。 |
| 换币种 / 城市价位不同，低价池会不会空？ | 用相对中位数 × 0.5 而非绝对金额；池子 < 5 个候选时回退全量。 |
| 必去项和省钱冲突听谁的？ | 必去优先——低价池/偏好池都强制保留必去项。 |
| 超预算就报错吗？ | 不报错、不空方案；三步降本后仍超支就带超支金额返回，页面提示。 |
| 多 worker 能不能提速？ | 不能——验证码和登录失败计数在 `auth_service` 进程内，Docker 固定 `--workers 1`，这是硬约束（已写进 SDD 第 7/8 章）。 |
| 覆盖率 92.7% 怎么测的？ | `pytest --cov=app --cov-report=term-missing` + `check-coverage-floor.py coverage.xml`，CI 口径 383 个用例全绿；engine ≥73% / services ≥82% 由目录门禁单独校验。 |
| mypy 红了会拦合并吗？ | **会**。#82 删掉了 `continue-on-error: true`，`mypy app` 成为硬门禁：报错 → Backend job 失败 → CI Summary 失败 → 被保护规则拦下。门禁生效后暴露过 1 处冗余 cast（`strategy_service.py` 的 `cast(StrategyParams, cached)`）并修掉，现 72 个源文件零报错。四项硬门禁：Ruff + format + mypy + pytest/覆盖率，外加 CI Summary 必需检查。 |

---

## 五、答辩前自检清单

- [ ] 能不看稿讲清"三套方案为什么靠换池子而不是调权重"。
- [ ] 能说出四类校验哪些是 ERROR（拦截）、哪些是 WARN（提示）。
- [ ] 能说出三步降本顺序，以及"保留首尾两天"。
- [ ] 能说清 CI 五个 job 名字，以及 CI Summary 为什么是必需检查。
- [ ] 能说清引擎是纯净层、不碰 ORM（被问"怎么测"时答这个）。
- [ ] 数字以 CI 当次输出为准，不口报固定性能值。
