/* 行程地图：Leaflet 本地化，底图瓦片不依赖 CDN。 */
(function () {
  "use strict";

  var el = document.getElementById("itinerary-map");
  var dataEl = document.getElementById("itinerary-map-data");
  var legendEl = document.getElementById("itinerary-map-legend");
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
  var markers = [];
  var defaultIcon = null;
  var selectedIndex = -1;
  var noteEl = document.getElementById("itinerary-map-note");

  // 点击景点时高亮地标用的橙色水滴，样式见 app.css 的 .trip-pin-active。
  // 不依赖额外图片，和 Leaflet 默认蓝色 marker 轮廓接近，切 tab 重建地图也不失效。
  var activeIcon = L.divIcon({
    className: "trip-pin-active",
    html: '<span class="trip-pin-active-dot"></span>',
    iconSize: [26, 38],
    iconAnchor: [13, 37],
    popupAnchor: [0, -34]
  });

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
    // 已选中某个景点时不再 fitBounds 把视图拉回全局，保持地标居中。
    if (selectedIndex < 0 && latlngs.length > 1) {
      map.fitBounds(bounds, { padding: [26, 26], animate: false });
    }
  }

  // 点击左侧景点列表（或点地图上的 marker）：把对应地标变橙并飞到中心。
  function selectPoint(index) {
    var point = points[index];
    if (!point) return;
    if (!map) initMap();
    if (!map) return;
    if (selectedIndex >= 0 && markers[selectedIndex]) {
      markers[selectedIndex].setIcon(defaultIcon);
    }
    if (markers[index]) {
      markers[index].setIcon(activeIcon);
    }
    selectedIndex = index;
    if (legendEl) {
      legendEl.querySelectorAll("li[data-point-index]").forEach(function (li) {
        li.classList.toggle(
          "is-selected",
          Number(li.getAttribute("data-point-index")) === index
        );
      });
    }
    map.flyTo([point.lat, point.lng], Math.max(map.getZoom(), 15), {
      duration: 0.5
    });
  }

  function bindLegend() {
    if (!legendEl) return;
    legendEl.addEventListener("click", function (evt) {
      var li = evt.target.closest("li[data-point-index]");
      if (li) selectPoint(Number(li.getAttribute("data-point-index")));
    });
    legendEl.addEventListener("keydown", function (evt) {
      if (evt.key !== "Enter" && evt.key !== " ") return;
      var li = evt.target.closest("li[data-point-index]");
      if (li) {
        evt.preventDefault();
        selectPoint(Number(li.getAttribute("data-point-index")));
      }
    });
  }

  function initMap() {
    // 地图 tab 初始 display:none，容器宽高为 0 时 Leaflet 的 SVG 会一直是 0×0；
    // 等容器可见后再创建 map，polyline 才能按真实尺寸投影。
    if (map || !el.clientWidth || !el.clientHeight) return;
    L.Icon.Default.imagePath = "/static/vendor/leaflet/images/";
    defaultIcon = new L.Icon.Default();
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
      var marker = L.marker(latlng).addTo(map).bindPopup(
        "<strong>" + escapeHtml(point.name) + "</strong><br>" +
        "Day " + point.day_no + " · " + escapeHtml(point.start_time || "") +
        "<br>¥" + Number(point.cost || 0).toFixed(0)
      );
      marker.on("click", function () { selectPoint(index); });
      markers[index] = marker;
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
      markers = [];
      selectedIndex = -1;
      if (legendEl) {
        legendEl.querySelectorAll("li.is-selected").forEach(function (li) {
          li.classList.remove("is-selected");
        });
      }
      initMap();
    }, 0);
  });

  bindLegend();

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
