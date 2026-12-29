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

  var map = null;
  var latlngs = [];
  var bounds = null;
  var baseMap = null;
  var noteEl = document.getElementById("itinerary-map-note");

  function note(text) {
    if (noteEl) noteEl.textContent = text;
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function refreshMap() {
    if (!map) return;
    map.invalidateSize();
    if (latlngs.length > 1) {
      map.fitBounds(bounds, { padding: [26, 26], animate: false });
    }
  }

  function initMap() {
    // 地图 tab 初始 display:none，容器宽高为 0 时 Leaflet 的 SVG 会一直是 0×0；
    // 等容器可见后再创建 map，polyline 才能按真实尺寸投影。
    if (map || !el.clientWidth || !el.clientHeight) return;
    L.Icon.Default.imagePath = "/static/vendor/leaflet/images/";
    map = L.map(el, { scrollWheelZoom: false });
    map.setView([points[0].lat, points[0].lng], 13);

    // 底图与地图选点页共用 base-map.js（高德 → OSM → 无底图），点位与路线与底图无关
    if (window.SmartTripBaseMap) {
      baseMap = window.SmartTripBaseMap.attach(map, { onNote: note });
    }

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
      var a = points[segment.from_index];
      var b = points[segment.to_index];
      if (!a || !b) return;
      var mid = [(a.lat + b.lat) / 2, (a.lng + b.lng) / 2];
      L.marker(mid, {
        icon: L.divIcon({ className: "commute-label", html: segment.minutes + " 分钟", iconSize: [64, 20] }),
        interactive: false
      }).addTo(map);
    });

    bounds = L.latLngBounds(latlngs);
    if (latlngs.length > 1) {
      map.fitBounds(bounds, { padding: [26, 26], animate: false });
    }
    window.addEventListener("resize", refreshMap);
  }

  window.addEventListener("itinerary-map-show", function () {
    setTimeout(function () {
      if (baseMap) {
        baseMap.detach();
        baseMap = null;
      }
      if (map) {
        map.remove();
        map = null;
        latlngs = [];
      }
      initMap();
    }, 0);
  });

  if (el.clientWidth && el.clientHeight) {
    initMap();
  } else if (typeof ResizeObserver !== "undefined") {
    var initialResize = new ResizeObserver(function () {
      if (el.clientWidth && el.clientHeight) {
        initMap();
        initialResize.disconnect();
      }
    });
    initialResize.observe(el);
  }
})();
