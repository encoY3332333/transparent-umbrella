/* 地图选点页：Leaflet 打点 + 景点详情 + 勾选后直接生成行程 + 自己添加景点。
   数据由服务端以 JSON 内嵌（#poi-data），切城市/增删景点时重新请 /api/pois，
   因此断网也能用：点位、详情、生成都在本机完成（底图瓦片除外）。 */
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
  const addBtn = document.getElementById("add-poi");
  const addHint = document.getElementById("add-hint");
  const addDialog = document.getElementById("add-dialog");
  const addForm = document.getElementById("add-form");
  const addCoord = document.getElementById("add-coord");
  const addStatus = document.getElementById("add-status");
  const addName = document.getElementById("add-name");

  const picked = new Set();
  const markers = new Map();
  let currentFilter = "all";
  let currentKeyword = "";
  let currentDetailId = null;
  let addMode = false;
  let pendingPoint = null;

  /* ---------------- 本地记住勾选（刷新/返回不丢） ---------------- */
  function picksKey(name) {
    return "smarttrip.explore.picks." + name;
  }

  function savePicks() {
    try {
      window.sessionStorage.setItem(picksKey(city), JSON.stringify(Array.from(picked)));
    } catch (err) {
      /* 隐私模式下 sessionStorage 可能不可写，记住与否不影响主流程 */
    }
  }

  function restorePicks() {
    let ids = [];
    try {
      ids = JSON.parse(window.sessionStorage.getItem(picksKey(city)) || "[]");
    } catch (err) {
      ids = [];
    }
    if (!Array.isArray(ids)) return;
    const known = new Set(pois.map(function (poi) {
      return poi.id;
    }));
    ids.forEach(function (id) {
      if (known.has(id)) picked.add(id);
    });
  }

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
        color: poi.custom ? "#a855f7" : "#fff",
        weight: 2,
        fillColor: picked.has(poi.id) ? "#f97316" : COLORS[poi.category] || "#2563eb",
        fillOpacity: 0.9,
      });
      marker.bindTooltip(poi.name, { direction: "top" });
      marker.on("click", function () {
        if (addMode) return;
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
      const nameNode = main.querySelector(".poi-item-name");
      nameNode.textContent = poi.name;
      if (poi.custom) {
        const badge = document.createElement("span");
        badge.className = "poi-tag";
        badge.textContent = "我加的";
        nameNode.appendChild(badge);
      }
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
      if (poi.custom) {
        const del = document.createElement("button");
        del.type = "button";
        del.className = "icon-btn poi-del";
        del.title = "删除自己添加的这个景点";
        del.setAttribute("aria-label", "删除 " + poi.name);
        del.textContent = "✕";
        del.addEventListener("click", function () {
          removeCustom(poi);
        });
        item.appendChild(del);
      }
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
    if (poi.custom) chips.unshift("我加的");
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
    savePicks();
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

  /* 统一带超时的 JSON 请求：网络卡住时给用户一句人话，而不是干等转圈。 */
  function requestJson(url, options, timeoutMs) {
    const controller = new AbortController();
    const timer = window.setTimeout(function () {
      controller.abort();
    }, timeoutMs || 60000);
    const config = Object.assign({ signal: controller.signal }, options || {});
    return fetch(url, config)
      .then(function (resp) {
        return resp.json().then(function (data) {
          return { status: resp.status, data: data };
        });
      })
      .finally(function () {
        window.clearTimeout(timer);
      });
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
    requestJson("/api/itineraries/generate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }, 90000)
      .then(function (result) {
        if (result.data && result.data.code === "OK" && result.data.data.itineraries.length) {
          const plans = result.data.data.itineraries;
          const first = plans[0];
          setStatus("已生成 " + plans.length + " 套方案，正在打开…", false);
          window.location.href = "/itineraries/" + first.id;
          // 导航被拦截（或用户点了停止）时不要永远卡在「正在打开」
          window.setTimeout(function () {
            generateBtn.disabled = false;
          }, 4000);
          return;
        }
        const message = (result.data && result.data.message) || "生成失败，请调整条件后重试";
        const details = (result.data && result.data.details) || [];
        setStatus(details.length ? message + "（" + details.map(function (d) {
          return d.message || d.field;
        }).join("；") + "）" : message, true);
        generateBtn.disabled = false;
      })
      .catch(function (err) {
        if (err && err.name === "AbortError") {
          setStatus("生成超时了：可能是选择的景点太多，减少几个或减少天数再试", true);
        } else {
          setStatus("网络异常，生成请求没有发出去", true);
        }
        generateBtn.disabled = false;
      });
  }

  /* ---------------- 切城市与刷新 ---------------- */
  function applyPois(data) {
    pois = data.data.items;
    currentDetailId = null;
    detailNode.hidden = true;
    // 勾选里可能存在已被删掉的景点，按最新列表过滤一遍
    const known = new Set(pois.map(function (poi) {
      return poi.id;
    }));
    Array.from(picked).forEach(function (id) {
      if (!known.has(id)) picked.delete(id);
    });
    savePicks();
    refreshPickedUi();
  }

  function loadCity(name) {
    setStatus("正在加载 " + name + " 的景点…", false);
    requestJson("/api/pois?city=" + encodeURIComponent(name), {}, 15000)
      .then(function (data) {
        if (!data || data.data.code !== "OK") {
          setStatus("加载失败：" + ((data && data.data && data.data.message) || "未知错误"), true);
          return;
        }
        city = name;
        picked.clear();
        applyPois(data.data);
        setStatus("", false);
        renderMarkers(true);
        window.history.replaceState(null, "", "/explore?city=" + encodeURIComponent(name));
      })
      .catch(function () {
        setStatus("加载失败：网络异常", true);
      });
  }

  function reloadCurrentCity() {
    return requestJson("/api/pois?city=" + encodeURIComponent(city), {}, 15000).then(function (data) {
      if (data && data.data.code === "OK") {
        applyPois(data.data);
        renderMarkers(false);
      }
    });
  }

  /* ---------------- 添加自己的景点 ---------------- */
  function setAddMode(on) {
    addMode = on;
    addHint.hidden = !on;
    addBtn.classList.toggle("is-active", on);
    addBtn.textContent = on ? "点地图选位置…" : "＋ 添加景点";
    document.getElementById("poi-map").classList.toggle("is-picking", on);
    if (!on) {
      pendingPoint = null;
    }
  }

  map.on("click", function (event) {
    if (!addMode) return;
    pendingPoint = event.latlng;
    addCoord.textContent = pendingPoint.lat.toFixed(5) + ", " + pendingPoint.lng.toFixed(5);
    addStatus.textContent = "";
    addName.value = "";
    addForm.querySelectorAll('input[type="checkbox"]').forEach(function (box) {
      box.checked = false;
    });
    addDialog.showModal();
  });

  addBtn.addEventListener("click", function () {
    setAddMode(!addMode);
  });

  document.addEventListener("keydown", function (event) {
    if (event.key === "Escape" && addMode) setAddMode(false);
  });

  function closeAddDialog() {
    if (addDialog.open) addDialog.close();
    setAddMode(false);
  }

  document.getElementById("add-cancel").addEventListener("click", closeAddDialog);
  addDialog.addEventListener("cancel", function () {
    setAddMode(false);
  });

  document.getElementById("add-save").addEventListener("click", function () {
    if (!pendingPoint) {
      setAddMode(true);
      return;
    }
    const name = addName.value.trim();
    if (!name) {
      addStatus.textContent = "先给这个景点起个名字";
      addName.focus();
      return;
    }
    const tags = Array.from(addForm.querySelectorAll('input[type="checkbox"]:checked')).map(
      function (box) {
        return box.value;
      }
    );
    const body = {
      city: city,
      name: name,
      category: document.getElementById("add-category").value,
      lat: pendingPoint.lat,
      lng: pendingPoint.lng,
      price: Number(document.getElementById("add-price").value) || 0,
      durationMinutes: Number(document.getElementById("add-duration").value) || 90,
      openTime: document.getElementById("add-open").value || "09:00",
      closeTime: document.getElementById("add-close").value || "18:00",
      tags: tags,
      intro: document.getElementById("add-intro").value.trim(),
    };
    const saveBtn = document.getElementById("add-save");
    saveBtn.disabled = true;
    addStatus.textContent = "正在保存…";
    requestJson("/api/pois/custom", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }, 20000)
      .then(function (result) {
        if (result.data && result.data.code === "OK") {
          const created = result.data.data;
          picked.add(created.id);
          closeAddDialog();
          return reloadCurrentCity().then(function () {
            renderMarkers(false);
            openDetail(created.id);
            setStatus("已添加「" + created.name + "」，并放进想去清单", false);
          });
        }
        const details = (result.data && result.data.details) || [];
        addStatus.textContent =
          (result.data && result.data.message) || "保存失败，请检查填写内容";
        if (details.length) {
          addStatus.textContent += "（" + details.map(function (d) {
            return d.message || d.field;
          }).join("；") + "）";
        }
      })
      .catch(function (err) {
        addStatus.textContent =
          err && err.name === "AbortError" ? "保存超时了，稍后再试" : "网络异常，保存没有成功";
      })
      .finally(function () {
        saveBtn.disabled = false;
      });
  });

  function removeCustom(poi) {
    if (!window.confirm("删除「" + poi.name + "」？已经生成的行程不受影响。")) return;
    requestJson("/api/pois/custom/" + poi.id, { method: "DELETE" }, 15000)
      .then(function (result) {
        if (result.data && result.data.code === "OK") {
          picked.delete(poi.id);
          return reloadCurrentCity().then(function () {
            renderMarkers(false);
            setStatus("已删除「" + poi.name + "」", false);
          });
        }
        setStatus((result.data && result.data.message) || "删除失败", true);
      })
      .catch(function () {
        setStatus("网络异常，删除没有成功", true);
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

  // 从结果页按「返回」时浏览器常常直接复用内存里的页面（bfcache）：
  // 按钮还停在上次「正在打开…」的按下状态，看起来就像卡死了。
  // 这里把状态复位，勾选保留（sessionStorage 里也有一份）。
  window.addEventListener("pageshow", function (event) {
    if (!event.persisted) return;
    setAddMode(false);
    setStatus("", false);
    generateBtn.disabled = picked.size === 0;
    map.invalidateSize();
  });

  restorePicks();
  renderList();
  renderMarkers(true);
  refreshPickedUi();
  // 让地图容器在布局稳定后再算一次尺寸，否则侧栏宽度变化时瓦片会留白
  window.setTimeout(function () {
    map.invalidateSize();
  }, 200);
})();
