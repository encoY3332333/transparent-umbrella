# 第 4 章 接口设计

> 负责人：C（铁昳萱）｜骨架由 A 搭建。**本章不重抄 `docs/api.md`**，只写"设计层面的约定 + 与代码的对应关系 + 差异说明"，字段级契约一律指向 `docs/api.md` 对应小节。

## 4.1 通用约定

| 约定 | 内容 | 实现位置 |
|---|---|---|
| 成功响应 | `{code:"OK", message:"success", data}` | `schemas/common.py::ApiResponse` |
| 失败响应 | `{code, message, details[], traceId}` | `core/handlers.py` |
| 错误码 | 集中在 `ErrorCode` + `ERROR_SPECS`，状态码也由它决定 | `core/errors.py` |
| 参数校验失败 | 统一 `PARAM_INVALID`（400），字段级明细进 `details[]` | `core/handlers.py::handle_validation_error` |
| 鉴权 | HttpOnly Cookie `access_token`；亦支持 `Authorization: Bearer` | `core/deps.py` |
| 分页 | `page` 从 1 开始，`size` 默认 20 | `schemas/common.py::PageMeta` |
| 追踪 | 每个响应带 `traceId`，与日志一致 | `core/logging.py` |
| HTML 片段 | 页面侧接口 `include_in_schema=False`，返回 HTML；失败返回**可读错误片段**而非 JSON | `api/pages.py`、`api/itineraries.py` |

## 4.2 接口清单（以实际路由为准）

> 共 6 个 API 路由模块 + 1 个页面模块，合计 **21 条路由 = 15 条 JSON + 6 条 HTML**。
> 基线：`main@9c4c274`（9 条 JSON + 6 条 HTML）+ 本 PR 栈上的 #54（`api/auth.py` 4 条、`api/tourist.py` 2 条）；#54 未合入前按源码数只有 15 条，属预期差异。
> 标 `◐` 的接口存在 mock 或降级路径，标 `○` 的仅有契约、无实现。

**JSON 接口（`/api` 前缀，进 OpenAPI）**

| # | 方法 | 路径 | 用例 | 模块 | 鉴权 | 状态 |
|---|---|---|---|---|---|---|
| 1 | POST | `/api/auth/sms-code` | UC-01 | `api/auth.py` | 公开 | ✅ |
| 2 | POST | `/api/auth/login` | UC-01 | `api/auth.py` | 公开 | ✅ 下发 HttpOnly Cookie |
| 3 | POST | `/api/auth/logout` | UC-01 | `api/auth.py` | 可选登录 | ✅ |
| 4 | GET | `/api/auth/me` | UC-01 | `api/auth.py` | 可选登录 | ✅ 未登录返回 `data:null`，不返回 401 |
| 5 | GET | `/api/tourists/me/preference` | UC-01 | `api/tourist.py` | 可选登录 | ✅ 未建档返回 `null` |
| 6 | PUT | `/api/tourists/me/preference` | UC-01 | `api/tourist.py` | **必须登录** | ✅ 未登录 401 |
| 7 | POST | `/api/conditions/validate` | UC-02 | `api/conditions.py` | 公开 | ✅ |
| 8 | POST | `/api/itineraries/generate` | UC-03 | `api/itineraries.py` | 公开 | ✅（外部数据部分未接入，见 4.3-⑥） |
| 9 | POST | `/api/itineraries/generate.fragment` | UC-03 | `api/itineraries.py` | 公开 | ✅ HTMX 片段，`include_in_schema=False` |
| 10 | GET | `/api/health` | — | `api/health.py` | 公开 | ✅ 不查库、不查外部 |
| 11 | GET | `/api/admin/strategies/current` | UC-09 | `api/admin_strategy.py` | **无鉴权**（见 4.3-②） | ✅ |
| 12 | GET | `/api/admin/strategies` | UC-09 | `api/admin_strategy.py` | **无鉴权** | ✅ 版本历史倒序 |
| 13 | POST | `/api/admin/strategies` | UC-09 | `api/admin_strategy.py` | **无鉴权** | ✅ 保存 / 400 / 二次确认三种结局 |
| 14 | POST | `/api/admin/strategies/normalize` | UC-09 | `api/admin_strategy.py` | **无鉴权** | ✅ |
| 15 | POST | `/api/admin/strategies/rollback/{version}` | UC-09 | `api/admin_strategy.py` | **无鉴权** | ✅ **已实现**（原骨架标 ⬜ 待确认，核对结论见下） |

**HTML 页面路由（不进 OpenAPI）**

| # | 方法 | 路径 | 用例 | 模块 | 数据来源 | 状态 |
|---|---|---|---|---|---|---|
| 16 | GET | `/` | — | `api/pages.py` | 静态 + 配置项 | ✅ |
| 17 | GET | `/conditions/new` | UC-02 | `api/pages.py` | 静态表单 | ✅ |
| 18 | POST | `/conditions/validate` | UC-02 | `api/pages.py` | `condition_service`（HTMX 片段） | ✅ |
| 19 | GET | `/itineraries/new` | UC-03 | `api/pages.py` | 静态容器 + HTMX 调 #9 | ✅ |
| 20 | GET | `/itineraries/{itinerary_id}/adjust` | UC-05 | `api/pages.py` | **mock 行程** | ◐ mock |
| 21 | GET | `/admin/strategy` | UC-09 | `api/pages.py` | `strategy_service` | ✅ 无鉴权 |

**与骨架的核对结论**

- 骨架 4.2 数到 **15 条**，原因是：只列了 JSON 接口、且把 `rollback` 标为待确认。逐条核 `router.py` 的 6 个 `include_router` 与各模块装饰器后，实际为 **21 条**（15 JSON + 6 HTML）。
- **`rollback` 已实现**：`api/admin_strategy.py` 中有 5 个装饰器，第 5 个是 `@router.post("/rollback/{version}")`；`StrategyService.rollback` 以"再发一版"实现，`version` 不存在返回 `NOT_FOUND`。骨架 4.2 第 14 行的 `⬜` 可以销掉。
- 骨架第 15 行的路径写成 `/pages/itineraries/{id}/adjust`，源码里**没有 `/pages` 前缀**，已按实际改为 `/itineraries/{id}/adjust`。

## 4.3 与 `docs/api.md` 的差异清单

| # | 项 | `docs/api.md` 写法 | 实际实现 | 处置 |
|---|---|---|---|---|
| ① | 登录响应 | v0.1 在响应体回传 `accessToken` | 只下发 HttpOnly Cookie，响应体无 token | 文档已改 v0.4（ADR-001 复核）；代码为准 |
| ② | 后台鉴权 | 第 9/10 章开头写"以下接口均需管理员权限，非管理员返回 `FORBIDDEN`" | **没有任何鉴权依赖**：`api/admin_strategy.py` 未挂 `Depends`，`created_by` 取配置 `ADMIN_INIT_USERNAME` 兜底 | **未对齐，需处置**：要么补 `Depends(require_admin)`，要么在 api.md 明写"当前版本后台接口仅限演示环境"。不允许沉默（骨架 4.4 的 `⬜` 由此结论销掉：**当前没有** admin 依赖） |
| ③ | 验证码字段 | `smsCode` | `code`（同时兼容 `smsCode`） | 文档已注明两者等价 |
| ④ | 偏好接口路径/字段 | `/api/tourists/me/preference`；四字段 | 一致（`tourist` 表四列 + 建档时间） | 一致 |
| ⑤ | 未建档查询 | `data: null` | 一致（`GET` 与 `me` 都返回 `null`） | 一致 |
| ⑥ | 生成接口的可选参数 | 3.1 声明 `variantCount`（默认 2）、`seed` | **请求体不接收这两个字段**：`schemas/itinerary.py::GenerateRequest` 只有 destCity / startDate / endDate / budget / partySize / originCity / partyType / preferenceTags / mustVisit / avoidPOI，且模型配置 `extra="forbid"` | **已拍板（2026-12-03 评审）**：本期不开放这两个字段、不改 `GenerateRequest`；方案数由引擎决定 1–3 套。`docs/api.md` 3.1 标注为「预留字段，本期不接收」，前端不得传参 |
| ⑦ | 内部片段接口 | 未记录 | `/api/itineraries/generate.fragment` 已存在 | 在 api.md 补一条"内部接口"说明：不属于对外契约，改它不算破坏性变更 |
| ⑧ | 第 5–8 章（调整/保存/分享/反馈/POI） | 契约完整 | **全部未实现**（无 `adjust_service`、`share`、`feedback`、POI 写接口） | 本章按 `○` 记账，见下表 |

**"契约已定、实现待排期"清单**

| api.md 小节 | 能力 | 现状 | Issue |
|---|---|---|---|
| 4.1 / 4.2 / 4.3 | 行程详情、我的行程列表、`.ics` 导出 | 无 | #8 / #10 |
| 5.1 / 5.2 / 5.3 | 调整预览、调整保存、版本历史 | 无（页面为 mock） | #9 |
| 6.1 / 7.1 / 7.2 | 保存、生成分享链接、只读查看分享 | 无（HMAC 签名函数已有） | #10 |
| 8.1 / 8.2 | 提交反馈、反馈标签 | 无 | #11 |
| 9.1 – 9.4 | POI 列表/详情/新增修改/下架 | 无（仅有只读 `poi_repository`） | UC-08 |

## 4.4 接口与鉴权的对应

| 鉴权级别 | 接口 | 依赖 |
|---|---|---|
| 公开 | `auth/sms-code`、`auth/login`、`conditions/validate`、`itineraries/generate(.fragment)`、`health`、页面 GET | 无 |
| 可选登录 | `auth/me`、`auth/logout`、`tourists/me/preference` GET | `get_optional_tourist` |
| 必须登录 | `tourists/me/preference` PUT、将来的保存/分享 | `get_current_tourist` |
| 管理员 | `api/admin/**` | **无（缺口）**：`require_admin` 尚不存在，需随 #2 的角色字段一并引入 |

**风险**：后台 5 个接口当前对任何访问者开放，可改推荐策略权重。演示前必须二选一：补 `require_admin`，或在演示材料中显式声明"后台仅本机访问"。答辩若被问"权限怎么做的"，按本节如实回答现状与计划。

## 4.5 本章自检清单

- [x] 接口清单与各模块 `@router.` 装饰器逐条一致（15 JSON + 6 HTML = 21）
- [x] 每个 `◐` 都写了"哪部分是 mock / 哪部分降级"（#20 为 mock；#8 的外部数据未接入）
- [x] 未实现接口明确标 `○` 并写 Issue 编号
- [x] 不重复抄写字段表，全部指向 `docs/api.md` 小节号
- [x] `rollback` 是否存在、`admin` 是否有鉴权——两个待确认项均已核对并给出结论
- [x] 4.3-⑥（`variantCount` / `seed`）已拍板：**本期不开放**，不改 `GenerateRequest`（`extra="forbid"`），方案数由引擎决定 1–3 套；`docs/api.md` 3.1 同步标注「预留字段，本期不接收」（独立小 PR 跟进）
