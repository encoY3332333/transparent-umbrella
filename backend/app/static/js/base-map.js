/*
 * 底图选择：高德栅格瓦片 → OpenStreetMap → 无底图。
 *
 * 为什么单独一个文件：地图选点页（explore.js）与行程详情页（itinerary-map.js）
 * 都需要底图，但两处瓦片源必须一致——否则同一份数据在两张图上长得不一样，
 * 演示时很难解释。连不上时统一退成「只有点位、没有底图」，点位与路线照常显示。
 *
 * 用法：map 已由 Leaflet 创建、且容器已可见时调用
 *   window.SmartTripBaseMap.attach(map, { onNote: function (text) { ... } })
 * 返回句柄，可 .detach() 清掉图层（详情页切 tab 会重建地图）。
 */
(function () {
  "use strict";

  var GAODE_URL =
    "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}";
  var OSM_URL = "https://tile.openstreetmap.org/{z}/{x}/{y}.png";
  // 单个瓦片 404/超时只触发一两次时不必切源；连续失败到这个数才认为「这条源不通」
  var ERROR_THRESHOLD = 8;

  function attach(map, options) {
    var opts = options || {};
    var notify = typeof opts.onNote === "function" ? opts.onNote : function () {};

    var osmTried = false;
    var tileErrors = 0;
    var layer = null;
    var attached = true;

    function onTileError() {
      if (!attached || !layer) return;
      tileErrors += 1;
      if (tileErrors < ERROR_THRESHOLD) return;
      tileErrors = 0;
      if (!osmTried) {
        switchToOsm();
      } else {
        dropBaseLayer();
      }
    }

    function switchToOsm() {
      map.removeLayer(layer);
      layer = L.tileLayer(OSM_URL, {
        maxZoom: 19,
        attribution: "底图 © OpenStreetMap 贡献者"
      }).addTo(map);
      layer.on("tileerror", onTileError);
      osmTried = true;
      notify("高德底图不可用，已切换到 OpenStreetMap 底图。");
    }

    function dropBaseLayer() {
      map.removeLayer(layer);
      layer = null;
      notify("当前无网络，底图瓦片未加载：点位按经纬度相对位置显示，行程内容不受影响。");
    }

    layer = L.tileLayer(GAODE_URL, {
      subdomains: "1234",
      maxZoom: 18,
      attribution: "底图 © 高德地图"
    }).addTo(map);
    layer.on("tileerror", onTileError);

    return {
      detach: function () {
        attached = false;
        if (layer && map) map.removeLayer(layer);
        layer = null;
      },
      current: function () {
        return layer;
      }
    };
  }

  window.SmartTripBaseMap = { attach: attach };
})();
