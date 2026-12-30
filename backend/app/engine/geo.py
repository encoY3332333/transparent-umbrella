"""地理距离与片区约束（Issue #86）。

**为什么单独一个模块**：`Packer` 是纯净层，但「两点多远」不该依赖地图适配器。
POI 自带经纬度，用球面直线距离就能得到稳定的公里数；路网分钟数由
`MapServerAdapter` 提供，拿不到时用直线距离按市区平均速度换算。

三个用途：

1. `_travel_minutes` 的兜底：**没有路网数据时不再一律给 30 分钟**。
   原来所有点都算 30 分钟，等于把「距离」这一维抹平了，才会出现
   「兵马俑和回民街排在同一天上午」这种排法。
2. 单日片区半径：同一天的活动必须落在同一片区域（默认 15 公里），
   超出就留给别的天，而不是硬塞。
3. 单段跨距上限：相邻两个活动超过 50 公里直接拒，避免「一天横穿全城」。

**纯净层**：只依赖标准库与 `Poi`，不 import adapters / models。

坐标校验是必须的：seed 数据里个别 POI 的经纬度是 0 或空，不能当成
「在赤道上」，否则距离计算会得出荒谬的大数，把整个方案排空。
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from math import asin, cos, radians, sin, sqrt

from app.engine.selector import Poi

EARTH_RADIUS_KM = 6371.0088

# 中国境内的粗略经纬度范围：用于识别「0 坐标 / 空坐标」这类脏数据。
MIN_VALID_LAT, MAX_VALID_LAT = 3.0, 54.0
MIN_VALID_LNG, MAX_VALID_LNG = 73.0, 136.0

# 市区「门到门」平均速度：地铁/公交/打车混合，含等车与步行。
# 3 公里约 15 分钟，35 公里约 122 分钟——与实测通勤量级接近。
DEFAULT_SPEED_KMH = 18.0
# 固定开销：进出站、找入口、停车。
FIXED_OVERHEAD_MIN = 5.0


def has_coords(poi: Poi) -> bool:
    """POI 是否有可用坐标（排除 0 与越界值）。"""
    lat, lng = float(poi.lat or 0.0), float(poi.lng or 0.0)
    return MIN_VALID_LAT <= lat <= MAX_VALID_LAT and MIN_VALID_LNG <= lng <= MAX_VALID_LNG


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """两点球面距离（公里）。"""
    dlat = radians(lat2 - lat1)
    dlng = radians(lng2 - lng1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_KM * asin(min(1.0, sqrt(a)))


def pair_km(a: Poi, b: Poi) -> float | None:
    """两 POI 的直线距离；任一缺坐标返回 None（表示未知，不是 0）。"""
    if not (has_coords(a) and has_coords(b)):
        return None
    if a.id == b.id:
        return 0.0
    return haversine_km(a.lat, a.lng, b.lat, b.lng)


def nearest_km(poi: Poi, others: Iterable[Poi]) -> float | None:
    """到一组 POI 的最近距离；组内无可比对象时返回 None。"""
    distances = [d for d in (pair_km(poi, other) for other in others) if d is not None]
    return min(distances) if distances else None


def span_km(pois: Sequence[Poi]) -> float:
    """一组 POI 的最大两两距离（片区直径）；坐标不足两个时返回 0。"""
    valid = [p for p in pois if has_coords(p)]
    if len(valid) < 2:
        return 0.0
    longest = 0.0
    for i, first in enumerate(valid):
        for second in valid[i + 1 :]:
            distance = pair_km(first, second)
            if distance is not None and distance > longest:
                longest = distance
    return longest


def road_minutes(
    km: float,
    *,
    speed_kmh: float = DEFAULT_SPEED_KMH,
    overhead: float = FIXED_OVERHEAD_MIN,
) -> int:
    """直线距离 → 估算通勤分钟（含固定开销），最少 5 分钟。

    只用于「没有路网数据」的兜底；有 `TravelMatrix` 时一律以矩阵为准，
    估算值永远不覆盖真实值。
    """
    if km <= 0:
        return 0
    return max(5, round(km / max(speed_kmh, 1.0) * 60 + overhead))


__all__ = [
    "DEFAULT_SPEED_KMH",
    "EARTH_RADIUS_KM",
    "FIXED_OVERHEAD_MIN",
    "has_coords",
    "haversine_km",
    "nearest_km",
    "pair_km",
    "road_minutes",
    "span_km",
]
