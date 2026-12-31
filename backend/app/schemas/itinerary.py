"""行程生成接口的请求/响应模型（Issue #4）。

字段名严格对齐 `docs/api.md` 3.1 节（camelCase 出参）。
**入参校验只做「格式与必填」**：预算区间、天数区间这些业务规则归 UC-02（#3），
本 Issue 不重复实现——否则两处阈值迟早不一致，而且前端从哪个入口进来会得到不同结论。
"""

from __future__ import annotations

from datetime import date

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from pydantic.alias_generators import to_camel

from app.core.errors import BusinessError, ErrorCode, FieldError
from app.engine.party import normalize_party_type


def _camel() -> ConfigDict:
    """统一配置：出参用 camelCase，入参两种写法都收（前端对着 api.md 写 camelCase）。

    故意不接收模型类：在类体里引用 `类名` 会拿到尚未绑定的名字（NameError），
    而写成基类又会让 Pydantic 把配置继承链搞得很难读。
    """
    return ConfigDict(
        alias_generator=to_camel,
        populate_by_name=True,
        str_strip_whitespace=True,
        extra="forbid",
    )


def hhmm(minute: int) -> str:
    """当日分钟数 → `HH:MM`。

    跨零点的活动（夜游 23:00–01:00）`end_minute` 会 ≥ 1440，
    这里按 24 小时取模，避免前端渲染出 `25:30`。
    """
    minute %= 24 * 60
    return f"{minute // 60:02d}:{minute % 60:02d}"


class GenerateRequest(BaseModel):
    """`POST /api/itineraries/generate` 的请求体。

    比 `docs/api.md` 2.1 的出行条件多了 `originCity`——它在生成阶段用不上，
    但用户回看时要知道「从哪出发」，所以允许传、不做校验。
    """

    model_config = _camel()

    dest_city: str = Field(min_length=1, max_length=64, description="目的地城市")
    start_date: date
    end_date: date
    budget: float = Field(gt=0, description="总预算（元）")
    party_size: int = Field(default=1, ge=1, le=20)

    origin_city: str | None = Field(default=None, max_length=64)
    # 出行团型：条件页传 `FAMILY` 这样的枚举，老表单/老数据可能传「亲子」。
    # 统一在这里归一成枚举，引擎侧只按枚举判断亲子降档，不再各自比较中文。
    party_type: str | None = None
    preference_tags: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("party_type")
    @classmethod
    def _normalize_party_type(cls, value: str | None) -> str | None:
        """「亲子」与 `FAMILY` 是同一个团型，入口处就统一，别让引擎去猜。"""
        return normalize_party_type(value)

    # int 是 POI id（docs/api.md 2.1 契约），str 是景点名称：
    # 用户在页面上看到的是「西湖」而不是 205，只收 id 会让必去/必避在演示时
    # 直接 400。名称由路由按该城市 POI 池解析成 id，解析失败给可读提示。
    must_visit: list[int | str] = Field(default_factory=list)
    # 别名必须手写：`to_camel("avoid_poi")` 得到的是 `avoidPoi`，
    # 而 docs/api.md 2.1 的契约写的是 `avoidPOI`。不指定的话前端照文档传会被
    # `extra="forbid"` 直接打回 `PARAM_INVALID`——字段名对不上的报错极难排查。
    avoid_poi: list[int | str] = Field(
        default_factory=list, alias="avoidPOI", serialization_alias="avoidPOI"
    )

    variant_count: int = Field(default=2, ge=1, le=3, description="返回方案数 1–3")
    # 每天玩多久：LIGHT 半天 / STANDARD 白天 / INTENSE 早到晚。
    # 用枚举而不是自由数字，是为了让理由文案能说清「按几小时上限校验」。
    pace: str = Field(default="STANDARD", description="每天强度 LIGHT / STANDARD / INTENSE")
    # 默认 False：同一次行程里同一景点只出现一次。
    allow_repeat: bool = Field(
        default=False,
        alias="allowRepeat",
        serialization_alias="allowRepeat",
        description="是否允许同一景点在不同天重复安排",
    )
    # 首日几点到、末日几点走（"HH:MM"）。不填就按标准 09:00 起、按强度时长收。
    arrival_time: str | None = Field(
        default=None,
        alias="arrivalTime",
        serialization_alias="arrivalTime",
        description="首日到达时间 HH:MM，如 14:00",
    )
    departure_time: str | None = Field(
        default=None,
        alias="departureTime",
        serialization_alias="departureTime",
        description="末日离开时间 HH:MM，如 12:00",
    )
    seed: int | None = Field(default=None, description="复现同一套方案用；本 Issue 仅透传")

    @model_validator(mode="after")
    def _check_pace(self) -> GenerateRequest:
        """强度只接受三档，写错要给出可选值，而不是静默当标准。"""
        if self.pace.upper() not in ("LIGHT", "STANDARD", "INTENSE"):
            raise BusinessError(
                ErrorCode.PARAM_INVALID,
                message=f"pace 只能是 LIGHT / STANDARD / INTENSE，收到 {self.pace}",
                details=[_field("pace", "取值不在允许范围内")],
            )
        self.pace = self.pace.upper()
        return self

    @model_validator(mode="after")
    def _check_window(self) -> GenerateRequest:
        """到达/离开时间只接受 HH:MM；写错要指出是哪个字段。"""
        import re

        for attr, field in (
            ("arrival_time", "arrivalTime"),
            ("departure_time", "departureTime"),
        ):
            raw = getattr(self, attr)
            if raw in (None, ""):
                setattr(self, attr, None)
                continue
            text = str(raw).strip()
            if not re.fullmatch(r"([01]?\d|2[0-3]):[0-5]\d", text):
                raise BusinessError(
                    ErrorCode.PARAM_INVALID,
                    message=f"{field} 只接受 HH:MM 格式，收到 {raw}",
                    details=[_field(field, "期望形如 14:00")],
                )
            hour, minute = text.split(":")
            setattr(self, attr, f"{int(hour):02d}:{int(minute):02d}")
        return self

    @model_validator(mode="after")
    def _check_condition(self) -> GenerateRequest:
        """只做「日期能算天数」这一条，其余阈值交给 UC-02。

        放在这里而不是 service：路由层能拿到「哪个字段错了」，
        抛 `BusinessError` 会带上 `details[].field`，前端可以直接标红对应输入框。
        """
        if self.end_date < self.start_date:
            raise BusinessError(
                code=ErrorCode.CONDITION_INVALID_DATE_RANGE,
                details=[
                    _field(
                        "endDate",
                        f"startDate={self.start_date}, endDate={self.end_date}",
                    )
                ],
            )
        # 必去/必避可能是 id 也可能是名称，统一转 str 比较
        # （int/str 混在一个 set 里 sorted 会抛 TypeError）。
        overlap = {str(x) for x in self.must_visit} & {str(x) for x in self.avoid_poi}
        if overlap:
            raise BusinessError(
                code=ErrorCode.CONDITION_MUST_VISIT_CONFLICT,
                details=[_field("mustVisit", f"与 avoidPOI 重复：{sorted(overlap)}")],
            )
        return self

    @property
    def days(self) -> int:
        """天数按「含首尾」算：12-01 到 12-04 是 4 天（与 api.md 示例一致）。"""
        return (self.end_date - self.start_date).days + 1


class ActivityOut(BaseModel):
    """一个活动。时间同时给 `HH:MM` 与分钟数：前端要排序用分钟，要展示用 HH:MM。"""

    model_config = _camel()

    id: int
    poi_id: int
    poi_name: str
    category: str
    # 类别中文名：页面直接展示，不再让用户看到 INDOOR / OUTDOOR 这种内部枚举
    category_label: str = ""
    # 这一项是不是用户在「地图选点」里点名的必去景点（结果页据此标徽标）
    must_visit: bool = False
    start_time: str
    end_time: str
    start_minute: int
    end_minute: int
    cost: float
    travel_minutes: int
    long_transfer: bool
    crowd_index: int | None
    crowd_shifted: bool
    # 拥挤度是否来自演示人流（degraded 含 traffic:demo）；页面据此标注「演示人流」，
    # 不把模拟数据冒充真实客流。无拥挤度时恒为 False。
    crowd_demo: bool = False
    locked: bool
    # 有 ERROR/WARN 冲突指向这一天的这个活动时才会有值
    warnings: list[str] = Field(default_factory=list)


class OutputDay(BaseModel):
    """响应里的一天。与 ORM 的 `ItineraryDay` 分开命名，避免读代码时混淆。"""

    model_config = _camel()

    day_index: int = Field(description="从 0 开始，与 engine 的 day_index 一致")
    day_no: int = Field(description="从 1 开始，前端展示用")
    date: date
    activities: list[ActivityOut]
    free_slot: bool = False
    free_slot_hint: list[str] = Field(default_factory=list)
    # 当天天气：生成时就参与过 BR-08 禁排与天气权重（0.25），这里只是把它显示出来。
    # `weather` 是引擎用的天气码，`weather_text` 是给人看的（含温度与来源标注）。
    weather: str | None = Field(
        default=None, description="天气码：CLEAR/CLOUDY/OVERCAST/RAIN/STORM/WIND/HEAT"
    )
    weather_text: str | None = Field(default=None, description="展示文本，如「晴 2–9℃」")
    # 用户抱怨过「一天排得太短」：把当天的实际游览时长与整体跨度算出来给他看，
    # 比只说「已按上限校验通过」直观。单位分钟（不含通勤的纯游览时长 / 含通勤的跨度）。
    play_minutes: int = Field(default=0, description="当天活动时长合计（分钟，不含通勤）")
    span_minutes: int = Field(default=0, description="当天从第一个活动到最后一个活动的跨度")


class ConflictOut(BaseModel):
    """可行性提示。`severity` 决定前端用黄色还是红色角标。"""

    model_config = _camel()

    code: str
    message: str
    severity: str
    day_index: int | None = None


class BudgetSummaryOut(BaseModel):
    """四类预算汇总（Issue #7）。键名保持与 api.md 的 budgetBreakdown 一致。"""

    model_config = _camel()

    breakdown: dict[str, float]
    percent: dict[str, float]
    total: float
    budget: float
    remaining: float
    usage_rate: float
    over_budget: bool
    overspend: float
    pending: list[str] = Field(default_factory=list)
    estimated: list[str] = Field(default_factory=list)


class ReductionStepOut(BaseModel):
    """一步降本记录（Issue #7），供页面「降本过程」折叠区展示。"""

    model_config = _camel()

    order: int
    action: str
    detail: str
    saved: float


class ItineraryOut(BaseModel):
    model_config = _camel()

    id: int
    title: str
    status: str
    batch_id: str
    city: str
    start_date: date
    day_count: int = Field(description="行程天数；列表用 `days`，两者别混")
    party_size: int
    budget: float
    total_cost: float
    total_minutes: int
    # 保留历史字段（test_itinerary_api 断言 {"ticket": ...}）；四类明细放 budget_summary。
    budget_breakdown: dict[str, float]
    reasons: list[dict[str, str]]
    conflicts: list[ConflictOut]
    days: list[OutputDay]
    # 首日到达 / 末日离开时间；None 表示按标准整天排（兼容旧行程）。
    arrival_time: str | None = None
    departure_time: str | None = None
    # Issue #7 新增，全部带默认值以兼容旧的构造点与既有测试。
    budget_summary: BudgetSummaryOut | None = None
    budget_suggestions: list[str] = Field(default_factory=list)
    reduction_steps: list[ReductionStepOut] = Field(default_factory=list)


class GenerateResponse(BaseModel):
    """`data` 的形状对齐 api.md 3.1；`strategyVersion` 归 #13，本 Issue 先不填。"""

    model_config = _camel()

    itineraries: list[ItineraryOut]
    degraded: list[str] = Field(default_factory=list)
    duration_ms: int
    strategy_version: int | None = None


def _field(name: str, reason: str) -> FieldError:
    """`BusinessError.details` 的元素，前端据此标红具体输入框。"""
    return FieldError(field=name, reason=reason)


class AdjustActivityIn(BaseModel):
    """调整请求里的一个活动。

    `poi_id` 只在「替换」时传：前端把用户选的候选景点带上来，
    服务端据此改 `poi_id/poi_name/category/price`，其余字段（时长、通勤）沿用原活动。
    """

    model_config = _camel()

    id: int = Field(description="活动 id，必须属于该行程")
    poi_id: int | None = Field(default=None, description="替换成的景点 id；不传表示不变")
    locked: bool = Field(default=False, description="是否锁定（锁定后重排保持原位）")


class AdjustAddIn(BaseModel):
    """调整页上「自己加一个景点」。

    和「替换」的区别：替换是把当天某个活动换成同城另一个点，
    新增是往这一天里插一个原来没有的点（用户「除了你列的，我还想去别的地方」）。
    同城候选以外的东西不收，避免把别的城市的点塞进行程。
    """

    model_config = _camel()

    poi_id: int = Field(description="要加入的景点 id，必须属于该行程所在城市")
    position: int | None = Field(
        default=None, ge=0, description="插到当天的第几个位置；不传表示追加到末尾"
    )


class AdjustDayIn(BaseModel):
    """一天的新顺序：`activities` 的数组顺序即调整后的游览顺序。"""

    model_config = _camel()

    day_index: int = Field(ge=0, description="第几天，从 0 开始")
    activities: list[AdjustActivityIn] = Field(default_factory=list)
    additions: list[AdjustAddIn] = Field(
        default_factory=list, description="这一天新加的景点（原先不在行程里）"
    )


class AdjustRequest(BaseModel):
    """`POST /api/itineraries/{id}/adjust` 的请求体。

    整棵树一起提交（而不是逐个「上移/下移」指令）：前端已经有一份完整的本地排序，
    提交整棵树语义最直接，也天然支持「删掉某个活动」——没出现在请求里的活动即删除。
    """

    model_config = _camel()

    days: list[AdjustDayIn] = Field(min_length=1, description="按天给出新的活动顺序")
