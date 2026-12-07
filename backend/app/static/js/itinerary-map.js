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
  var markers = {};
  points.forEach(function (point) {
    var latlng = [point.lat, point.lng];
    latlngs.push(latlng);
    var marker = L.marker(latlng).addTo(map);
    marker.bindPopup(
      "<strong>" + escapeHtml(point.name) + "</strong><br>" +
      "Day " + point.day_no + " · " + escapeHtml(point.start_time || "") +
      "<br>¥" + Number(point.cost || 0).toFixed(0)
    );
    markers[point.day_no] = marker;
  });

  if (latlngs.length > 1) {
    L.polyline(latlngs, { color: "#2563eb", weight: 3, dashArray: "7 5" }).addTo(map);
    (data.segments || []).forEach(function (segment, index) {
      var a = points[index];
      var b = points[index + 1];
      if (!a || !b) return;
      var mid = [(a.lat + b.lat) / 2, (a.lng + b.lng) / 2];
      L.marker(mid, {
        icon: L.divIcon({ className: "commute-label", html: segment.minutes + " 分钟", iconSize: [64, 20] }),
        interactive: false
      }).addTo(map);
    });
    map.fitBounds(latlngs, { padding: [26, 26] });
  }

  function escapeHtml(value) {
    return String(value)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }
})();
