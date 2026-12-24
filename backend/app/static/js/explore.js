/* 地图选点页：Leaflet 打点 + 景点详情 + 勾选后直接生成行程。
   数据由服务端以 JSON 内嵌（#poi-data），切城市时重新请 /api/pois，
   因此断网也能用：点位、详情、生成都在本机完成。 */
(function () {
  "use strict";

  const payloadNode = document.getElementById("poi-data");
  const initial = JSON.parse(payloadNode.textContent);
  let city = initial.city;
  let pois = initial.pois || [];

  const listNode = document.getElementById("poi-list");
  const countNode = document.getElementById("poi-count");
  const searchNode = document.getElementById("poi-search");
  const detailNode = document.getElementById("poi-detail");
  const detailName = document.getElementById("detail-name");
  const detailChips = document.getElementById("detail-chips");
  const detailKv = document.getElementById("detail-kv");
  const detailIntro = document.getElementById("detail-intro");
  const detailPick = document.getElementById("detail-pick");
  const pickedCount = document.getElementById("picked-count");
  const pickedNames = document.getElementById("picked-names");
  const generateBtn = document.getElementById("generate");
  const statusNode = document.getElementById("gen-status");
  const noteNode = document.getElementById("map-note");
  const citySelect = document.getElementById("city-select");
  const filtersNode = document.getElementById("explore-filters");

  const picked = new Set();
  const markers = new Map();
  let currentFilter = "all";
  let currentKeyword = "";
  let currentDetailId = null;

  /* ---------------- 地图 ---------------- */
  const map = L.map("poi-map", { scrollWheelZoom: false });
  map.setView([34.34, 108.94], 11);

  // 高德栅格瓦片在国内可用性好；连不上时自动换 OSM，两个都不通就退成「无底图」
  const gaode = L.tileLayer(
    "https://webrd0{s}.is.autonavi.com/appmaptile?lang=zh_cn&size=1&scale=1&style=8&x={x}&y={y}&z={z}",
    { subdomains: "1234", maxZoom: 18, attribution: "底图 © 高德地图" }
  );
  let osmTried = false;
  let tileErrors = 0;
  let baseLayer = gaode.addTo(map);

  function switchToOsm() {
    map.removeLayer(baseLayer);
    baseLayer = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      maxZoom: 19,
      attribution: "底图 © OpenStreetMap 贡献者",
    }).addTo(map);
    baseLayer.on("tileerror", onTileError);
    osmTried = true;
    noteNode.textContent = "高德底图不可用，已切换到 OpenStreetMap 底图。";
  }

  function dropBaseLayer() {
    map.removeLayer(baseLayer);
    baseLayer = null;
    noteNode.textContent =
      "当前无网络，底图瓦片未加载：点位按经纬度相对位置显示，景点信息与生成行程不受影响。";
  }

  function onTileError() {
    tileErrors += 1;
    if (tileErrors < 8) return;
    tileErrors = 0;
    if (!osmTried) switchToOsm();
    else if (baseLayer) dropBaseLayer();
  }

  gaode.on("tileerror", onTileError);

  const COLORS = { INDOOR: "#2563eb", OUTDOOR: "#16a34a" };

  function renderMarkers(fitView) {
    markers.forEach(function (marker) {
      map.removeLayer(marker);
    });
    markers.clear();
    const visible = filtered();
    visible.forEach(function (poi) {
      const marker = L.circleMarker([poi.lat, poi.lng], {
        radius: picked.has(poi.id) ? 10 : 7,
        color: "#fff",
        weight: 2,
        fillColor: picked.has(poi.id) ? "#f97316" : COLORS[poi.category] || "#2563eb",
        fillOpacity: 0.9,
      });
      marker.bindTooltip(poi.name, { direction: "top" });
      marker.on("click", function () {
        openDetail(poi.id);
      });
      marker.addTo(map);
      markers.set(poi.id, marker);
    });
    if (fitView && visible.length) {
      const bounds = L.latLngBounds(visible.map(function (p) {
        return [p.lat, p.lng];
      }));
      map.fitBounds(bounds, { padding: [28, 28], maxZoom: 14 });
    }
  }

  /* ---------------- 列表与筛选 ---------------- */
  function filtered() {
    return pois.filter(function (poi) {
      if (currentFilter === "INDOOR" || currentFilter === "OUTDOOR") {
        if (poi.category !== currentFilter) return false;
      } else if (currentFilter.indexOf("tag:") === 0) {
        if ((poi.tags || []).indexOf(currentFilter.slice(4)) < 0) return false;
      }
      if (currentKeyword && poi.name.indexOf(currentKeyword) < 0) return false;
      return true;
    });
  }

  function priceText(poi) {
    return poi.free ? "免费" : "¥" + Math.round(poi.price);
  }

  function renderList() {
    const visible = filtered();
    countNode.textContent = visible.length + " 个景点";
    listNode.innerHTML = "";
    if (!visible.length) {
      const empty = document.createElement("li");
      empty.className = "poi-empty";
      empty.textContent = "没有符合条件的景点，换个筛选条件试试。";
      listNode.appendChild(empty);
      return;
    }
    visible.forEach(function (poi) {
      const item = document.createElement("li");
      item.className = "poi-item";
      item.dataset.poiId = String(poi.id);

      const main = document.createElement("button");
      main.type = "button";
      main.className = "poi-item-main";
      main.innerHTML =
        '<span class="poi-item-name"></span>' +
        '<span class="poi-item-meta"></span>';
      main.querySelector(".poi-item-name").textContent = poi.name;
      main.querySelector(".poi-item-meta").textContent =
        poi.category_label + " · " + priceText(poi) + " · " +
        poi.open_time + "–" + poi.close_time;
      main.addEventListener("click", function () {
        openDetail(poi.id);
      });

      const label = document.createElement("label");
      label.className = "poi-pick";
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = picked.has(poi.id);
      box.setAttribute("aria-label", "把 " + poi.name + " 加入想去");
      box.addEventListener("change", function () {
        togglePick(poi.id, box.checked);
      });
      label.appendChild(box);
      label.appendChild(document.createTextNode("想去"));

      item.appendChild(main);
      item.appendChild(label);
      if (poi.id === currentDetailId) item.classList.add("is-active");
      listNode.appendChild(item);
    });
  }

  /* ---------------- 详情 ---------------- */
  function openDetail(poiId) {
    const poi = pois.find(function (p) {
      return p.id === poiId;
    });
    if (!poi) return;
    currentDetailId = poiId;
    detailNode.hidden = false;
    detailName.textContent = poi.name;
    detailChips.innerHTML = "";
    const chips = [poi.category_label].concat(poi.tags || []);
    chips.forEach(function (text) {
      const chip = document.createElement("span");
      chip.className = "chip";
      chip.textContent = text;
      detailChips.appendChild(chip);
    });
    detailKv.innerHTML = "";
    [
      ["开放时间", poi.open_time + "–" + poi.close_time],
      ["门票", priceText(poi)],
      ["建议游览", poi.duration_minutes + " 分钟"],
      ["坐标", poi.lat.toFixed(4) + ", " + poi.lng.toFixed(4)],
    ].forEach(function (pair) {
      const dt = document.createElement("dt");
      dt.textContent = pair[0];
      const dd = document.createElement("dd");
      dd.textContent = pair[1];
      detailKv.appendChild(dt);
      detailKv.appendChild(dd);
    });
    detailIntro.textContent = poi.intro;
    syncDetailButton();
    listNode.querySelectorAll(".poi-item").forEach(function (item) {
      item.classList.toggle("is-active", item.dataset.poiId === String(poiId));
    });
    if (markers.has(poiId)) {
      map.panTo([poi.lat, poi.lng], { animate: true });
    }
  }

  function syncDetailButton() {
    if (currentDetailId == null) return;
    const on = picked.has(currentDetailId);
    detailPick.textContent = on ? "已在想去清单里" : "加入想去";
    detailPick.classList.toggle("btn-ghost", on);
  }

  /* ---------------- 勾选与生成 ---------------- */
  function togglePick(poiId, on) {
    if (on) picked.add(poiId);
    else picked.delete(poiId);
    refreshPickedUi();
  }

  function refreshPickedUi() {
    pickedCount.textContent = String(picked.size);
    const names = pois
      .filter(function (p) {
        return picked.has(p.id);
      })
      .map(function (p) {
        return p.name;
      });
    pickedNames.textContent = names.length ? "：" + names.join("、") : "";
    generateBtn.disabled = picked.size === 0;
    renderMarkers(false);
    renderList();
    syncDetailButton();
  }

  function isoDate(date) {
    const y = date.getFullYear();
    const m = String(date.getMonth() + 1).padStart(2, "0");
    const d = String(date.getDate()).padStart(2, "0");
    return y + "-" + m + "-" + d;
  }

  function setStatus(text, isError) {
    statusNode.textContent = text;
    statusNode.classList.toggle("status-error", Boolean(isError));
  }

  function generate() {
    const startRaw = document.getElementById("start-date").value;
    const days = Number(document.getElementById("days").value);
    const budget = Number(document.getElementById("budget").value);
    const people = Number(document.getElementById("people").value);
    if (!startRaw) {
      setStatus("请先选开始日期", true);
      return;
    }
    if (!(budget > 0) || !(people >= 1)) {
      setStatus("预算和人数要填正数", true);
      return;
    }
    const start = new Date(startRaw + "T00:00:00");
    const end = new Date(start.getTime() + (days - 1) * 86400000);

    // 偏好标签取所选景点标签的并集（最多 6 个）：用户挑了哪些景点，
    // 就用这些景点的属性当偏好，比让人再手选一遍更贴近「按景点生成」。
    const tags = [];
    pois.forEach(function (poi) {
      if (!picked.has(poi.id)) return;
      (poi.tags || []).forEach(function (tag) {
        if (tags.indexOf(tag) < 0 && tags.length < 6) tags.push(tag);
      });
    });

    const body = {
      destCity: city,
      startDate: isoDate(start),
      endDate: isoDate(end),
      budget: budget,
      partySize: people,
      preferenceTags: tags,
      mustVisit: Array.from(picked),
      variantCount: 2,
    };

    generateBtn.disabled = true;
    setStatus("正在按你选的 " + picked.size + " 个景点排行程…", false);
    fetch("/api/itineraries/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    })
      .then(function (resp) {
        return resp.json().then(function (data) {
          return { status: resp.status, data: data };
        });
      })
      .then(function (result) {
        if (result.data && result.data.code === "OK" && result.data.data.itineraries.length) {
          const first = result.data.data.itineraries[0];
          setStatus("已生成 " + result.data.data.itineraries.length + " 套方案，正在打开…", false);
          window.location.href = "/itineraries/" + first.id;
          return;
        }
        const message = (result.data && result.data.message) || "生成失败，请调整条件后重试";
        const details = (result.data && result.data.details) || [];
        setStatus(details.length ? message + "（" + details.map(function (d) {
          return d.message || d.field;
        }).join("；") + "）" : message, true);
        generateBtn.disabled = false;
      })
      .catch(function () {
        setStatus("网络异常，生成请求没有发出去", true);
        generateBtn.disabled = false;
      });
  }

  /* ---------------- 切城市 ---------------- */
  function loadCity(name) {
    setStatus("正在加载 " + name + " 的景点…", false);
    fetch("/api/pois?city=" + encodeURIComponent(name))
      .then(function (resp) {
        return resp.json();
      })
      .then(function (data) {
        if (!data || data.code !== "OK") {
          setStatus("加载失败：" + ((data && data.message) || "未知错误"), true);
          return;
        }
        city = name;
        pois = data.data.items;
        picked.clear();
        currentDetailId = null;
        detailNode.hidden = true;
        refreshPickedUi();
        setStatus("", false);
        window.history.replaceState(null, "", "/explore?city=" + encodeURIComponent(name));
      })
      .catch(function () {
        setStatus("加载失败：网络异常", true);
      });
  }

  /* ---------------- 事件绑定 ---------------- */
  filtersNode.addEventListener("click", function (event) {
    const button = event.target.closest("[data-filter]");
    if (!button) return;
    filtersNode.querySelectorAll(".chip-btn").forEach(function (node) {
      node.classList.toggle("is-active", node === button);
    });
    currentFilter = button.dataset.filter;
    renderList();
    renderMarkers(true);
  });

  searchNode.addEventListener("input", function () {
    currentKeyword = searchNode.value.trim();
    renderList();
    renderMarkers(true);
  });

  detailPick.addEventListener("click", function () {
    if (currentDetailId == null) return;
    togglePick(currentDetailId, !picked.has(currentDetailId));
  });

  document.getElementById("detail-close").addEventListener("click", function () {
    detailNode.hidden = true;
    currentDetailId = null;
    renderList();
  });

  generateBtn.addEventListener("click", generate);

  citySelect.addEventListener("change", function () {
    loadCity(citySelect.value);
  });

  renderList();
  renderMarkers(true);
  // 让地图容器在布局稳定后再算一次尺寸，否则侧栏宽度变化时瓦片会留白
  window.setTimeout(function () {
    map.invalidateSize();
  }, 200);
})();
