# 第 7 章 横切设计

> 负责人：B（刘婕）｜骨架由 A 搭建，正文由 B 按 `core/`、`adapters/`、`services/`、`templates/` 真实代码逐项核对补齐。
> 本章写"跨模块、每个用例都会碰到"的机制：缓存、外部调用配额、事务、异常、日志、安全、并发。凡有 `○` 标注均为"设计如此但当前未实现"，如实记录，不把设计态写成已实现。

## 7.1 配置管理

| 机制 | 实现 | 约束 |
|---|---|---|
| 唯一入口 | `backend/app/core/config.py::Settings`（pydantic-settings 读 `.env`） | `.env.example` 的每一项与 `Settings` 字段一一对应，多一项少一项都不行 |
| 环境区分 | `app_env ∈ {dev, test, ci, prod}` + `is_production` 计算属性 | 生产环境才加 `Secure` Cookie、才隐藏 `debugCode` |
| 校验 | `model_validator` 校验五项权重和 = 1（允差 ±0.01） | 启动即失败，不把错误配置带进运行期 |
| 测试隔离 | `get_settings.cache_clear()` + `reset_engine_cache()` | 每个用例独立，避免 `.env` 渗进断言 |

## 7.2 数据库与事务

| 主题 | 设计 |
|---|---|
| 引擎构建 | `core/db.py::build_engine` 按 URL 前缀决定参数；SQLite 内存库强制 `StaticPool`（否则每个连接一个库） |
| 会话 | `expire_on_commit=False`，避免 service 提交后读属性触发 `DetachedInstanceError` |
| 事务边界 | **只在 `services/` 开事务**；`api/` 与 `engine/` 不得开（`docs/architecture.md` 分层约束第 2 条） |
| 失败回滚 | 外部调用已发生但落库失败时，不回滚外部副作用（不可撤销），通过日志与 `traceId` 关联排查 |

**现状核对：两种事务写法并存。** 分层约束的原文是"`session.begin()` 只允许出现在 `services/`"，但代码实际是"提交式事务"与"上下文事务"两种写法混用：

| 写法 | 真实出现位置 | 代码片段 | 语义 |
|---|---|---|---|
| 提交式 `session.commit()` | `services/auth_service.py::login`、`save_preferences`（约第 187 / 223 行）；#65 后的 `services/share_service.py::ShareService.save` | `tourist.last_login_at = current; session.commit()` | 修改 ORM 对象后显式提交；`flush()` 先拿到主键（如新建 tourist），再 `commit()`。行号会随代码增改漂移，以函数名定位为准 |
| 上下文 `with session.begin():` | `services/plan_service.py::PlanService.generate` | 在 `with` 块内完成"落 itinerary + day + activity"，出块自动提交、异常自动回滚 | 事务边界由 `with` 显式框定，最适合"多表原子写入" |

两者都满足"事务只在 `services/`"的核心约束——`api/` 只调 service、`engine/` 不碰 session。**取舍**：单对象字段更新用 `commit()` 更直接；多表原子写入（一次生成落 3 张表）用 `with session.begin()` 才能保证要么全落要么全不落。分层约束应理解为"事务只能在 service 层发起"，而非"必须字面写 `session.begin()`"——否则会误判 `auth_service` 违规。

> ⚠️ 文档一致性提示：`architecture.md` 分层约束第 2 条字面写 "`session.begin()` 只允许出现在 `services/`"，容易被读成"禁止 `commit()`"。本次核对确认 `auth_service` 的 `commit()` 是符合分层的，建议该条改为"事务的开启/提交只允许出现在 `services/`"。

## 7.3 外部调用配额与降级

| 机制 | 实现位置 | 说明 |
|---|---|---|
| 配额 | `adapters/call_budget.py`（`record` / `check` / `budget` 上下文管理器） | 单次规划 ≤ `EXTERNAL_CALL_LIMIT = 60`（BR-10）；超限抛 `ExternalCallLimitExceeded`（`EXTERNAL_CALL_LIMIT_EXCEEDED`，HTTP 503） |
| 上限可变 | `_active_limit: ContextVar[int]` + `budget(limit=...)` 上下文管理器 | 测试里传 `limit=1` 能真触发；只改计数不清上限会导致 `check()` 仍按 60 判断的坑已修 |
| 超时 | `Settings.external_connect_timeout`（1.5s）/ `external_read_timeout`（3.0s） | `BaseAdapter` 建 `httpx.Timeout` 时四个维度都设，避免单个外部系统拖垮 P95 |
| 重试 | `Settings.external_max_retries`（2） | 只对幂等 GET 重试 |
| 缓存 | `BaseAdapter` 内置 `cachetools.TTLCache`（`cache_maxsize=512`，`cache_ttl_seconds` 可按适配器覆写） | 人流量等按天缓存；ttl 至少 1 秒 |
| 降级 | `BaseAdapter.degraded` 置位 → `degraded_sources` 汇总 → 响应 `degraded[]` → 页面提示 | **降级必须在界面说出来**，不能悄悄用估算值 |

**降级后用户可见文案（与 `docs/architecture.md` 6.2 节、`templates/partials/plan_result.html` 对齐）。** 页面只有一个统一的降级提示块，数据源名由 `degraded[]` 拼入：

```jinja2
{% if degraded %}
<div class="card notice notice-warn" role="status">
  <strong>部分数据不可用</strong>
  <p class="muted">
    以下数据源本次未取到，结果基于估算：{{ degraded | join("、") }}。
    行程可以使用，但耗时与拥挤度可能与实际有偏差。
  </p>
</div>
{% endif %}
```

| 外部系统 | 适配器 | 触发降级条件 | 降级后的处理 | 用户可见文案 |
|---|---|---|---|---|
| 天气 | `adapters/weather.py` | 未配 Key / 请求失败 / 超时 | 未知天气按中性分 0.5（不惩罚也不奖励） | 统一提示块列出"天气"，附"耗时与拥挤度可能与实际有偏差" |
| 地图 | `adapters/map.py` | 同上 | 通勤矩阵退化为按直线距离估算 | 统一提示块列出"地图" |
| 人流 | `adapters/traffic.py` | 未配 Key / 请求失败 → `degraded=True`，返回空 dict | 拥挤度标 UNKNOWN，`activity.crowd_index=NULL` | 统一提示块列出"人流" |
| 活动 | `adapters/event.py` | 未配 Key / 请求失败 | 活动类 POI 用 seed 静态数据 | 统一提示块列出"活动" |
| 票务 | `adapters/ticket.py` | 未配 Key / 请求失败 | 门票价格视为"待确认"，#7 预算层标注 | 统一提示块列出"票务" |
| 酒店 | `adapters/hotel.py` | 未配 Key / 请求失败 | 住宿费用按预算档估算 | 统一提示块列出"酒店" |
| 认证 | `adapters/auth.py` | 未配 Key / 请求失败 | 三级降级：缓存 → 本地校验 → 放行并记日志 | 认证失败单独走 `SMS_*` 错误码，不进 `degraded[]` |

> 当前仓库已落地的适配器是 `base.py`、`call_budget.py`、`traffic.py`（其余 5 个以 `adapters/__init__.py` 的清单与 `architecture.md` 模块图为设计占位）。表格按设计口径列出 7 个系统的降级契约，其中"人流"的降级行为已在 `traffic.py` 真实实现。

## 7.4 异常与错误码

| 层 | 责任 | 落点 |
|---|---|---|
| Pydantic | 拦类型与格式 | 返回 `PARAM_INVALID` + `details[]` |
| service | 拦业务规则，抛 `BusinessError(code)` | 状态码由 `ERROR_SPECS` 决定，service 不改状态码 |
| handlers | 统一转响应体，附 `traceId` | 业务异常 / 校验异常 / HTTP 异常 / 兜底 `Exception` → 500 |
| 前端 | 按 `code` 分支，不按 message 文本分支 | message 是给人看的，`code` 才是契约 |

**兜底规则**：未捕获异常一律 500 + `INTERNAL_ERROR`，响应体里**不返回堆栈**，堆栈只进日志。

典型错误码与状态码映射（`core/errors.py::ERROR_SPECS`）：

| code | HTTP | message |
|---|---|---|
| `PARAM_INVALID` | 400 | 参数校验失败 |
| `SMS_CODE_INVALID` / `SMS_CODE_EXPIRED` | 400 | 验证码错误 / 已过期，请重新获取 |
| `EXTERNAL_CALL_LIMIT_EXCEEDED` | 503 | 外部接口调用次数超限，请稍后重试 |
| `INTERNAL_ERROR` | 500 | 服务端异常，请稍后重试 |

`BusinessError` 构造时只传 `code` 与 `details`，状态码由 `ERROR_SPECS[self.code].status` 统一决定——service 层不写死 400/503，保证前后端契约只有一处真源。

## 7.5 日志与追踪

| 项 | 设计 |
|---|---|
| 格式 | `%(asctime)s %(levelname)-7s [%(trace_id)s] %(name)s: %(message)s`，含 `trace_id`、级别、模块名 |
| 中间件 | `core/logging.py::TraceIdMiddleware`，请求入口优先复用上游 `X-Request-Id`，没有就 `new_trace_id()`（12 位十六进制） |
| 响应回传 | 中间件在响应头写 `X-Trace-Id`；错误响应体也附 `traceId` |
| 敏感信息 | 手机号在日志里只打后 4 位；验证码**永不落日志**；`.env` 不打印 |
| 级别 | `log_level` 由配置控制，CI 用 `WARNING` 减少噪音 |

**真实日志样例（脱敏后）**，展示 `traceId` 如何从响应追到日志：

```
# ① 客户端收到 500，响应头 X-Trace-Id: 9f3c1a7b2e40
#    响应体 {"code":"INTERNAL_ERROR","message":"服务端异常，请稍后重试","traceId":"9f3c1a7b2e40"}

# ② 凭 9f3c1a7b2e40 在日志里一次 grep 定位整条链路：
2026-11-16 22:41:03 INFO     [9f3c1a7b2e40] app.main: request POST /api/itineraries/generate
2026-11-16 22:41:03 INFO     [9f3c1a7b2e40] app.services.plan_service: select 132 candidates for city=西安
2026-11-16 22:41:04 WARNING  [9f3c1a7b2e40] app.adapters.traffic: traffic 降级：未配置 Key
2026-11-16 22:41:04 ERROR    [9f3c1a7b2e40] app.core.handlers: unhandled exception
Traceback (most recent call last):
  ...（堆栈只进日志，不进响应体）
```

`_TraceIdFilter` 把 `ContextVar` 里的 `trace_id` 注入每条日志记录；`ContextVar` 保证异步并发下每个请求拿到的都是自己的号，`finally` 里 `reset(token)` 避免串号。

## 7.6 安全

| 面 | 措施 | 证据 |
|---|---|---|
| 认证 | JWT + HttpOnly Cookie（ADR-001） | `core/security.py`、`api/auth.py` |
| 分享 | HMAC-SHA256 签名，含过期时间与行程 id，防遍历（BR-17） | `core/security.py::sign_share_token` |
| 输入 | Pydantic 类型校验 + service 业务校验双层 | `schemas/`、`services/` |
| 模板 | Jinja2 自动转义；用户内容禁止 `\|safe` | Code Review 检查项 |
| 密钥 | 全部走环境变量，`.env` 永久忽略；CI 扫描硬编码（`lint-repo` job，排除 `docs/`、`*.md`、`*.yml`、测试固件） | `.gitignore`、CI |
| 隐私 | 响应手机号脱敏；分享响应不携带账号字段 | `schemas/tourist.py::mask_phone` |

**管理员鉴权现状（○ 未实现，标注风险）：**

`api/admin_strategy.py` 当前**没有任何 admin 鉴权依赖**——路由只注入 `DbDep` 与 `SettingsDep`，`created_by` 取配置里的 `ADMIN_INIT_USERNAME` 而非登录用户。文件头部注释明确写着"鉴权暂缺……等 #2 合并后在本文件加一个 `Depends(require_admin)` 即可"。

| 接口 | 当前鉴权 | 风险 |
|---|---|---|
| `GET /api/admin/strategies/current` | ○ 无 | 任何人可查看当前策略（信息泄露，低危） |
| `GET /api/admin/strategies` | ○ 无 | 任何人可看版本历史（低危） |
| `POST /api/admin/strategies` | ○ 无 | **任何人可发布新策略、改推荐权重**（高危；影响所有用户的行程排序） |
| `POST /api/admin/strategies/normalize` | ○ 无 | 低危（纯计算） |

> 风险提示：演示环境中这些接口暴露在 `0.0.0.0:8000`，`ADMIN_INIT_PASSWORD` 是占位口令。**上线前必须补 `Depends(require_admin)`**，否则 POST 发布接口可被匿名调用篡改推荐策略。这是已知技术债，不属于本次交付的实现范围，但必须在此如实标注，不能写成"已鉴权"。同理，策略发布时写入的审计记录，其 `created_by` 取自 `ADMIN_INIT_USERNAME` 配置而非登录态——**因此审计日志的 `created_by` 不是真实操作人**，补上鉴权依赖后才具备追溯意义。

## 7.7 并发与性能手段

| 手段 | 目的 |
|---|---|
| 业务无状态 + 连接池 | 业务接口本身无状态，但验证码 / 登录失败计数在 `auth_service` 进程内；Docker 固定 `--workers 1`，横向扩展前须先把状态挪到共享存储 |
| 外部调用批量 + TTL 缓存 | 把 8–12 次/规划压到 `EXTERNAL_CALL_LIMIT=60` 以内 |
| 贪心算法替代 ILP | 求解时间可控（ADR-003） |
| 只重算相邻两项 | 调序 ≤ 1.5s（BR-15，○ 待实现） |
| 服务端渲染直出 | 首屏 ≤ 3s，无 JS 打包等待 |
| `ContextVar` 隔离 | 调用配额、traceId 按请求上下文隔离，`asyncio.create_task` 自动继承 |

## 7.8 预算估算参数

预算四类费用中只有门票是真实价格（`poi.price`），其余三类按以下常量估算（`app/engine/budget.py` 模块顶部，估算明细标 `estimated=True`，页面显示"预估"）。参数刻意集中在模块顶部，改口径只改一处：

| 常量 | 默认值 | 含义 |
|---|---|---|
| `TRANSIT_COST_PER_HOUR` | 30.0 元/小时 | 交通费 = 相邻活动通勤分钟数 × 该单位成本 |
| `HOTEL_COST_PER_NIGHT` | 300.0 元/晚/人 | 住宿费 = (`days` − 1) 晚 × 该均价 |
| `MEAL_COST_PER_PERSON_DAY` | 120.0 元/人/天 | 餐饮费 = `days` × `party_size` × 该餐标 |
| `ROUND_DIGITS` | 2 | 金额换算最小粒度（元/分钟·人），出口统一 round，保证四类明细之和 = `total` |

约束（BR-11）：不允许"其他费用"兜底分类——无法归类的费用归到其产生的位置（通勤分钟归交通、门票归门票）；取不到价格的门票记 `amount=None` 标"待确认"，计入 `pending` 而非伪装成 0 元。

## 7.9 本章自检清单

- [x] 每条机制都指到具体文件/函数
- [x] 降级文案与页面模板里真实存在的文本一致（统一提示块 + `degraded[]` 拼名）
- [x] 7.2 的事务描述与代码真实写法一致（`commit()` 与 `with session.begin()` 并存，均在 service 层）
- [x] 7.5 贴了真实请求日志样例，说明 `traceId` 追踪路径
- [x] 7.6 管理员鉴权状态如实标注为"○ 未实现"并列风险
