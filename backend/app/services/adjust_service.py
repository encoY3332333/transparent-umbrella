"""行程调整落库（UC-05）。

前端提交「整棵按天排序树」，这里负责校验 + 写库 + 重排时间轴：

- 出现在请求里的活动保留（顺序按数组），没出现的视为「删除」；
- 只提交了部分天时，未提交的天保持原样（避免前端漏传某天导致整天被清空）；
- 替换（`poiId`）必须是同城候选、且不能与行程里已有的景点重复；
- 新增（`additions`）用于「我还想加一个你没排的景点」：必须是同城候选，
  允许与别的天重复（用户手动加的意图明确），但同一天不能出现两次；
- 时间轴按每天 09:00 起、原活动时长 + 原通勤时长顺排，锁定只影响前端提示，
  落库时保持锁定标记。

**为什么不重跑排程引擎**：用户是「先看结果再微调」，重跑会把他刚拖好的顺序再打乱一次，
还会因为天气/人流变化把行程换掉。调整只尊重用户的显式操作。
"""

from __future__ import annotations

from sqlalchemy.orm import Session

from app.core.errors import BusinessError, ErrorCode, FieldError
from app.engine import geo
from app.engine.selector import Poi
from app.models.itinerary import Activity, Itinerary, ItineraryStatus
from app.schemas.itinerary import AdjustRequest

# 调整后的时间轴基线：09:00 起，最晚不超过 23:30。
DAY_START_MINUTE = 9 * 60
LATEST_MINUTE = 23 * 60 + 30
DEFAULT_DURATION = 90
MIN_DURATION = 30
# 新加景点与上一个点的通勤估算：有坐标按直线距离估，没有就按市内移动 20 分钟
DEFAULT_TRANSFER = 20


def _field(name: str, reason: str) -> FieldError:
    return FieldError(field=name, reason=reason)


def _duration(activity: Activity) -> int:
    keep = activity.end_minute - activity.start_minute
    return keep if keep >= MIN_DURATION else DEFAULT_DURATION


def apply_adjustment(
    session: Session, itinerary: Itinerary, payload: AdjustRequest, city_pois: list[Poi]
) -> Itinerary:
    """把调整写进 ORM 对象并 flush；调用方负责提交事务。"""
    existing = {act.id: act for day in itinerary.day_plans for act in day.activities}
    days_by_index = {day.day_index: day for day in itinerary.day_plans}

    submitted_days = [day.day_index for day in payload.days]
    if len(set(submitted_days)) != len(submitted_days):
        raise BusinessError(
            ErrorCode.PARAM_INVALID,
            message="调整请求里有重复的天",
            details=[_field("days", "同一 dayIndex 出现了多次")],
        )
    unknown_days = [index for index in submitted_days if index not in days_by_index]
    if unknown_days:
        raise BusinessError(
            ErrorCode.PARAM_INVALID,
            message=f"调整为 {itinerary.days} 天的行程，不存在第 {unknown_days[0] + 1} 天",
            details=[_field("days", "dayIndex 超出该行程的天数")],
        )

    incoming_ids = [act.id for day in payload.days for act in day.activities]
    duplicates = {i for i in incoming_ids if incoming_ids.count(i) > 1}
    if duplicates:
        raise BusinessError(
            ErrorCode.PARAM_INVALID,
            message=f"同一个活动不能出现在两个位置：{sorted(duplicates)}",
            details=[_field("activities", "活动 id 重复")],
        )
    unknown_ids = [i for i in incoming_ids if i not in existing]
    if unknown_ids:
        raise BusinessError(
            ErrorCode.PARAM_INVALID,
            message=f"活动 {unknown_ids[0]} 不属于该行程，可能已被删除或改过",
            details=[_field("activities", "活动 id 与行程不符")],
        )

    poi_by_id = {poi.id: poi for poi in city_pois}
    kept_poi_ids = {act.poi_id for act_id, act in existing.items() if act_id not in incoming_ids}

    # 先把「替换」与「锁定」落到对象上，再做时间重排
    for day_in in payload.days:
        for act_in in day_in.activities:
            activity = existing[act_in.id]
            if act_in.poi_id is not None and act_in.poi_id != activity.poi_id:
                poi = poi_by_id.get(act_in.poi_id)
                if poi is None:
                    raise BusinessError(
                        ErrorCode.PARAM_INVALID,
                        message=f"替换失败：{itinerary.city}的可选景点里没有 id={act_in.poi_id}",
                        details=[_field("poiId", "不是该城市的景点")],
                    )
                if poi.id in kept_poi_ids:
                    raise BusinessError(
                        ErrorCode.PARAM_INVALID,
                        message=f"「{poi.name}」已经在行程里了，不能重复替换",
                        details=[_field("poiId", "与行程中已有景点重复")],
                    )
                kept_poi_ids.discard(activity.poi_id)
                kept_poi_ids.add(poi.id)
                activity.poi_id = poi.id
                activity.poi_name = poi.name
                activity.category = poi.category
                activity.price = poi.price
                # 换了景点，旧景点的人流数据不再适用，宁可留空也不要张冠李戴
                activity.crowd_index = None
                activity.crowd_shifted = False
            activity.locked = act_in.locked

    # 删除：只删「提交了的那些天」里没有出现的活动
    submitted_set = set(submitted_days)
    for act_id, activity in existing.items():
        if act_id in incoming_ids:
            continue
        if activity.day.day_index in submitted_set:
            session.delete(activity)

    # 重排时间轴：每天 09:00 起，按原时长 + 原通勤顺排；
    # 「自己加一个景点」先插进当天序列的指定位置，再一起参与重排。
    total_minutes = 0
    ticket_total = 0.0
    for day_in in sorted(payload.days, key=lambda item: item.day_index):
        target_day = days_by_index[day_in.day_index]
        sequence: list[tuple[Activity | None, Poi | None]] = [
            (existing[act_in.id], None) for act_in in day_in.activities
        ]
        same_day_ids = {existing[act_in.id].poi_id for act_in in day_in.activities}
        for add in day_in.additions:
            poi = poi_by_id.get(add.poi_id)
            if poi is None:
                raise BusinessError(
                    ErrorCode.PARAM_INVALID,
                    message=f"添加失败：{itinerary.city}的可选景点里没有 id={add.poi_id}",
                    details=[_field("poiId", "不是该城市的景点")],
                )
            if poi.id in same_day_ids:
                raise BusinessError(
                    ErrorCode.PARAM_INVALID,
                    message=f"「{poi.name}」已经在这一天了，同一天不重复安排",
                    details=[_field("additions", "同一天重复添加同一景点")],
                )
            same_day_ids.add(poi.id)
            index = len(sequence) if add.position is None else min(add.position, len(sequence))
            sequence.insert(index, (None, poi))

        cursor = DAY_START_MINUTE
        prev_poi: Poi | None = None
        for row, new_poi in sequence:
            row_activity: Activity | None = row
            if row_activity is None and new_poi is not None:
                travel = DEFAULT_TRANSFER
                if prev_poi is not None:
                    km = geo.pair_km(prev_poi, new_poi)
                    if km is not None:
                        travel = geo.road_minutes(km)
                row_activity = Activity(
                    day_id=target_day.id,
                    poi_id=new_poi.id,
                    poi_name=new_poi.name,
                    category=new_poi.category,
                    start_minute=cursor,
                    end_minute=cursor + DEFAULT_DURATION,
                    price=new_poi.price,
                    travel_minutes=travel,
                    crowd_index=None,
                    crowd_shifted=False,
                    long_transfer=False,
                    locked=False,
                )
                session.add(row_activity)
                duration = DEFAULT_DURATION
            else:
                assert row_activity is not None
                duration = _duration(row_activity)
            row_activity.day_id = target_day.id
            start = min(cursor, LATEST_MINUTE)
            end = min(start + duration, LATEST_MINUTE)
            row_activity.start_minute = start
            row_activity.end_minute = end
            cursor = end + max(0, row_activity.travel_minutes)
            total_minutes += (
                row_activity.end_minute - row_activity.start_minute + row_activity.travel_minutes
            )
            ticket_total += row_activity.price
            prev_poi = new_poi or poi_by_id.get(row_activity.poi_id) or prev_poi

    # 未提交的天保持原样，仍要计入总量
    for day_index, day in days_by_index.items():
        if day_index in submitted_set:
            continue
        for activity in day.activities:
            total_minutes += activity.end_minute - activity.start_minute + activity.travel_minutes
            ticket_total += activity.price

    itinerary.status = ItineraryStatus.ADJUSTED
    itinerary.total_minutes = total_minutes
    itinerary.total_cost = round(ticket_total, 2)
    session.flush()
    return itinerary
