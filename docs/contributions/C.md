# 个人工程贡献说明书 — C（2024C）

> GitHub：[@star-X09](https://github.com/star-X09)　｜　小组：第 1 组　｜　角色：组员 1 / 需求分析与前端、测试、SDD 第 3/4 章
>
> 数据截至：**2026-12-10**。所有条目均可在 GitHub 仓库中逐条核查；未完成项如实标注。

---

## 一、任务完成情况

### 1.1 我负责的 Issue

| Issue | 标题 | 状态 | PR | 实际产出 |
|---|---|---|---|---|
| #3 | 出行条件录入与校验 | **Closed** | [#48](https://github.com/encoY3332333/transparent-umbrella/pull/48) | 条件校验 schema / service / API / 页面，12 个测试；代码经 #48 合入 main |
| #5 | 候选 POI 筛选与拥挤度计算 | **Closed** | [#31](https://github.com/encoY3332333/transparent-umbrella/pull/31) | 候选筛选、拥挤度、批量人流适配，23 个测试；已合并 |
| #9 | 行程局部调整 | **Closed** | [#30](https://github.com/encoY3332333/transparent-umbrella/pull/30) | 调整页、上移/下移/删除/锁定、撤销/重做、预算联动，4 个测试；已合并 |
| #8 | 行程结果页（时间轴 + 地图 + 预算） | **Closed** | [#61](https://github.com/encoY3332333/transparent-umbrella/pull/61) | 结果页、详情 API、活动抽屉、本地 Leaflet 地图、四类预算，7 个测试；已合并 |
| #10 | 行程收藏与分享 | **Closed** | [#62](https://github.com/encoY3332333/transparent-umbrella/pull/62) | 保存、我的行程、HMAC 分享链接、只读分享、ICS 导出，14 个测试；已合并 |
| #64 | 地图按天分组绘制 | **Closed** | [#66](https://github.com/encoY3332333/transparent-umbrella/pull/66) | 跨天不连线、按天独立 polyline、通勤标签只挂天内段，1 个测试；已合并 |
| #65 | 收藏保存事务下沉 | **Closed** | [#66](https://github.com/encoY3332333/transparent-umbrella/pull/66) | `ShareService.save()` 接管归属/上限/改名/commit，1 个 service 测试；已合并 |
| #51 | SDD 第 3/4 章 | **Closed** | [#55](https://github.com/encoY3332333/transparent-umbrella/pull/55) | 模块设计、接口设计、引擎类图与生成时序图；已合并 |

**完成度自评**：**7 个 Issue 已关闭**（#3、#5、#9、#8、#10、#64、#65），SDD 第 3/4 章也随 #55 合并。  
当前 C 名下没有 Open PR；剩余开源任务 #11 归 A，不属于本人。

### 1.2 我实际做了什么

#### 需求获取与分析

- 设计并发放《自由行行程规划习惯调查》问卷，回收 47 份，按“作答时长 ≥60 秒且未全选同一选项”剔除 15 份，得到 **32 份有效样本**。
- 对 5 名有自由行经历的同学做半结构化访谈，每人 20–25 分钟，按“行前决策—行程编排—行中调整—行后复盘”四阶段设计 18 个问题，整理约 4.2 万字访谈转写稿。
- 拆解 3 款主流行程规划产品，从天气融合、人流量提示、预算管理、活动日历、可调整性、分享、离线可用等 9 个维度做能力对比，识别出“天气 + 人流量 + 预算的联合约束”是本项目差异化切入点。
- 撰写 SRS 3.1 功能概述、3.2 用例模型，以及 3.3.1、3.3.2 两个用例的完整业务分析，约 4100 字；负责第 5 章界面原型 S1–S6 的交互说明，把访谈中“生成过程中不敢关页面”的痛点转化为 S4“行程生成中”的分步进度提示。

#### 代码与测试

- **#3 出行条件录入与校验**（PR #29 → #48）：新增条件校验 schema、service 与 `POST /api/conditions/validate`，实现 `/conditions/new` 页面和表单错误回显；覆盖日期倒置、超过 15 天、预算过低、标签超过 6 个、必去/必避冲突、城市无法解析、非数字预算、城市名中间空格等边界。
- **#5 候选 POI 与拥挤度**（PR #31）：新增 `CandidateSelector`、`CrowdIndexCalculator`、`TrafficServerAdapter`；实现同城/PUBLISHED/必去必避/标签筛选、候选不足放宽、20–300 规模控制、拥挤度公式、批量人流查询、24h 缓存与降级。
- **#9 行程局部调整**（PR #30）：新增 `/itineraries/{id}/adjust` 页面与按天时间轴，支持上移/下移/删除/锁定、撤销/重做、预算联动。
- **#8 行程结果页**（PR #61）：
  - 新增 `GET /api/itineraries/{id}` 详情接口与 `GET /itineraries/{id}` 页面；
  - 时间轴按天渲染活动，显示时间、费用、通勤、锁定/拥挤标签；
  - 地图使用**本地 Leaflet 1.9.4**，POI 标记 + 路线 + 通勤分钟标签；无坐标时降级为按天列表；
  - 预算使用 #7 的四类汇总，CSS `conic-gradient` 环形图；
  - 新增活动详情 HTMX 抽屉与 404 页面。
- **#10 收藏与分享**（PR #62）：
  - `POST /api/itineraries/{id}/save` 保存并命名，单账号上限 50 份；
  - `GET /api/itineraries` 我的行程列表；
  - `POST /api/itineraries/{id}/share` 生成 HMAC-SHA256 签名链接，7 天有效；
  - `GET /api/share/{token}` 使用独立 `ShareItineraryOut`，不返回手机号、姓名等游客字段；
  - `GET /api/itineraries/{id}/ics` 导出日历，按活动生成 VEVENT；
  - 新增 `/itineraries` 我的行程页、`/share/{token}` 只读分享页。
- **#64/#65 演示收尾**（PR #66）：
  - 地图 segment 只对同一天相邻点生成，前端按 `day_no` 分组画独立 polyline，跨天不连线；
  - 通勤标签只挂天内段，segment 带 `from_index/to_index`；
  - `ShareService.save()` 接管归属校验、50 份上限、认领、改名与 `session.commit()`；
  - `api/share.py` 不再直接提交事务，符合 SDD 7.2 的分层约束。
- **SDD 第 3/4 章**（PR #55）：按代码核对并补齐模块职责、对外接口、协作关系、异常路径、21 条路由与鉴权矩阵；新增引擎类图、生成编排时序图。

### 1.3 数据自查（GitHub 可核对）

| 指标 | 我的数字 | 课程下限 | 说明 |
|---|---:|---:|---|
| 有效 Commit | **约 28**（含本轮 8 个） | 8 | #29/#30/#31 的 20 个 + #55/#61/#62/#63/#66 的 8 个；部分分支被 squash |
| 合并的 PR | **7**（#30、#31、#55、#61、#62、#63、#66） | 4 | #3 经 #48 合入，但作者不是本人，不计入 |
| Closed Issue | **7**（#3、#5、#9、#8、#10、#64、#65） | 4 | 当前 C 名下无 Open Issue |
| 对他人 PR 的有效评审 | **6** | 6 | #32 2 条、#33 2 条、#39 2 条，分布于 3 个 PR |
| 有效测试用例 | **62** | 5 | 原 39 个 + #8 的 7 个 + #10 的 14 个 + #64 的 1 个 + #65 的 1 个 |

### 1.4 差距与原因（不藏）

1. **#10 的二维码没有接入**：分享面板已提供复制链接、导出日历；没有引入新的二维码库，不冒充分已完成。
2. **B6 文档提交仍偏少**：目前有 SDD #55、贡献说明书 #63 与本次更新；会议纪要仍只有 2 次，需要补第 3/4 次。
3. **#58 报告与 SDD docx 由 A 统稿**，不是本人产出；本人只提供个人工作素材与数据核对。
4. **#11 规划反馈归 A**，不在本人任务范围；当前 C 名下没有代码/文档 PR 待合并。
5. **早期合并节奏偏慢**：功能先做、PR 后补，导致部分工作积压到阶段末才合并；后续应先确认依赖再排期。

---

## 二、典型片段：一次真实的需求判断

问卷里有 21/32 的人把“下雨天被安排户外景点”列为最常踩的坑；但访谈里 6 个人说“下雨也想去，只是希望有替代方案”。

这两组信息表面冲突：

- 问卷支持“自动剔除户外”；
- 访谈支持“保留但给备选”。

最终在 SRS 里定成 **BR-08**：暴雨 / 大风 ≥6 级 / 高温 ≥38℃ 时，先剔除户外类 POI，同时在结果页标注“因天气调整”，并给出 1–2 个室内备选。  
这个判断的依据和反例都写进了附件 4 的访谈记录，评审时可以直接对照。

> 注：BR-08 是天气禁排户外，BR-09 是拥挤度 ≥80 时避开 10:00–15:00，两者不能混。

---

## 三、代码贡献

### 3.1 已合并 PR

| PR | 分支 | 内容 | 状态 |
|---|---|---|---|
| #29 → #48 | `feature/3-travel-condition-v2` | 条件校验 schema/service/API/页面 | 已合并（#3 Closed） |
| #30 | `feature/9-adjust-itinerary` | 行程调整页 + 本地交互 | 已合并（#9 Closed） |
| #31 | `feature/5-poi-crowd-index` | 候选 POI + 拥挤度 + 批量人流适配 | 已合并（#5 Closed） |
| #55 | `sdd-ch3-ch4-51` | SDD 第 3/4 章 + 2 张图 | 已合并（#51 Closed） |
| #61 | `feature/8-itinerary-view` | 行程结果页 + 详情 API + Leaflet 地图 + 预算 | 已合并（#8 Closed） |
| #62 | `feature/10-save-share-v2` | 保存、分享、ICS、我的行程 | 已合并（#10 Closed） |
| #63 | `docs/c-contribution-20261209` | C 个人贡献说明书 | 已合并 |
| #66 | `feature/64-65-polish` | 地图按天分组 + 保存事务下沉 | 已合并（#64/#65 Closed） |

### 3.2 主要模块

- `backend/app/schemas/condition.py`
- `backend/app/services/condition_service.py`
- `backend/app/api/conditions.py`
- `backend/app/templates/conditions/form.html`
- `backend/app/engine/selector.py`
- `backend/app/engine/crowd.py`
- `backend/app/adapters/traffic.py`
- `backend/app/templates/itinerary/adjust.html`
- `backend/app/api/itineraries.py`（详情 API）
- `backend/app/api/pages.py`（结果页、分享页、我的行程）
- `backend/app/api/share.py`
- `backend/app/services/share_service.py`
- `backend/app/services/export_service.py`
- `backend/app/templates/itinerary/detail.html`
- `backend/app/templates/itinerary/list.html`
- `backend/app/static/vendor/leaflet/`
- `backend/app/static/js/itinerary-map.js`
- `docs/sdd/03-module-design.md`
- `docs/sdd/04-interface-design.md`

### 3.3 验证结果

- #29 分支：66 passed，Ruff 通过
- #30 分支：58 passed，覆盖率 92.15%，Ruff 通过
- #31 分支：77 passed，覆盖率 91.68%，Ruff / Mypy 通过
- #8 分支：`pytest` 全绿，新增 7 个页面/API 测试；PR CI 5 项全绿
- #10 分支：`pytest` **327 passed**，Ruff / format 通过；新增 14 个测试
- #64/#65 分支：`pytest` **329 passed**，Ruff 通过；新增 2 个测试
- #55：文档改动，9 个文件，+470 / -94，已无冲突
- 最终 main `c77898c` 已包含 #64/#65 收尾

---

## 四、评审贡献

本人对他人 PR 提交 **6 条行内评审**，分布在 **3 个不同 PR**，满足课程 B4 的 6 条下限：

| PR | 作者 | 条数 | 主要问题 |
|---|---|---:|---|
| #32 排程引擎 | richkoijx | 2 | `crowd_shifted` 把开门/午休/人流三种顺延混为一谈；`free_slot_hint` 未排除已排活动，可能重复推荐 |
| #33 CI 门禁 | richkoijx | 2 | perf job 在 `working-directory: backend` 下检查 `backend/pyproject.toml`，guard 恒为 false；文档链接越出仓库时 `relative_to` 会抛 `ValueError` |
| #39 评审机制 | encoY3332333 | 2 | C.md 的 Issue 映射错位（#5/#9/#10）；Commit/评审/测试数据过期 |

评审链接：

- [#32 讨论](https://github.com/encoY3332333/transparent-umbrella/pull/32#discussion_r4548095793)
- [#33 讨论](https://github.com/encoY3332333/transparent-umbrella/pull/33#discussion_r4548174898)
- [#39 讨论](https://github.com/encoY3332333/transparent-umbrella/pull/39#discussion_r4577492666)

---

## 五、测试与缺陷

- 新增测试 **62 个**：条件校验 12 个、行程调整 4 个、候选 POI/拥挤度/人流 23 个、结果页 7 个、收藏分享/ICS 14 个、地图按天 1 个、保存事务 1 个。
- 覆盖正常、边界和异常场景：日期边界、预算/人数/标签上限、必去必避冲突、城市无法解析、容量为 0、超载截断、批量降级、锁定后不可移动、撤销/重做、预算联动、分享 token 过期/篡改、分享页脱敏、跨天 ICS、跨天不连线等。
- 未发现需要单独 bugfix PR 的线上缺陷；主要缺陷在开发阶段通过测试和评审修正。

---

## 六、协作与文档贡献

- 参与需求获取：问卷、访谈提纲、竞品对比、原始需求追溯。
- 参与 SRS：功能概述、用例模型、UC-01/UC-02 业务分析、界面原型 S1–S6 交互说明。
- 参与评审机制：对 #39 的 C.md 数据和 Issue 映射提出具体修正意见。
- SDD：负责第 3/4 章，补齐模块设计、接口设计、路由与鉴权矩阵、引擎类图与生成时序图。
- 会议与过程记录：参加 2 次小组会议；第 3/4 次纪要待补。
- **不足**：独立 docs PR 仍偏少；B6 需要再补会议纪要或报告文档提交。

---

## 七、自评与反思

### 7.1 自评依据

| 评分项 | 自评 | 依据 |
|---|---:|---|
| B1 任务认领与闭环 | 5/5 | 7 个 Issue 已关闭；C 名下无 Open Issue |
| B2 代码贡献质量 | 5/5 | 约 28 个 feature commit、7 个 merged PR、62 个测试 |
| B3 PR 规范 | 5/5 | 每个 PR 均有 `Closes/Part of`、变更说明、测试说明 |
| B4 Code Review | 5/5 | 6 条有效评审，3 个不同 PR，均含问题/原因/建议 |
| B5 测试与缺陷 | 3/3 | 62 个有效测试用例，超过 5 条下限 |
| B6 协作与文档 | 4/5 | 需求问卷、SRS、SDD、贡献说明书有贡献；会议纪要仍缺 2 次 |
| B7 贡献说明书与答辩 | 4/5 | 本说明书已更新；答辩待现场确认 |

### 7.2 不足

1. 早期把精力放在功能实现上，没有及时推动 PR 合并；功能完成后才集中收口。
2. #9 先做了页面，真实接口依赖 #8，导致 Issue 不能提前闭环；后续应先确认依赖再排期。
3. #10 的二维码没有接入，分享面板先交付复制链接与 ICS 导出。
4. 第 3/4 次会议纪要还没有补，B6 仍有缺口。

### 7.3 下一步

1. 补第 3/4 次会议纪要，放入 `docs/meetings/`。
2. 配合 A 完成第2次报告 docx 与 SDD 附件的最终核对。
3. 准备答辩中前端、地图、预算、分享链路的演示。
4. 如果时间允许，再补 #10 的二维码。

---

## 八、真实性声明

本人声明以上信息真实，所有链接均可核查。数据与 GitHub 记录不一致之处，以仓库实际记录为准；未完成项已如实标注，不冒领他人工作。

签名：________________　日期：________________
