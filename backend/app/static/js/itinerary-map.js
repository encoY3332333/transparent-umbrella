/* 行程地图：Leaflet 本地化，底图瓦片不依赖 CDN。 */
(function () {
  "use strict";

  var el = document.getElementById("itinerary-map");
  var dataEl = document.getElementById("itinerary-map-data");
  if (!el || !dataEl || !window.L) return;

  var data;
  try {
    data = JSON.parse(dataEl.textContent);
  } catch (err) {
    return;
  }
  var points = data.points || [];
  if (!points.length) return;

  L.Icon.Default.imagePath = "/static/vendor/leaflet/images/";
  var map = L.map(el, { scrollWheelZoom: false });
  map.setView([points[0].lat, points[0].lng], 13);

  var latlngs = [];
  var dayGroups = {};
  points.forEach(function (point, index) {
    var latlng = [point.lat, point.lng];
    latlngs.push(latlng);
    if (!dayGroups[point.day_no]) dayGroups[point.day_no] = [];
    dayGroups[point.day_no].push(index);
    L.marker(latlng).addTo(map).bindPopup(
      "<strong>" + escapeHtml(point.name) + "</strong><br>" +
      "Day " + point.day_no + " · " + escapeHtml(point.start_time || "") +
      "<br>¥" + Number(point.cost || 0).toFixed(0)
    );
  });

  var dayColors = ["#2563eb", "#0f766e", "#b45309", "#7c3aed", "#be123c"];
  Object.keys(dayGroups).sort().forEach(function (day, index) {
    var group = dayGroups[day];
    if (group.length < 2) return;
    var route = group.map(function (pointIndex) {
      return [points[pointIndex].lat, points[pointIndex].lng];
    });
    L.polyline(route, {
      color: dayColors[index % dayColors.length],
      weight: 3,
      dashArray: "7 5"
    }).addTo(map);
  });

  (data.segments || []).forEach(function (segment) {
    // segments 已由后端按 day_no 过滤，只用索引取端点，不再假设 points 全连。
    var a = points[segment.from_index];
    var b = points[segment.to_index];
    if (!a || !b) return;
    var mid = [(a.lat + b.lat) / 2, (a.lng + b.lng) / 2];
    L.marker(mid, {
      icon: L.divIcon({ className: "commute-label", html: segment.minutes + " 分钟", iconSize: [64, 20] }),
      interactive: false
    }).addTo(map);
  });

  var bounds = L.latLngBounds(latlngs);
  function refreshMap() {
    map.invalidateSize();
    if (latlngs.length > 1) {
      map.fitBounds(bounds, { padding: [26, 26] });
    }
  }

  if (latlngs.length > 1) {
    map.fitBounds(bounds, { padding: [26, 26] });
  }
  window.addEventListener("resize", refreshMap);
  // 地图 tab 初始是隐藏的；等容器真正显示后再让 Leaflet 重新量尺寸并 fitBounds。
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(refreshMap).observe(el);
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
})();
