# 第 5 章 数据设计

> 负责人：B（刘婕）｜骨架由 A 搭建，正文由 B 按 `backend/app/models/` 与 `migrations/0001–0004` 逐列核对补齐。
> **红线**：本章的 ER 图与表清单与 `migrations/` 完全一致。SRS 里写了但尚未建表的对象，一律放在"设计值"小节并显式标注，不混进"已实现"清单——第 1 次批阅扣分的第 4 条就是模型图与实现不同步。

## 5.1 已实现表（以迁移为准，共 5 张）

| 表 | 迁移 | 用途 | 关键约束 | 索引 |
|---|---|---|---|---|
| `itinerary` | 0002 + 0004 | 行程主表（一套候选方案） | `batch_id` 关联同批方案；`status ∈ {PROPOSED, ADJUSTED, CONFIRMED}`；`tourist_id` 可空（BR-03） | `batch_id`、`status`、`tourist_id` |
| `itinerary_day` | 0002 | 行程的一天的容器 | `day_index` 从 0 开始；`UQ(itinerary_id, day_index)`；外键 → `itinerary` | `itinerary_id` |
| `itinerary_activity` | 0002 | 一天内的单个活动 | 指向 POI（`poi_id` 无外键）；含起止时间、费用、通勤时长 | `day_id`、`poi_id` |
| `strategy_parameter` | 0003 | 策略参数版本（append-only） | 五权重和 = 1（允差 ±0.01，BR-23）；版本唯一、不可删（BR-24）；`effective_from` 决定当前生效版本 | `version` |
| `tourist` | 0004 | 登录游客 | `phone` 唯一（BR-01）；偏好标签 JSON；`preference_saved_at` 判断是否建档 | `phone`（唯一） |

> 列级明细由模型逐列抄出后人工校对（模型是唯一真源，迁移需与之一致）：
> `backend/app/models/itinerary.py` → `Itinerary` / `ItineraryDay` / `Activity`；
> `backend/app/models/strategy.py` → `StrategyParameter`；`backend/app/models/tourist.py` → `Tourist`。
> 下面三张表的"默认"列指 ORM 层 `mapped_column(default=...)`；数据库迁移里这些列均为 `NOT NULL`，默认值由 ORM 在 `INSERT` 时补上。

### 5.1.1 `itinerary`（行程主表，迁移 0002 + 0004）

| 列名 | 类型 | 可空 | 默认 | 含义 | BR / 出处 |
|---|---|---|---|---|---|
| `id` | INT AI | 否 | — | 主键 | — |
| `batch_id` | VARCHAR(36) | 否 | — | 同一次生成请求的多套方案共享，前端"换一套"据此查同批 | UC-03 |
| `title` | VARCHAR(120) | 否 | — | 方案标题 | — |
| `tourist_id` | INT FK→tourist.id | **是** | NULL | 行程归属；匿名行程为 NULL，删账号 `SET NULL` | BR-03 |
| `status` | VARCHAR(16) | 否 | `PROPOSED` | 行程状态，见 5.3 | UC-05 |
| `city` | VARCHAR(64) | 否 | — | 目标城市 | UC-02 |
| `start_date` | DATE | 否 | — | 行程首日 | UC-02 |
| `days` | INT | 否 | — | 天数（1–15），决定 `itinerary_day` 行数 | UC-02 |
| `party_size` | INT | 否 | `1` | 出行人数 | UC-02 |
| `budget` | FLOAT | 否 | `0.0` | 用户预算（元） | BR-11 |
| `total_cost` | FLOAT | 否 | `0.0` | 方案合计花费（元） | BR-11 |
| `total_minutes` | INT | 否 | `0` | 方案合计时长（分钟） | NFR-P1 |
| `reasons_json` | TEXT | 否 | `[]` | 推荐理由数组（条数不固定，整块展示） | UC-03 |
| `degraded_json` | TEXT | 否 | `[]` | 本次降级的数据源名数组，对应响应 `degraded[]` | 7.3 降级 |
| `created_at` | DATETIME(tz) | 否 | now(UTC) | 创建时间 | — |
| `updated_at` | DATETIME(tz) | 否 | now(UTC) | 更新时间（onupdate） | — |

### 5.1.2 `itinerary_day`（行程日容器，迁移 0002）

| 列名 | 类型 | 可空 | 默认 | 含义 | BR / 出处 |
|---|---|---|---|---|---|
| `id` | INT AI | 否 | — | 主键 | — |
| `itinerary_id` | INT FK→itinerary.id | 否 | — | 所属行程；`ON DELETE CASCADE` | — |
| `day_index` | INT | 否 | — | 第几天，从 0 开始；与 engine 同名字段对齐 | UC-03 |
| `day_date` | DATE | 否 | — | 这一天的实际日期（`start_date + day_index`） | UC-02 |

唯一约束 `uq_itinerary_day_index(itinerary_id, day_index)`：同一行程里 `day_index` 不重复，否则前端按天渲染错位。

### 5.1.3 `itinerary_activity`（活动，迁移 0002）

| 列名 | 类型 | 可空 | 默认 | 含义 | BR / 出处 |
|---|---|---|---|---|---|
| `id` | INT AI | 否 | — | 主键 | — |
| `day_id` | INT FK→itinerary_day.id | 否 | — | 所属天；`ON DELETE CASCADE` | — |
| `poi_id` | INT（**无外键**） | 否 | — | 指向 seed 维护的 POI；允许引用已下架 POI | UC-05 |
| `poi_name` | VARCHAR(120) | 否 | — | POI 名称快照（下架后仍可显示） | — |
| `category` | VARCHAR(32) | 否 | `OTHER` | POI 类别 | — |
| `start_minute` | INT | 否 | — | 当日开始时刻（当日分钟数，0–1439） | UC-03 |
| `end_minute` | INT | 否 | — | 当日结束时刻（可跨零点） | UC-03 |
| `price` | FLOAT | 否 | `0.0` | 门票费用（元）；免费为 0，未知在 #7 场景由预算层单独标"待确认" | BR-11 |
| `travel_minutes` | INT | 否 | `0` | 上一个活动到本活动的通勤分钟数 | BR-15 |
| `crowd_index` | INT | **是** | NULL | 拥挤度快照；外部人流不可用时为 NULL | #5 / 降级 |
| `crowd_shifted` | BOOL | 否 | `false` | 是否已做拥挤避峰调序 | BR-16 |
| `long_transfer` | BOOL | 否 | `false` | 是否为长距离通勤（提示用户） | BR-15 |
| `locked` | BOOL | 否 | `false` | UC-05"锁定必去项"，建表即带上避免后续加迁移 | UC-05 |

> **时间为何存"当日分钟数"而非 `Time`**：排程算法全程在分钟维度加减（见 `engine/packer.py`），存 `Time` 每次读都要再转一次；跨零点活动（夜游 23:00–01:00）用 `Time` 会丢信息。API 出参时再转 `HH:MM`。

### 5.1.4 `strategy_parameter`（策略参数版本，迁移 0003）

| 列名 | 类型 | 可空 | 默认 | 含义 | BR / 出处 |
|---|---|---|---|---|---|
| `id` | INT AI | 否 | — | 主键 | — |
| `version` | INT | 否 | — | 版本号，从 1 自增、永不复用；唯一（`uq_strategy_parameter_version`） | BR-24 |
| `w_pref` | FLOAT | 否 | — | 偏好权重 | BR-23 |
| `w_weather` | FLOAT | 否 | — | 天气权重 | BR-23 |
| `w_crowd` | FLOAT | 否 | — | 拥挤权重 | BR-23 |
| `w_travel` | FLOAT | 否 | — | 通勤权重 | BR-23 |
| `w_cost` | FLOAT | 否 | — | 花费权重 | BR-23 |
| `holiday_factors_json` | TEXT | 否 | `{}` | 节假日人流系数，如 `{"春节":2.2,"工作日":1.0}` | UC-09 |
| `thresholds_json` | TEXT | 否 | `{}` | 单日时长/步行上限/长途阈值/避峰线/迭代次数 | UC-09 |
| `disabled_fallbacks_json` | TEXT | 否 | `[]` | 被关闭的兜底规则，如 `["crowd"]` | UC-09 |
| `note` | VARCHAR(200) | 否 | `""` | 变更说明 / 回滚来源，如"回滚自 v3" | BR-24 |
| `created_by` | VARCHAR(64) | 否 | `admin` | 发布人 | — |
| `effective_from` | DATETIME(tz) | 否 | now(UTC) | 生效时间；"当前生效版本"= 按 `version` 倒序第一条 | UC-09 |
| `created_at` | DATETIME(tz) | 否 | now(UTC) | 创建时间 | — |

> 五项权重对应 API 契约 `WEIGHT_KEYS = ("preference","weather","crowd","travel","cost")`，engine 侧缩写为 `pref`。五处（模型/校验/页面/engine 适配/测试）共用 `models/strategy.py::WEIGHT_KEYS` 与 `ENGINE_WEIGHT_NAMES`，避免写 `w_crowd` 与 `crowd` 混用。
> **一张表同时承担"当前生效"与"历史版本"**：最新版本即当前生效，不另设 `current_version` 指针（指针与数据两张表不同步是这类配置最经典的 bug）。表是 append-only——改参数/回滚都插新版本（回滚在 `note` 记来源），因此"回滚过"在版本列表里可见，而不是把指针拨回去装作没发生。

### 5.1.5 `tourist`（登录游客，迁移 0004）

| 列名 | 类型 | 可空 | 默认 | 含义 | BR / 出处 |
|---|---|---|---|---|---|
| `id` | INT AI | 否 | — | 主键 | — |
| `phone` | VARCHAR(20) | 否 | — | 手机号，登录唯一标识；唯一约束 `uq_tourist_phone` | BR-01 |
| `nickname` | VARCHAR(40) | 否 | `游客` | 昵称 | — |
| `preference_tags_json` | TEXT | 否 | `[]` | 偏好标签数组（最多 6 个，`MAX_PREFERENCE_TAGS=6`） | UC-02 |
| `party_type` | VARCHAR(16) | 否 | `SOLO` | 出行类型 | UC-02 |
| `pace` | VARCHAR(16) | 否 | `MODERATE` | 节奏 | UC-02 |
| `budget_level` | VARCHAR(16) | 否 | `COMFORT` | 预算档 | UC-02 |
| `preference_saved_at` | DATETIME(tz) | **是** | NULL | 首次建档时间；非 NULL 即"已建档"（`has_preference`） | UC-01 |
| `last_login_at` | DATETIME(tz) | **是** | NULL | 最近登录时间 | — |
| `created_at` | DATETIME(tz) | 否 | now(UTC) | 创建时间 | — |
| `updated_at` | DATETIME(tz) | 否 | now(UTC) | 更新时间（onupdate） | — |

> **为何用 `preference_saved_at` 而非 `updated_at` 判断建档**：登录本身也会刷 `updated_at`，用它会让"只登录没建档"的用户被误判为已建档，从而不弹偏好浮层。
> 验证码不落库——它是短时效凭证，只活在进程内的 `auth_service` 里。

## 5.2 ER 图

由 `backend/app/models/` + `migrations/0001–0004` 逐列生成，源码 `docs/diagrams/er.puml`，成品图 `docs/diagrams/png/er.png`（渲染脚本 `scripts/render-diagrams.py` 已登记）。

![实体关系图](../diagrams/png/er.png)

关系基数：

```
tourist          ||--o{  itinerary          0..*（tourist_id 可空 = 匿名行程, BR-03）
itinerary        ||--|{  itinerary_day      1..15（days）
itinerary_day    ||--|{  itinerary_activity 1..*
strategy_parameter                           独立表，与其余表无外键
```

实体名与表名一致，每张表标注迁移编号；**只画已建表**——`poi` / `feedback` / `travel_condition` / `crowd_index` / `preference` 均未建表，不出现在图中（见 5.4）。

## 5.3 状态机（与代码常量对齐）

代码 `models/itinerary.py::ItineraryStatus` 只定义三态常量，不用 `enum.Enum`（避免迁移产生 MySQL ENUM 类型，加值要 `ALTER TABLE`）：

```
PROPOSED ──(用户调整)──► ADJUSTED ──(用户保存)──► CONFIRMED
```

SRS 状态图写了六态。差异如下：

| 状态 | 代码已支持 | SRS 设计 | 落到哪个字段 | 触发点（接口） | 现状说明 |
|---|---|---|---|---|---|
| `PROPOSED` | ✅ | ✅ | `status` | `POST /api/itineraries/generate`（#4） | 生成即写入 |
| `ADJUSTED` | ✅（常量已定义） | ✅ | `status` | 调整接口（UC-05 / #9） | 常量预留，推进逻辑随 #9 合入 |
| `CONFIRMED` | ✅（常量已定义） | ✅ | `status` | 保存接口（UC-05 / #9） | 常量预留，推进逻辑随 #9 合入 |
| `SUPERSEDED` | ❌ | ✅ | `version` + `status` | 方案重新生成时 | **旧版本标记，仍未落地**：#8（行程结果页）已合并，但未引入 `version` 列，模型与迁移均无此字段；属设计态，待后续 Issue |
| `SHARED` | ❌ | ✅ | 分享令牌（HMAC） | `GET /api/share/{token}`（BR-17） | 不落 `status`，用签名令牌表达"分享态" |
| `EXPIRED` | ❌ | ✅ | `status` 或计算属性 | 分享令牌过期 / 定时 | 令牌含过期时间，过期由校验判定，非落库状态 |

**结论**：代码层"已实现"的是 `PROPOSED → ADJUSTED → CONFIRMED` 三态；`SUPERSEDED`（#8）、`SHARED`（分享令牌）、`EXPIRED`（令牌过期）是设计态。**当前不把 `SUPERSEDED` 等写进 `ItineraryStatus.ALL`**，否则接口会把未实现的态当成合法值接收。

## 5.4 设计值表（尚未建表，禁止标为已实现）

| 表 | SRS 出处 | 现状 | 为什么现在不建 | 什么条件下才建 | 计划 Issue |
|---|---|---|---|---|---|
| `preference` | SRS 附录 A | ❌ 未建（并入 `tourist` 四列 + `preference_tags_json`） | 偏好字段少（标签 + 三件套），拆表要多一次 join；整块读写不做查询条件 | 需要"多套偏好档案 / 偏好历史版本"时 | 不需要单独建，SRS 侧同步说明 |
| `travel_condition` | SRS 附录 A | ❌ 未建（条件随请求传入，结果落到 `itinerary` 各列） | 条件是一次性输入，存下来也只用于复现同一次生成；`itinerary` 已存 `city/start_date/days/party_size/budget` | 要支持"条件复用 / 我的搜索历史"时 | 若要复用再建 |
| `poi` | UC-08 | ❌ 未建（`poi_repository` 读 `backend/app/seed/pois.json`） | 演示阶段 POI 是静态种子，无后台增删改；建表要先做管理端 | 需要后台维护 POI（上下架、改价、改营业时间）时 | UC-08 / 后续 Issue |
| `crowd_index` | UC-03 / ADR-006 | ❌ 未建（拥挤度实时计算，快照只存 `activity.crowd_index`） | 历史拥挤度暂无对比需求，落快照已够用 | 要做"历史人流趋势 / 避峰效果回溯"时 | 需要历史对比再落 |
| `feedback` | UC-07 | ❌ 未建 | 反馈功能未实现 | 反馈用例落地时 | #11 |

> `itinerary_activity.poi_id` 故意不设外键：POI 由 seed 维护，允许行程引用已下架 POI——下架后行程仍可查看，只是不能再调整到它（#9 校验时再查状态）。这也是 `poi` 表未建时 `poi_id` 仍能存在的原因。

## 5.5 迁移策略

| 约定 | 内容 |
|---|---|
| 版本链 | `0001 baseline → 0002 itinerary → 0003 strategy → 0004 tourist`（含 `itinerary.tourist_id`） |
| 手写 vs autogenerate | 新表手写 `create_table`；加列/加约束一律走 `op.batch_alter_table`（SQLite 不支持 ALTER 约束）；手写迁移在 SQLite/MySQL 两个方言上都对 |
| 往返验证 | 每次迁移都 `upgrade → downgrade → upgrade` 往返一次（0004 已验证） |
| 命名约定 | `base.py` 的 `MetaData(naming_convention=...)` 统一约束命名（`pk_` / `fk_` / `ix_` / `uq_`），避免 SQLite 匿名约束无法 drop |
| 时区 | 所有时间列用 `DateTime(timezone=True)` + `datetime.now(UTC)`，拒绝 naive 时间入库（否则 MySQL 读出来差 8 小时） |
| 删除顺序 | downgrade 先删子表再删父表（MySQL 外键会挡住删父表） |

## 5.6 本章自检清单

- [x] 表清单与 `migrations/0002–0004` 逐张对齐，数量一致（5 张）
- [x] 5 张表均有列级数据字典（列名/类型/可空/默认/含义/BR）
- [x] ER 图由模型/迁移生成，不含未建表；`.puml` 与 `.png` 均已入库
- [x] 状态机与 `ItineraryStatus` 常量一致，三态/六态差异有说明
- [x] 每张设计值表都有"为什么不建"与"何时建"
- [x] 迁移版本链、命名约定、时区策略有据可查
