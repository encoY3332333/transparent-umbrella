# 个人工程贡献说明书 — A（2024A）

> **状态：本人已核对定稿**。数据截至 **2026-12-13**，全部按 GitHub API 实测，标注了查询口径。
> 这份文件的用途是被核查，不是自述——每一条都要能在 GitHub 上点到。

| 项目 | 内容 |
|---|---|
| 姓名 | A（2024A） |
| 小组 | 第六组 |
| 角色 | 组长 / 仓库所有者 / 需求与文档负责人 / 评审人 |
| GitHub | [`encoY3332333`](https://github.com/encoY3332333) |
| 仓库 | https://github.com/encoY3332333/transparent-umbrella |
| 撰写周期 | 2026-10-27 — 2026-12-13（第 1、2 阶段） |

---

## 一、任务完成情况

### 1.1 我负责的 Issue

| Issue | 标题 | 状态 | PR |
|---|---|---|---|
| #2 | 游客登录与偏好建档 | **Closed** | [#53](https://github.com/encoY3332333/transparent-umbrella/pull/53) |
| #12 | POI 与活动数据维护 | **Closed** | [#37](https://github.com/encoY3332333/transparent-umbrella/pull/37) |
| #41 | 补排程引擎纯函数单元测试 | **Closed** | [#44](https://github.com/encoY3332333/transparent-umbrella/pull/44) |
| #42 | 补齐 main 分支保护配置证据截图 | **Closed** | [#40](https://github.com/encoY3332333/transparent-umbrella/pull/40)（证据入库，手工关闭） |
| #43 | CONTRIBUTING 补 PR 合并顺序与 rebase 纪律 | **Closed** | [#45](https://github.com/encoY3332333/transparent-umbrella/pull/45) |
| #51 | 软件设计规格说明书 V1.0 | **Closed** | [#54](https://github.com/encoY3332333/transparent-umbrella/pull/54)（#55/#57 由 B、C 补 3/4 与 5/7/8 章后合并） |
| #52 | 第 2 次项目进展报告 | **Closed** | [#58](https://github.com/encoY3332333/transparent-umbrella/pull/58) |
| #11 | 规划反馈 | Open（代码完成） | [#69](https://github.com/encoY3332333/transparent-umbrella/pull/69)，CI 全绿，待他人 Approve |

**完成度自评**：**7/8 已关闭**，全仓库 20 个 Closed Issue 中我关闭 7 个。#11 的模型/服务/接口/页面/12 个测试已完成并推送，合并即关闭。
说明：原表里的 #7（可行性校验与预算降本）实际由 B 承接（#27 / #60），不计入我的完成数——宁可少算，不冒领。

### 1.2 我实际做了什么

**需求基线（第 1 阶段）**

- 组织需求获取：问卷结构（N=32 有效样本）、访谈提纲 18 问，产出 `docs/guides/附件4_需求获取问卷与用户访谈提纲.docx`
- 撰写并冻结 SRS V1.0：5 章 + 2 附录，9 个功能需求、9 个用例、24 条业务规则、21 张数据表，14 张 UML 图
- 建立需求→用例→Issue 三级追溯矩阵（SRS 3.6）

**架构与决策**

- `docs/architecture.md`：5 层分层、两条主链路数据流、8 张核心表、降级策略表
- `docs/api.md`：9 个用例的接口契约、统一响应体、39 个错误码
- `docs/adr/` 7 份，其中 ADR-007 记录技术栈由 Spring Boot + Vue 3 切换为纯 Python 的完整权衡

**协作基建**

- `CONTRIBUTING.md` 9 章：分支命名、Commit 规范、评审规则、6 条硬性约束
- `.github/`：Issue 模板、PR 模板、CODEOWNERS、四段式 CI（backend / templates / lint-repo / ci-summary）
- ruleset `protect-main`：1 个他人 Approve + 必需检查 + 线程解决 + 禁强推
- 14 个 Issue 拆到 2–8 小时粒度并指派，配套 `附件5_需求清单与Issue拆分表.xlsx`

**代码（第 2 阶段主要投入）**

- #48：出行条件校验 schema / service / API / 页面（rebase 后替代 #29，业务归属 C 的 #3），12 个测试
- #53：UC-01 验证码登录与偏好建档——tourist 模型、认证 API、依赖注入、偏好页，27 个测试
- #60：`budget_breakdown` 与 `budget_summary` 四类口径同源（#56 遗留问题闭环）
- #44：排程引擎纯函数单元测试 10 个（cost_ratio / crowd / weights 边界）
- #69：规划反馈全栈——模型、schema、service（敏感词/版本快照/24h 覆盖）、API、Alpine 反馈页，12 个测试

**文档统稿**

- SDD：骨架 + 第 1/2/6 章 + 追踪矩阵（#54），并统稿合稿、导出 docx 作为第 2 次报告附件
- 两期进展报告：第 1 次（#37）、第 2 次（#58），逐条闭环老师第 1 次批阅的 5 条意见
- 三份个人贡献说明书体系（#39）与演示账号清单评审（#67）

### 1.3 数据自查（GitHub 可核对）

| 指标 | 我的数字 | 课程下限 | 口径 |
|---|---:|---:|---|
| 有效 Commit | **11**（squash 合并提交） | 8 | `gh pr list --author encoY3332333 --state merged` |
| 合并的 PR | **11**（#37 #38 #39 #40 #44 #45 #48 #53 #54 #58 #60） | 4 | 同上 |
| Closed Issue | **7**（#2 #12 #41 #42 #43 #51 #52） | 4 | `gh issue list --assignee encoY3332333 --state closed` |
| 对他人 PR 的评审 | **16 个 PR / 21 条行内评论** | 6 | reviewed-by 查询 + pulls/comments |
| 有效测试用例 | **49**（#44 10 + #53 27 + #69 12）；合并后 main 全量 **341** | 5 | 按新增 `def test_` 计 |

### 1.4 差距与原因（不藏）

1. **第 1 阶段文档没走本人账号**：当时图快用 B 的账号开 PR，我的账号只有 initial commit。整改已落地——#37–#40 四个文档 PR 均由本人提交，此后每个 Issue 一个 PR。
2. **保护开启前有 12 个 PR 自评自合**（2026-11-12 前）。ruleset 生效后零自合，本阶段所有合并均有他人 Approve 记录。
3. **会议纪要只有 2 次**（第 1 次立项会、第 2 次需求评审会），课程要求 ≥4 次。这是当前 B6 协作项最大风险，第 3/4 次须真实开会后补，不能预制。
4. **评审深度不均**：21 条行内评论集中在 #53/#61/#62/#66/#67，早期 PR 多为审批式通过（只点 Approve、不留行内意见），这部分含金量不足，如实说明。
5. **本文件曾长期停在 11-12 的旧数据**（写「合并 PR 0」），比实际严重低估，本轮按 API 实测重写。

## 二、典型片段：一次真实的权衡

ADR-007（技术栈切换）是本项目代价最大的一次决策：Java + Vue 3 的方案已在架构文档和 14 个 Issue 里写死技术备注，切换意味着全部重写。

判断依据是三个人的语言基础 + CI 维护成本：两套运行时 = 两套缓存、两套安全更新、两倍 CI 时间。最终选 Python（FastAPI + Jinja2 + HTMX），CI 从 4 分钟降到 1 分 40 秒，本地环境从「JDK + Maven + Node + MySQL」降到「Python + SQLite」。代价是返工约 6 小时（文档重写 4h + Issue 备注 2h），被否决的三个方案一并记在 ADR 里。

## 三、代码贡献

### 3.1 已合并 PR

| PR | 分支 | 内容 | 规模 | 合并日期 |
|---|---|---|---|---|
| #37 | `docs/report-final` | 第 1 次进展报告定稿、附件与仓库地址校正 | +19/−14 | 11-16 |
| #38 | `docs/repo-sync` | README、考核自查表、发布说明同步现状 | +494/−671 | 11-16 |
| #39 | `docs/process-review` | 交叉评审机制 + 三份个人贡献说明书 | +519/−10 | 11-16 |
| #40 | `docs/evidence-branch-protection` | main 分支保护配置截图 | +18/−0 | 11-16 |
| #44 | `test/scorer-unit` | 排程引擎纯函数单测 10 个 | +93/−0 | 11-16 |
| #45 | `docs/contributing-merge-order` | CONTRIBUTING 补合并顺序与 rebase 纪律 | +2/−0 | 11-16 |
| #48 | `feature/3-travel-condition-v2` | 条件校验 API（rebase 后替代 #29） | +715/−8 | 11-16 |
| #53 | `feature/2-auth-profile` | UC-01 登录与偏好建档，27 个测试 | +1335/−232 | 12-03 |
| #54 | `docs/sdd-1-2-6` | SDD 骨架 + 第 1/2/6 章 + 追踪矩阵 | +854/−0 | 12-10 |
| #58 | `docs/report-2` | 第 2 次进展报告 + SDD docx 附件 | +118/−2 | 12-10 |
| #60 | `fix/budget-breakdown-consistency` | 预算四类口径同源（#56 遗留） | +7/−2 | 12-10 |

### 3.2 主要模块

- `backend/app/api/auth.py`、`backend/app/services/auth_service.py`（#53）
- `backend/app/models/tourist.py`、`backend/app/schemas/tourist.py`（#53）
- `backend/app/api/feedback.py`、`services/feedback_service.py`、`models/feedback.py`、`schemas/feedback.py`（#69）
- `backend/app/templates/feedback/form.html`（#69）
- `backend/app/schemas/condition.py`、`services/condition_service.py`（#48）
- `docs/sdd/01-overview.md`、`02-requirements.md`、`06-data-design.md`
- `docs/api.md`、`docs/architecture.md`、`docs/adr/`、`CONTRIBUTING.md`

### 3.3 v0.3.1：排程按片区重写 + 天气入约束（2026-12-30）

演示前自查发现两处「文档写了、引擎没做」：`_travel_minutes` 对通勤矩阵缺项一律返回 30 分钟，
5 公里和 45 公里在引擎眼里是同一个数，远郊景点会和市中心挤在同一天；`PlanContext.weather_by_day`
一直为空，BR-08 与 0.25 天气权重都在空转。本轮不是改文案，是动了排程本体：

- `app/engine/geo.py`（新增，纯函数）：`haversine_km` / `pair_km` / `span_km` / `road_minutes`，
  并剔除 `(0,0)` 这类脏坐标
- `app/engine/packer.py`：单日片区半径 15 km、单段跨距上限 50 km、整体跨度上限为半径 × 1.6，
  三重检查进 `_fit`；`_travel_minutes` 改为「矩阵 → 直线估时 → 30 分钟兜底」；`_geo_penalty`
  让同等条件下偏向近点；放宽只在**最后一天**不足 2 个点时发生（否则远点会被硬塞，本该留给后一天）
- `app/adapters/weather.py`（新增）：OpenWeatherMap 真实源 + 确定性演示兜底，按天取最差天气、
  温度取 min/max、1 小时缓存、`degraded=("weather:demo",)`
- `app/api/itineraries.py`：`_context` 填 `weather_by_day`；结果页每天 header 出天气 chip
- `tests/test_geo.py` 10 个、`tests/test_weather.py` 10 个；全量 402 用例 + ruff 全过
- 现场实测：4 天西安，Day1 兵马俑+华清宫（6.4 km），Day2/3/4 城内三片（1.8 / 2.2 / 4.7 km）；
  暴雨日三个点全室内，理由写明「01-02 天气不适宜户外，已全部改排室内景点」

### 3.4 验证结果

- #53 分支：`pytest` 全绿，新增 27 个认证/偏好测试；PR CI 五项通过
- #69 分支：`pytest` **341 passed**，`ruff check` 与 `ruff format --check` 均干净；PR CI（Backend / Templates / Repo Conventions / CI Summary）全绿
- main 当前：**329 passed**，#69 合并后 341；覆盖率门禁随 #33 生效（engine/services ≥60%）
- 三次全量回归均无既有用例回归，新增代码未降低覆盖率门禁

## 四、评审贡献

| PR | 作者 | 我的关注点 |
|---|---|---|
| #29 / #30 / #31 | C | 分支基底、调整页交互边界 |
| #32 / #33 | B | 引擎权重与覆盖率门禁 |
| #46 / #49 | B | 任务闭环与文档一致性 |
| #54 / #55 / #56 / #57 | B、C | SDD 章节与代码一致性、`from_context` 接线返工 |
| #61 | C | Leaflet 本地化、结果页降级路径 |
| #62 | C | 分享 token 安全（不泄露游客字段）、ICS 导出 |
| #66 | C | 保存事务下沉是否符合 SDD 7.2 分层 |
| #67 | C | 演示账号/数据与 `pois.json`、TTL 默认值逐条核对 |

- 覆盖 **16 个 PR、21 条行内评论**（下限 6 个 PR）。
- 典型返工：#56 的 `from_context` 未接线，我要求补测试后重提；#62 分享接口最初返回游客字段，要求改独立 `ShareItineraryOut`。

## 五、测试与缺陷

- 直接新增测试 **69 个**（v0.3.1 补 geo 10 + weather 10）：#44 引擎纯函数 10 个、#53 登录与偏好 27 个、#69 反馈 12 个。
- 缺陷闭环：#56（预算四类口径不一致）→ #60 修复；#55 分支命名触发规则门禁 → 推动 CONTRIBUTING 补合并顺序（#45）。
- 已知不足：反馈特性的敏感词表为演示子集（8 词），未接内容审核网关，已在 PR 描述中标注为「演示口径」，未冒充分完成。

## 六、协作与文档贡献

- 主持第 1、2 次组会并整理纪要；建立 `docs/meetings/` 归档约定（md + docx 双份）
- 建立 PR 模板四段式（变更/验证/风险/关联）与「先评审后合并」纪律，12-10 合并波按依赖顺序一次合入 12 个 PR
- 统稿第 2 次报告并导出 SDD docx，把老师第 1 次批阅的 5 条意见做成闭环表
- 维护 `docs/reports/README.md`、`docs/assessment-checklist.md` 两份口径文档

## 七、自评与反思

### 7.1 自评依据

- Issue 关闭 7/8、merged PR 11、评审 16 个 PR，均高于课程下限
- 第 2 阶段承担了 3 个功能 Issue（#2/#11/#60）与 SDD/报告统稿，是合并波的组织者

### 7.2 不足

1. 第 3/4 次会议纪要缺失，是 B6 唯一硬缺口
2. 第 1 阶段把文档 PR 交给他人账号，流程失误，已整改但记录仍在
3. 评审偏「审批式」，行内意见集中在少数 PR
4. 个人贡献文档更新滞后，靠本轮补写

### 7.3 下一步

| 时间 | 事情 |
|---|---|
| 12-14 | 催 #69 评审并合并；本文件提 PR |
| 12-15 | 主持第 3 次会议（Sprint 计划），补齐纪要 |
| 12-16 | 重算 assessment-checklist，答辩演练第 1 轮 |
| 答辩前 | 第 4 次验收会纪要入库，主链路演示脚本定稿 |

## 八、真实性声明

本文件所有数字均可用 GitHub 公开数据复核：PR 列表、Issue 关闭记录、评审评论、main 提交历史。未完成项（#11 待合并、第 3/4 次会议纪要）已如实标注，不以「进行中」冒充「已完成」。

### 3.4 每日强度、调整页加点与「允许重复」（v0.3.2）

上一版把「一天该排几个点」写死在引擎里：默认一天最多 4 个、亲子降到 2 个，用户想「轻松逛」
或「早到晚密集」只有标签可点，没有对应参数。三处改动：

- `app/engine/packer.py`：`PACE_LIMIT_MINUTES`（6/10/13 小时）、`PACE_MAX_ACTIVITIES`（2/5/6 个）、
  `REPEAT_DECAY=0.72`。强度只**收紧**不放松——与亲子/多人/预算紧的 2 个点取更小值。
  `allow_repeat=True` 时候选池不剔除已去过的点，改为对 `repeat_ids` 乘 0.72 降权。
- `app/services/adjust_service.py`：重排段改为按天构建 `sequence`，先校验 `additions`
  （同城、同一天不重复），再按 `position` 插入；新活动用 `geo.pair_km` + `geo.road_minutes`
  估算通勤，时长 90 分钟。
- `app/engine/feasibility.py`：`from_context` 把 `pace` 映射成 `daily_limit_minutes`。
  这条改的是**真 bug**：校验器原先写死 600 分钟，选「密集」时引擎排出的 690 分钟方案
  被自己判成 `PLAN_INFEASIBLE`，用户看到的是「无法生成满足全部硬性约束的方案」。

新增测试 `tests/test_pace_repeat.py`（9 条，强度差异 / 重复降权 / 理由文案）与
`tests/test_adjust_add.py`（5 条，插入位置 / 同城校验 / 同日去重 / 页面按钮）；
本轮全量 **432 passed**，ruff / format / mypy 全绿。

### 3.5 「每天玩多久」真正生效（v0.3.3）

v0.3.2 上线强度档后，验收反馈是「选了十小时，生成出来每天还是 3 小时、2 个点」。
排查结论不是强度参数不够大，而是三条旧逻辑在用户看不见的地方把强度压掉了：

1. `explore` 页把选中景点的标签聚合成 `preferenceTags`，而排程用 `"亲子" in preference_tags`
   判定亲子模式、把每天活动数压到 2。选「故宫 + 科技馆 + 自然博物馆」就被当成了带娃家庭。
   → 亲子改为只看用户显式选择的团型 `party_type`（`TouristProfile` / `Requirement` /
   `engine_bridge` 三处打通）。
2. 「人数 ≥ 3 或人均预算紧 → 每天 2 个点」的砍量逻辑删除。预算该影响的是门票选择，不是数量。
3. 博物馆 17:00–17:30 关门，17:30 之后当天必然空着，所以窗口再长也排不出第 3、4 个点。
   → 新增「夜场补位」：白天候选排完、窗口仍够，就补 20:00 后营业的街区/公园/夜市。

参数层面把三档拉开（`PACE_LIMIT_MINUTES` 8/12/13.5 小时、`PACE_MAX_ACTIVITIES` 3/5/6、
新增 `PACE_VISIT_MINUTES` 90/90/70 分钟），并把结果页徽标从「游玩约 3.0 小时 · 2 个点」
改成「09:00–20:30 · 游览 6.0 小时 · 4 个点」，把「在景点里多久」和「一天多长」分开写。
