# 第 3 章 模块设计

> 负责人：C（铁昳萱）｜骨架由 A 搭建，已把能直接从代码读到的内容预填，`⬜` 标记处需补齐。
> 写作要求：每个模块写"职责 → 对外接口（类/函数签名）→ 协作关系 → 异常路径"；图必须标注源文件路径。
>
> 标注口径：✅ 已实现并有用例 · ◐ 部分实现（含 mock 或降级） · ○ 仅设计。
> 本文所有类名/函数名/路径取自 `backend/app/`（基线 `main@9c4c274` + PR #54 的 `api/auth.py`、`api/tourist.py`）。

## 3.0 本章结构

| 小节 | 模块 | 预填状态 |
|---|---|---|
| 3.1 | 认证与偏好（`services/auth_service.py`、`api/auth.py`、`api/tourist.py`） | ✅ 已预填 |
| 3.2 | 条件校验（`services/condition_service.py`） | ✅ 已预填 |
| 3.3 | 生成编排（`services/plan_service.py`、`engine_bridge.py`） | ✅ 已补：时序图 + 事务边界 + 转换清单 + 降级链 |
| 3.4 | 排程引擎（`engine/*.py`） | ✅ 已补：类图 `class-engine.puml` + 评分公式 |
| 3.5 | 行程调整（`adjust_service`，规划中） | ✅ 已补：设计说明 + 现状差异（`○`） |
| 3.6 | 保存与分享（规划中） | ✅ 已补（`○`） |
| 3.7 | 反馈（规划中） | ✅ 已补（`○`） |
| 3.8 | POI 维护（规划中，现有只读仓储） | ✅ 已补（`○`） |
| 3.9 | 策略参数（`services/strategy_service.py`） | ✅ 已补：版本事务 + 缓存点 + 允差 |
| 3.10 | 页面渲染（`api/pages.py`） | ✅ 已补：逐页数据来源（含 mock 标注） |

## 3.1 认证与偏好模块（UC-01）

**职责**：把"手机号 + 验证码"换成可跨请求识别的登录态，并提供偏好档案的读写。

**对外接口**

| 符号 | 位置 | 签名要点 | 说明 |
|---|---|---|---|
| `request_code` | `services/auth_service.py` | `(session, settings, phone, *, now=None) -> (expires_in, debug_code)` | 60s 频控，超频抛 `SMS_SEND_TOO_FREQUENT` |
| `verify_code` | 同上 | `(phone, code, *, now=None) -> None` | 过期抛 `SMS_CODE_EXPIRED`，错误抛 `SMS_CODE_INVALID`，成功即作废 |
| `login` | 同上 | `(session, settings, phone, code, *, now=None) -> Tourist` | 首次登录即注册；连续失败达 `login_max_attempts` 后锁定 |
| `save_preferences` | 同上 | `(session, tourist, *, tags, party_type, pace, budget_level, now=None) -> Tourist` | 标签去空去重保序，上限 6 |
| `create_access_token` / `tourist_id_from_token` | `core/security.py` | `(tourist_id, settings) -> (token, expires_in)` / `(token, settings) -> int` | JWT；`exp` 自行校验（pyjwt 2.9–3.0 不支持 `now` 参数） |
| `get_optional_tourist` / `get_current_tourist` | `core/deps.py` | FastAPI 依赖 | Cookie 优先，其次 `Authorization: Bearer`；无效 token 一律当未登录 |

**协作关系（登录时序）**

```
浏览器 → POST /api/auth/sms-code → auth_service.request_code → 内存码表（phone → code, ttl=300s）
浏览器 → POST /api/auth/login    → auth_service.login
                                    ├ verify_code（一次性作废）
                                    ├ 失败计数 → 达上限锁定 login_lock_minutes
                                    ├ get_or_create Tourist
                                    └ 返回 Tourist → api/auth.py 写 HttpOnly Cookie
浏览器 → GET /api/auth/me        → get_optional_tourist（Cookie → JWT → Tourist）
```

**异常路径**

| 场景 | 错误码 | HTTP | 前端行为 |
|---|---|---|---|
| 60 秒内重复请求验证码 | `SMS_SEND_TOO_FREQUENT` | 400 | 按钮倒计时禁用 |
| 验证码过期 | `SMS_CODE_EXPIRED` | 400 | 提示重新获取 |
| 验证码错误 | `SMS_CODE_INVALID` | 400 | 提示重试，计入失败次数 |
| 失败次数超限 | `RATE_LIMITED` | 429 | 提示锁定分钟数 |
| 未登录访问偏好写入 | `UNAUTHORIZED` | 401 | 跳转登录 |
| 标签超 6 个 | `CONDITION_TOO_MANY_TAGS` | 400 | 高亮多选控件 |

**设计说明（答辩可能追问）**

- 验证码**不落库**：它是一次性短时效凭证，落库只多一处敏感数据；接真实短信网关时只替换 `_send_sms()`。
- `debugCode` 仅非生产环境返回，生产环境恒为 `null`——否则等于把验证码印在响应里。
- 响应中的手机号脱敏为 `138****8000`，明文只存服务端。

## 3.2 条件校验模块（UC-02）

| 符号 | 位置 | 说明 |
|---|---|---|
| `validate_condition` | `services/condition_service.py` | 跨字段业务规则：天数 1–15、预算 500–200000、人数 1–20、必去/必避冲突、城市可解析 |
| `_lookup_city` | 同上 | 城市名 → 坐标；无法解析抛 `CONDITION_CITY_UNRESOLVED` |
| `_fail` | 同上 | 统一抛 `BusinessError` 并携带 `FieldError` 列表 |

**协作关系**：Pydantic 只拦类型（`TravelConditionIn`），业务规则在 service 拦。这样同一个规则在页面表单与 API 两侧的行为一致，且错误码统一。

## 3.3 生成编排模块（UC-03）

**职责**：把"条件对象"变成"落库的行程"。它自己不算分、不装箱，只负责取数、装配上下文、调引擎、落库、汇总降级信息。

**对外接口**

| 符号 | 位置 | 签名要点 |
|---|---|---|
| `PlanService.generate` | `services/plan_service.py` | `(requirement, context) -> GenerationResult`；`GenerationResult` 含 `plans`/`duration_ms`/`degraded` |
| `PlanService._persist` | 同上 | 把 `PlanDraft` 写成 `Itinerary` / `ItineraryDay` / `Activity` |
| `ctx_pois` | 同上 | 从 `PlanContext.pois` 取 POI 池；空池直接让 `CandidateSelector` 抛 `InsufficientPoiData` |
| `StrategyEnginePacker.plan` | `services/engine_bridge.py` | 实现 `PlanPacker` 协议，内部构造 `StrategyEngine` |
| `_build_request` / `_to_engine_weights` / `_to_draft` | 同上 | ORM ↔ 纯 dataclass 的三处转换 |

**时序图**

![生成编排时序](../diagrams/png/seq-plan-generate.png)

源文件：`docs/diagrams/seq-plan-generate.puml`（渲染：`python scripts/render-diagrams.py`）。
要点：`session.begin()` **只出现一次**，在落库段（`services/plan_service.py:153`）：

```python
with session.begin():        # 中途任何异常自动 rollback
    ...                      # add Itinerary / Day / Activity + flush
```

**事务边界说明（必须如实写）**

| 阶段 | 是否在事务内 | 后果 |
|---|---|---|
| 取 POI、调引擎、装箱 | ❌ 事务外 | 外部调用（一旦接入）已发生即不可撤销 |
| 落库（`_persist`） | ✅ 单个 `with session.begin()` | 落库失败整体回滚，不会留下半个行程 |
| 汇总 `degraded` | ❌ 事务外 | 仅进响应与 `degraded_json` 列，不参与回滚判定 |

**`engine_bridge` 的转换清单**（2026-12-30 由 B 复核修正，逐条对照 `backend/app/services/engine_bridge.py` 与 `backend/app/services/plan_service.py`）

| 方向 | 源 | 目标 | 实现位置 | 说明 |
|---|---|---|---|---|
| 入 | `Requirement` + `PlanContext` | `PlanRequest`（含 `TouristProfile`） | `engine_bridge.py::_build_request()` | `start_date` / `days` / `tourist(preference_tags, budget 总预算)` / `weather_by_day` / `travel_minutes` / `party_size`；**`city` 不进 `PlanRequest`**，只由 `_title()` 用于方案标题 |
| 入 | `PlanContext.strategy_weights` | `Weights` | `_engine_for()` → `_to_engine_weights()` | 键名映射 `preference → pref` 已在 `strategy_service.py::StrategyParams.engine_weights()` 完成，此处只做等比归一化后构造 `Weights`；`None`/空时回退启动时的默认权重 |
| 入 | `candidates: list[Candidate]`（编排层入参） | `by_id: dict[int, Poi]` | `engine_bridge.py::plan()` | 从 `c.poi.id` 反查，查不到的活动丢弃并记日志，不塞假 POI。**不存在 `PlanContext.pois → list[Poi]` 这一步**；`PlanContext` 实际被用到的是 `weather_by_day` / `travel_matrix` / `strategy_weights` |
| 出 | `StrategyEngine` 的 `PlanResult` | `list[PlanDraft]`（`ActivityDraft` + `Reason`） | `_to_draft()` / `_to_reasons()` | `time → 当日分钟数`（`_to_minute()`）、纯文本理由 → `Reason(text, basis="")`，不臆造规则编号 |
| 落库 | `PlanDraft` / `ActivityDraft` | `Itinerary` / `ItineraryDay` / `Activity` | **`plan_service.py::_persist()`，不在 `engine_bridge.py`** | 标题、推荐理由、活动起止时间、费用、`crowd_index` / `long_transfer` 等；当前 `Activity` 无 `isEstimated` 字段 |

> 复核结论（B，2026-12-30）：原清单 4 行里，`PlanContext.pois → list[Poi]` 在代码中不存在；
> `preference → pref` 的键名映射发生在 `strategy_service.py` 而非本模块；
> `PlanDraft → ORM` 属 `plan_service._persist()` 而非 `engine_bridge.py`；`city` 只用于标题。
> 已按实现修正并补上实现位置，测试见 `backend/tests/services/test_engine_bridge.py`。

**`call_budget` 的扣减位置（现状差异，务必保留这段）**

- 计数在 `adapters/base.py:134-135`：每次外部请求 `call_budget.record()` 后 `call_budget.check()`，超 60 次抛 `EXTERNAL_CALL_LIMIT_EXCEEDED`（BR-10）。
- **但当前生成链路没有调用任何 adapter**：`plan_service.py` / `engine_bridge.py` 均未 import `app.adapters`。也就是说 BR-10 的 60 次上限目前**只有实现、没有触发点**，`PlanContext.degraded_sources` 恒为空元组。
- 因此：本阶段不能说"BR-10 已验证"。等 `traffic.py`（人流）与天气适配器接入生成链路后，才在该路径上产生真实计数与降级项。

**降级链（设计 vs 现状）**

| 步骤 | 失败时写入的降级项 | 现状 |
|---|---|---|
| 人流数据（`adapters/traffic.py`） | `CROWD` | 未接入生成链路 → 不产生 |
| 天气（规划中） | `WEATHER` | 未接入 → 不产生 |
| 通勤矩阵（`engine/travel.py`） | `TRAVEL` | 当前用构造矩阵，无外部失败路径 |
| 写入响应 | `data.degraded[]` + `itinerary.degraded_json` | ✅ 管道已通，只是列表为空 |

## 3.4 排程引擎模块（纯函数层）

> 关键约束：`engine/` 不得 import `models/`、`adapters/`、`sqlalchemy`（`docs/architecture.md` 分层约束第 3 条）。

| 文件 | 主要符号 | 职责 |
|---|---|---|
| `engine/protocols.py` | `Requirement`、`PlanContext`、`ActivityDraft`、`PlanDraft`、`Conflict`、`CandidateSelector`、`PlanPacker`、`FeasibilityChecker` | 三个子模块的接口契约（ADR-002） |
| `engine/selector.py` | `Poi`、`SelectionCriteria`、`Candidate`、`CandidateSelector`、`InsufficientPoiData` | 偏好/必去/必避过滤 + 规模收敛到 [20,300] |
| `engine/scorer.py` | `Weights`、`TouristProfile`、`Scorer`、`ScoreBreakdown` | 五项加权评分（`pref_match` / `weather_fit` / `travel_cost` / `cost_ratio` / `crowd_penalty`） |
| `engine/packer.py` | `Packer`、`DayPlan`、`PlanResult`、`PackError`、`build_reasons` | 按天贪心装箱，预留用餐/休息，产出推荐理由 |
| `engine/crowd.py` | `CrowdIndexCalculator`、`calculate_crowd_index`、`apply_crowd_index` | 历史同期均值 + 节假日系数（ADR-006） |
| `engine/travel.py` | `TravelMatrix`、`build_matrix`、`required_pairs` | 通勤矩阵；只算需要的那几对 |
| `engine/strategy_engine.py` | `StrategyEngine`、`PlanRequest`、`_scope_pool`、`_cheap_pool`、`_pref_pool` | 参数装载与多策略并行产出 |

**类图**

![排程引擎类图](../diagrams/png/class-engine.png)

源文件：`docs/diagrams/class-engine.puml`。图中每个类旁标注了源文件，`FeasibilityChecker` 为虚线（仅 Protocol，无实现，详见 3.5 与第 6 章 ADR-002）。

**评分公式（照 `engine/scorer.py` 文件头逐字抄成数学式）**

$$
\begin{aligned}
Score(p,d) =\ & w_{pref}\cdot PrefMatch(p,tourist) \\
& + w_{weather}\cdot WeatherFit(p,d) \\
& - w_{crowd}\cdot CrowdIndex(p,d) \\
& - w_{travel}\cdot \frac{TravelMinutes(prev,p)}{30} \\
& - w_{cost}\cdot \frac{Price(p)}{Budget}
\end{aligned}
$$

| 项 | 取值与边界 | 实现位置 |
|---|---|---|
| `PrefMatch` | 命中标签数 / 标签总数；**未填偏好时取中性 0.5**（取 0 会惩罚所有 POI，让该项失去区分意义） | `scorer.py::pref_match` |
| `WeatherFit` | 户外 POI 遇恶劣天气按比例扣分（`HOSTILE_WEATHERS`） | `scorer.py::weather_fit` / `is_weather_hostile` |
| `CrowdIndex` | `min(max(crowd_index,0),100)/100`；**数据缺失取 0.5**，不是 0（未知 ≠ 不拥挤） | `scorer.py::crowd_penalty` |
| `TravelMinutes` | 除以 30 归一（30 分钟为一档） | `scorer.py::travel_cost` |
| `Price/Budget` | 截断到 `[0,1]` | `scorer.py::cost_ratio` |
| 权重校验 | 五项和为 1，允差 ±0.01（BR-23） | `config.py::STRATEGY_WEIGHTS_TOLERANCE`、`Weights.__post_init__` |

**多方案与去重**：`StrategyEngine._run_once` 依次用 `_pref_pool`（偏好优先）、`_cheap_pool`（低价优先）、`_scope_pool`（范围优先）三种候选池各跑一次；`_dedupe` 用 `overlap_ratio` 按活动重叠度去重，最终保留 1–3 套。这也是"同一输入不应给出三套几乎一样的方案"的实现方式。

## 3.5 行程调整（UC-05）○

**当前事实**：`adjust_service` **不存在**；调整页 `api/pages.py::adjustment_page` 为 mock 渲染，任意 `itinerary_id` 返回 200，无版本推进、无 404。

**设计（ADR-005 副本调整）**

```
PROPOSED ──(应用操作，副本)──► ADJUSTED ──(用户确认)──► CONFIRMED
      └──────────(每次调整生成新版本，旧版本置 SUPERSEDED)──────────┘
```

| 设计点 | 规则 | 落地位置（计划） |
|---|---|---|
| 状态机 | 代码现有 `ItineraryStatus`：`PROPOSED / ADJUSTED / CONFIRMED`（三态）；`SUPERSEDED` 随本用例引入 | `models/itinerary.py` |
| 版本上限 | 超过 10 个历史版本返回 `ADJUST_VERSION_LIMIT`（BR-14） | `adjust_service` |
| 重算范围 | 只重算受影响活动的相邻两项通勤（BR-15），目标 ≤ 1.5s | `engine/travel.py::required_pairs` 可复用 |
| 404 判定 | 行程不存在 / 不属于当前用户，均 404，不泄露他人行程是否存在 | `api` 层 |
| 并发 | 同一行程并发调整以"最后保存为准"并提示，不做合并 | `adjust_service` |

**为什么现在不做**：依赖 #8 的行程查询接口先落地；否则"调整"无真实对象可调。状态标 `○`，不写成"页面可打开即功能可用"。

## 3.6 保存与分享（UC-06）○

**现状**：`core/security.py` 已有 `sign_share_token` / `verify_share_token`（HMAC-SHA256 + 过期时间），但**没有任何路由使用**；`ItineraryStatus` 里没有 `SAVED`。

| 设计点 | 方案 | 状态 |
|---|---|---|
| 保存 | `POST /api/itineraries/{id}/save`，`PROPOSED → SAVED`，未登录 401（BR-03） | ○ 待 #10 |
| 分享 | `POST /api/itineraries/{id}/share` 生成带签名短链；`GET /api/share/{token}` 只读 | ○ 待 #10 |
| 脱敏 | 分享响应使用独立 `ShareItineraryOut`，不含手机号/真实姓名（BR-17） | ○ 契约已定（`docs/api.md` 7.2） |
| 导出 | `.ics` 日历导出 | ○ 待 #10 |

依赖：`#8`（行程查询） → `#10`（保存与分享）。写作要求：本册只写设计意图，不描述为已实现。

## 3.7 规划反馈（UC-07）○

**现状**：无 `feedback` 表、无 service、无路由。SRS 要求反馈记录关联生成时的 `strategyVersion` 快照（BR-20），用于后续归因分析。

| 设计点 | 方案 | 状态 |
|---|---|---|
| 表 | `feedback(itinerary_id, tourist_id, rating, tags_json, comment, strategy_version, created_at)` | ○ 待 #11 |
| 校验 | 满意度必填 1–5；文字 ≤ 500（BR-19）；标签取固定集合（BR-20） | ○ |
| 幂等 | 同一行程 24h 内重复提交做覆盖更新，不新增记录 | ○ |

## 3.8 POI 维护（UC-08）○

**现状**：只有只读仓储 `services/poi_repository.py`（`read_pois(session, city)`，`max_rows=300`）；**无写接口、无 `poi` 表**，演示数据走 `app/seed/pois.json`。

| 设计点 | 方案 | 状态 |
|---|---|---|
| 表 | `poi(id, name, city, category, lat, lng, open_time, close_time, price, capacity, status)` | ○ 待 UC-08 立项 |
| 状态机 | `DRAFT → PUBLISHED → INACTIVE`，仅 `PUBLISHED` 参与选点 | ○ |
| 写入权限 | 管理员依赖（当前不存在，见 4.4） | ○ |
| 与生成的耦合 | 选点只读；下架不影响已保存行程中的历史引用（活动冗余存了 `poiName`） | ○ |

## 3.9 策略参数模块（UC-09）

**对外接口**

| 符号 | 位置 | 说明 |
|---|---|---|
| `StrategyService.current` | `services/strategy_service.py` | 取当前生效版本；库空时返回 `version=0` 的默认值（与 `Settings` 同源） |
| `StrategyService.publish` | 同上 | 校验权重和 → 新版本 `version+1` → 写库 → 失效缓存；返回 `(params, warnings)` |
| `StrategyService.rollback` | 同上 | **以历史版本参数再发一版**（版本号 +1，`note="回滚自 v{n}"`），不是拨指针 |
| `StrategyService.list_versions` / `get_version` | 同上 | 版本历史倒序 / 指定版本 |
| `normalize_weights` / `validate_weights` / `zero_weight_warnings` | 同上 | 归一化（残差补到最大项，保证精确为 1）、±0.01 允差校验、零权重与兜底开关的二次确认 |
| `invalidate_cache` | 同上 | 写操作后主动失效（60s TTL 之外的即时生效手段） |

**版本发布事务**：`publish()` 内只做"校验 → 计算下一版本号 → 单条 `INSERT` → `flush`"，不跨表更新；`version` 有唯一约束 `uq_strategy_parameter_version`，并发发布时由数据库挡冲突而不是事后去重。`append-only`：永不 `UPDATE` 历史行（BR-24）。

**缓存失效点（共 3 处）**

| 触发 | 位置 | 效果 |
|---|---|---|
| 发布新版本 | `publish()` 末尾 `invalidate_cache()` | 下一次 `current()` 立刻读库 |
| 回滚 | `rollback()` → 内部走 `_insert()` 后失效 | 同上 |
| TTL 到期 | `TTLCache(maxsize=1, ttl=60)` | 兜底：即便漏失效，最多 60s 后一致 |

**权重归一化与允差**：校验允差 **±0.01**（BR-23，`config.py::STRATEGY_WEIGHTS_TOLERANCE`）；归一化按比例缩放后把舍入残差补到最大项，保证结果之和精确为 1。注意 `docs/api.md` 10.2 曾写"误差 < 0.001"，实现以 SRS 与配置为准，已在 api.md 10.5 末尾注明。

## 3.10 页面渲染模块（数据来源必须逐页标注）

> 这是老师第 1 次批阅第 2 条（"把页面可运行等同于业务闭环"）的直接落点：**每页都要写清数据从哪来**。

| 路由 | 模板 | 数据来源 | 状态 |
|---|---|---|---|
| `GET /` | `templates/index.html` | 静态展示 + 配置项（`app_name`/`app_version`） | ✅ 真实 |
| `GET /conditions/new` | `templates/conditions/form.html` | 静态表单，无业务数据 | ✅ 真实 |
| `POST /conditions/validate` | 同上（HTMX 片段） | 调 `condition_service.validate_condition()` | ✅ 真实服务 |
| `GET /itineraries/new` | `templates/itineraries/new.html` | 静态容器；提交后由 `POST /api/itineraries/generate.fragment` 真实生成 | ✅ 真实（HTMX 链路） |
| `GET /itineraries/{id}/adjust` | `templates/itinerary/adjust.html` | **硬编码 mock 行程**（`pages.py:175`），任意 id 返回 200 | ◐ **mock** |
| `GET /admin/strategy` | `templates/admin/strategy.html` | 调 `StrategyService.current()` + `list_versions()` | ✅ 真实服务（**无鉴权**） |

**渲染方式**：Jinja2 服务端渲染 + HTMX 局部刷新 + Alpine.js 管交互状态；前端无构建步骤，`static/vendor/` 内为本地化的 htmx / alpine（演示环境不依赖 CDN）。

## 3.11 本章自检清单

- [x] 每个类/函数都标了源文件路径
- [x] 每个"规划中"模块都标了 `○` 与对应 Issue 编号
- [x] 调整页明确写了"当前数据为 mock"（3.10 表）、结果页写明 HTMX 链路为真实
- [x] 与第 4 章接口清单交叉一致（模块入口均可在 4.2 找到）
- [x] 事务边界与代码一致（`plan_service.py:153` 的单处 `session.begin()`）
- [x] 已由 B 复核（2026-12-30）：`engine_bridge` 转换清单与实现细节一致——核对 `engine_bridge.py` / `plan_service.py` / `strategy_service.py` 后修正了 3.3 的清单（四处不符已逐条注明），结论见 3.3 复核说明
