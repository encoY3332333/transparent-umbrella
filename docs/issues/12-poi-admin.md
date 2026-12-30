# [Feature] POI 与活动数据维护

## 背景 / Background

排程质量的上限由数据质量决定。承载量填错、开放时间过期、坐标偏了几百米，都会直接反映成「排出来的行程走不通」。而运营同学不可能改数据库，必须有后台界面。

对应 SRS：3.3.8 · 用例 UC-08

## 需求描述 / Description

后台 POI 列表与编辑表单，支持新增、编辑、停用、批量导入 CSV，并留存变更日志。

## 任务清单 / Tasks

- [ ] 后端：`app/api/admin_poi.py` 提供 `GET/POST/PUT /api/admin/pois`、`PUT /api/admin/pois/{id}/status`
- [ ] 后端：`POIService.validate_poi()`——必填字段、经纬度范围、开放时间格式、价格非负、承载量 ∈ [1, 200000]（BR-21）；字段级格式校验交给 Pydantic schema，跨字段规则放 service
- [ ] 后端：地址与经纬度一致性复核（调 `MapAdapter.geocode()` 比对，偏差 > 1km 时要求二次确认）
- [ ] 后端：批量 CSV 导入，返回失败行号与原因清单，成功的行标注批次号
- [ ] 后端：变更日志（操作人、时间、变更前后 JSON 快照），保留 180 天（BR-22）
- [ ] 后端：停用被行程引用的 POI 时允许操作，但在已有行程中标记「已停业」
- [ ] 页面：`templates/admin/poi.html`——列表（按城市/类别/状态筛选，筛选用 `hx-get` 局部刷新）+ 编辑抽屉 + 批量导入上传区
- [ ] 页面：变更日志查看（时间轴形式）
- [ ] 测试：`tests/services/test_poi_service.py` 覆盖字段校验、坐标偏差告警、批量导入部分失败、停用引用检查

## 验收标准 / Acceptance Criteria

- [ ] AC-1 保存后 2 秒内列表刷新并可查询到新记录
- [ ] AC-2 必填字段缺失时保存被拒绝，并指出具体字段名
- [ ] AC-3 批量导入 500 条记录在 30 秒内完成，并返回成功与失败条数
- [ ] 承载量填 0 或负数时保存被拒绝（BR-21）
- [ ] 经纬度超出合法范围（lat ∉ [-90,90] / lng ∉ [-180,180]）时保存被拒绝
- [ ] 地址与坐标偏差 > 1km 时弹出「坐标可能错误，是否继续」
- [ ] 停用仍被行程引用的 POI 时，该 POI 在已有行程中标为「已停业」，新规划不再选用
- [ ] 每次修改都能在变更日志中查到前后值

## 关联 / Related

- 依赖 #1
- 无阻塞（但 #5 使用其数据）

## 元信息

- 预估工作量：8 小时
- Labels：`feature` `frontend` `P2`
- Milestone：`v0.3.0 Pre`
- Assignee：@encoY3332333
- 分支：`feature/12-poi-admin`
- 涉及业务规则：BR-21、BR-22

## 界面参考

SRS 第 5 章 S7 界面说明。

## 实现情况（2026-12-30）

已按当前 seed 数据架构落地后台 POI 维护的最小闭环：

- `GET/POST /api/admin/pois`、`PUT /api/admin/pois/{id}`、
  `PATCH /api/admin/pois/{id}/status`、`GET /api/admin/pois/{id}`；
- `POST /api/admin/pois/import` 批量 CSV 导入，逐行返回失败行号与原因；
- `GET /api/admin/pois/audit` 变更日志（`poi_audit_log`，180 天清理）；
- `/admin/poi` 列表、筛选、编辑、新增、发布/下架、导入、日志页面；
- seed 数据通过 `poi_admin_record` 覆盖层维护，不做 511 条数据搬迁；
  后台新增景点从 `600000` 开始编号；前台候选池会合并覆盖并过滤非 PUBLISHED；
- 测试：`backend/tests/test_admin_poi_api.py`。

以下验收项暂未纳入本轮，答辩需如实说明：

- 地址与经纬度一致性复核（当前没有 MapAdapter / 地址字段，只校验坐标范围）；
- 停用后已有行程中的「已停业」视觉标记（候选池已不再选它）；
- 管理员角色鉴权（沿用现有后台策略接口的演示口径，未接入管理员角色）。
