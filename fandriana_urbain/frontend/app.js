(function () {
  "use strict";

  const DISTRICT_CENTER = [47.43, -20.26];
  const DISTRICT_ZOOM = 10.6;
  const HOUSE_DETAIL_MIN_ZOOM = 13.0;
  const WRITE_ROLES = new Set(["super_admin", "chef_district", "maire", "chef_fokontany", "agent_terrain"]);
  const AUDIT_ROLES = new Set(["super_admin", "chef_district", "maire"]);

  const COLOR_SCHEMES = {
    verification_status: {
      expr: [
        "match",
        ["get", "verification_status"],
        "verifie_terrain", "#15803D",
        "en_verification", "#D97706",
        "#71717A",
      ],
      legend: [
        ["#15803D", "Vérifié terrain (certifié)"],
        ["#D97706", "En cours de vérification"],
        ["#71717A", "Estimé — À vérifier sur le terrain"],
      ],
    },
    alert_level: {
      expr: ["match", ["get", "alert_level"], "alerte", "#B91C1C", "vigilance", "#D97706", "#15803D"],
      legend: [
        ["#15803D", "Normal (situation maîtrisée)"],
        ["#D97706", "Vigilance (pente ou suivi)"],
        ["#B91C1C", "Alerte active (intervention requise)"],
      ],
    },
    usage_type: {
      expr: [
        "match",
        ["get", "usage_type"],
        "habitation", "#3F3F46",
        "commerce", "#6D28D9",
        "equipement_public", "#1D4ED8",
        "mixte", "#0F766E",
        "en_construction", "#B45309",
        "#A1A1AA",
      ],
      legend: [
        ["#3F3F46", "Habitation"],
        ["#6D28D9", "Commerce"],
        ["#1D4ED8", "Équipement public"],
        ["#0F766E", "Usage mixte"],
        ["#B45309", "En construction"],
        ["#A1A1AA", "Vacant"],
      ],
    },
    water_status: {
      expr: ["match", ["get", "water_status"], "jirama", "#1D4ED8", "borne_puits", "#0EA5E9", "#B91C1C"],
      legend: [
        ["#1D4ED8", "Branchement JIRAMA"],
        ["#0EA5E9", "Borne fontaine / Puits"],
        ["#B91C1C", "Sans accès eau potable"],
      ],
    },
    electricity_status: {
      expr: ["match", ["get", "electricity_status"], "jirama", "#15803D", "solaire", "#D97706", "#71717A"],
      legend: [
        ["#15803D", "Réseau JIRAMA"],
        ["#D97706", "Installation solaire"],
        ["#71717A", "Sans électricité"],
      ],
    },
    building_condition: {
      expr: [
        "match",
        ["get", "building_condition"],
        "bon", "#15803D",
        "moyen", "#0EA5E9",
        "a_rehabiliter", "#D97706",
        "#B91C1C",
      ],
      legend: [
        ["#15803D", "Bon état"],
        ["#0EA5E9", "État moyen"],
        ["#D97706", "À réhabiliter"],
        ["#B91C1C", "Zone à risque (pente/sinistre)"],
      ],
    },
    tax_status: {
      expr: ["match", ["get", "tax_status"], "a_jour", "#15803D", "en_retard", "#B91C1C", "#6D28D9"],
      legend: [
        ["#15803D", "IFPB à jour"],
        ["#B91C1C", "IFPB en retard"],
        ["#6D28D9", "Exonéré (public)"],
      ],
    },
  };

  let currentUser = null;
  let map = null;
  let sseSource = null;
  let visibleHousesGeoJson = { type: "FeatureCollection", features: [] };
  let communeMarkers = [];
  let communesStatsCache = [];
  let selectedHouseId = null;
  let createMode = false;
  let pendingCreateCoords = null;
  let viewportTimer = null;
  let searchTimer = null;

  const loginOverlay = document.getElementById("loginOverlay");
  const loginForm = document.getElementById("loginForm");
  const loginError = document.getElementById("loginError");
  const auditOverlay = document.getElementById("auditOverlay");
  const auditList = document.getElementById("auditList");
  const openAuditBtn = document.getElementById("openAuditBtn");
  const userBar = document.getElementById("userBar");
  const userDisplay = document.getElementById("userDisplay");
  const userRoleBadge = document.getElementById("userRoleBadge");
  const logoutBtn = document.getElementById("logoutBtn");

  const drawer = document.getElementById("houseDrawer");
  const drawerTitle = document.getElementById("drawerTitle");
  const drawerSubtitle = document.getElementById("drawerSubtitle");
  const houseQualityBanner = document.getElementById("houseQualityBanner");
  const houseMetaBox = document.getElementById("houseMetaBox");
  const houseHistory = document.getElementById("houseHistory");
  const eventSection = document.getElementById("eventSection");
  const liveFeed = document.getElementById("liveFeed");
  const legendList = document.getElementById("legendList");
  const colorMode = document.getElementById("colorMode");
  const searchInput = document.getElementById("searchInput");
  const filterCommune = document.getElementById("filterCommune");
  const filterFokontany = document.getElementById("filterFokontany");
  const filterAlert = document.getElementById("filterAlert");
  const addHouseModeBtn = document.getElementById("addHouseModeBtn");
  const addBanner = document.getElementById("addBanner");
  const liveDot = document.getElementById("liveDot");
  const liveText = document.getElementById("liveText");
  const toastEl = document.getElementById("toast");

  function showToast(msg) {
    toastEl.textContent = msg;
    toastEl.hidden = false;
    setTimeout(() => {
      toastEl.hidden = true;
    }, 3400);
  }

  async function apiJson(url, opts) {
    const reqOpts = Object.assign({}, opts || {});
    const method = (reqOpts.method || "GET").toUpperCase();
    reqOpts.headers = Object.assign({}, reqOpts.headers || {});
    if (method !== "GET" && method !== "HEAD" && currentUser && currentUser.csrf_token) {
      reqOpts.headers["X-CSRF-Token"] = currentUser.csrf_token;
    }

    const resp = await fetch(url, reqOpts);
    if (resp.status === 401 && url !== "/api/auth/login") {
      showLoginModal("Session expirée. Veuillez vous reconnecter.");
      throw new Error("Authentification requise");
    }
    if (!resp.ok) {
      let detail = "Erreur HTTP " + resp.status;
      try {
        const errBody = await resp.json();
        if (errBody.detail) detail = String(errBody.detail);
      } catch (e) {
        // ignore
      }
      throw new Error(detail);
    }
    return resp.json();
  }

  function showLoginModal(errMsg) {
    if (sseSource) {
      sseSource.close();
      sseSource = null;
    }
    loginOverlay.hidden = false;
    if (errMsg) {
      loginError.textContent = errMsg;
      loginError.hidden = false;
    } else {
      loginError.hidden = true;
    }
  }

  function applyUserSessionUi(user) {
    currentUser = user;
    userDisplay.textContent = user.full_name + " ";
    userRoleBadge.textContent = user.role;
    userBar.hidden = false;
    openAuditBtn.hidden = !AUDIT_ROLES.has(user.role);

    const canWrite = WRITE_ROLES.has(user.role);
    addHouseModeBtn.hidden = !canWrite;
    document.getElementById("saveHouseBtn").hidden = !canWrite;
    document.getElementById("verifyRow").hidden = !canWrite;
    eventSection.hidden = !canWrite;
    loginOverlay.hidden = true;
  }

  function updateStatsUi(stats) {
    document.getElementById("kpiTotal").textContent = stats.total_houses.toLocaleString("fr-FR");
    document.getElementById("kpiVerified").textContent = (stats.verified_count || 0).toLocaleString("fr-FR");
    document.getElementById("kpiUnverified").textContent = (stats.unverified_count || 0).toLocaleString("fr-FR");
    document.getElementById("kpiAlerts").textContent = stats.active_alerts.toLocaleString("fr-FR");
    document.getElementById("kpiVigilance").textContent = stats.vigilance_count.toLocaleString("fr-FR");
    document.getElementById("kpiOccupants").textContent = stats.total_occupants.toLocaleString("fr-FR");

    if (stats.communes && stats.communes.length) {
      communesStatsCache = stats.communes;
      const curCom = filterCommune.value;
      const comOpts = [new Option("Toutes les communes accessibles", "")];
      stats.communes.forEach((c) => {
        comOpts.push(new Option(c.commune + " (" + c.count.toLocaleString("fr-FR") + ")", c.commune));
      });
      filterCommune.replaceChildren(...comOpts);
      filterCommune.value = curCom;
    }

    const curFkt = filterFokontany.value;
    const fktOpts = [new Option("Tous", "")];
    (stats.fokontany || []).forEach((f) => {
      fktOpts.push(new Option(f.fokontany + " (" + f.count + ")", f.fokontany));
    });
    filterFokontany.replaceChildren(...fktOpts);
    filterFokontany.value = curFkt;
  }

  function renderLegend(modeKey) {
    const scheme = COLOR_SCHEMES[modeKey] || COLOR_SCHEMES.verification_status;
    const nodes = scheme.legend.map(([hex, label]) => {
      const row = document.createElement("div");
      row.className = "legend-item";
      const dot = document.createElement("span");
      dot.className = "legend-dot";
      dot.style.backgroundColor = hex;
      const txt = document.createElement("span");
      txt.textContent = label;
      row.appendChild(dot);
      row.appendChild(txt);
      return row;
    });
    legendList.replaceChildren(...nodes);
  }

  function buildEventNode(ev, clickableHouse) {
    const card = document.createElement("div");
    card.className = "feed-item";

    const meta = document.createElement("div");
    meta.className = "feed-meta";

    const title = document.createElement("span");
    const loc = [ev.commune, ev.fokontany].filter(Boolean).join(" / ");
    title.textContent = ev.house_id + (loc ? " • " + loc : "");

    const badge = document.createElement("span");
    badge.className = "badge badge-" + (ev.severity || "normal");
    badge.textContent = ev.event_type;

    meta.appendChild(title);
    meta.appendChild(badge);

    const desc = document.createElement("p");
    desc.className = "feed-desc";
    desc.textContent = ev.description + " (" + ev.reporter + ")";

    card.appendChild(meta);
    card.appendChild(desc);

    if (clickableHouse) {
      card.addEventListener("click", () => {
        openHouseById(ev.house_id, true);
      });
    }
    return card;
  }

  function renderLiveFeed(events) {
    liveFeed.replaceChildren(...events.map((ev) => buildEventNode(ev, true)));
  }

  function renderHouseMeta(items) {
    const nodes = items.map(([k, v]) => {
      const div = document.createElement("div");
      const strong = document.createElement("strong");
      strong.textContent = k + ": ";
      div.appendChild(strong);
      div.appendChild(document.createTextNode(String(v)));
      return div;
    });
    houseMetaBox.replaceChildren(...nodes);
  }

  function updateQualityBanner(h) {
    if (h.verification_status === "verifie_terrain") {
      houseQualityBanner.className = "quality-banner quality-verified";
      const by = h.verified_by_username ? " par " + h.verified_by_username : "";
      const dt = h.verified_at ? " le " + h.verified_at.slice(0, 10) : "";
      houseQualityBanner.textContent = "Vérifié terrain" + by + dt + " — Source : " + (h.data_source || "terrain");
    } else {
      houseQualityBanner.className = "quality-banner quality-estimated";
      houseQualityBanner.textContent =
        "Estimé — À vérifier sur le terrain (source : " +
        (h.data_source || "open_buildings_v3") +
        " ; attributs par défaut non certifiés)";
    }
  }

  function fillHouseForm(h) {
    document.getElementById("fName").value = h.name || "";
    document.getElementById("fCommune").value = h.commune || "Fandriana";
    document.getElementById("fFokontany").value = h.fokontany || "Centre Fandriana";
    document.getElementById("fAddress").value = h.address || "";
    document.getElementById("fUsage").value = h.usage_type || "habitation";
    document.getElementById("fCondition").value = h.building_condition || "bon";
    document.getElementById("fOccupants").value = h.occupants ?? 0;
    document.getElementById("fLevels").value = h.levels ?? 1;
    document.getElementById("fOwner").value = h.owner_name || "";
    document.getElementById("fPhone").value = h.phone || "";
    document.getElementById("fWater").value = h.water_status || "borne_puits";
    document.getElementById("fElec").value = h.electricity_status || "solaire";
    document.getElementById("fSanitation").value = h.sanitation_status || "basique";
    document.getElementById("fTax").value = h.tax_status || "a_jour";
    document.getElementById("fAlert").value = h.alert_level || "normal";
    document.getElementById("fNotes").value = h.notes || "";
    document.getElementById("fVerifyNow").checked = h.verification_status === "verifie_terrain";
  }

  async function openHouseById(houseId, fly) {
    const h = await apiJson("/api/houses/" + encodeURIComponent(houseId));
    selectedHouseId = h.id;
    pendingCreateCoords = null;
    drawerSubtitle.textContent = "Fiche Maison — " + h.commune;
    drawerTitle.textContent = h.id + (h.name ? " — " + h.name : "");
    updateQualityBanner(h);
    renderHouseMeta([
      ["Commune", h.commune],
      ["Fokontany", h.fokontany],
      ["Surface", h.area_m2 + " m²"],
      ["Altitude", h.elevation_m + " m"],
      ["Pente", h.slope_deg + "°"],
      ["Lon/Lat", h.lon.toFixed(5) + ", " + h.lat.toFixed(5)],
    ]);
    fillHouseForm(h);
    const canWrite = currentUser && WRITE_ROLES.has(currentUser.role);
    eventSection.hidden = !canWrite;
    houseHistory.replaceChildren(...(h.events || []).map((ev) => buildEventNode(ev, false)));
    drawer.hidden = false;

    if (map && map.getLayer("houses-selected")) {
      map.setFilter("houses-selected", ["==", ["get", "id"], h.id]);
    }
    if (fly && map) {
      map.flyTo({ center: [h.lon, h.lat], zoom: 16.5, duration: 750 });
    }
  }

  function openNewHouseDrawer(lng, lat) {
    selectedHouseId = null;
    pendingCreateCoords = { lon: lng, lat: lat };
    drawerSubtitle.textContent = "Nouvelle construction terrain";
    drawerTitle.textContent = "Nouvelle maison";
    houseQualityBanner.className = "quality-banner quality-verified";
    houseQualityBanner.textContent = "Saisie directe terrain — Prête pour certification";
    renderHouseMeta([
      ["Lon", lng.toFixed(5)],
      ["Lat", lat.toFixed(5)],
      ["Emprise", "~81 m² (auto)"],
      ["Mode", "Création directe"],
    ]);
    fillHouseForm({
      commune: filterCommune.value || "Fandriana",
      fokontany: filterFokontany.value || "Centre Fandriana",
      usage_type: "habitation",
      building_condition: "bon",
      occupants: 4,
      levels: 1,
      water_status: "borne_puits",
      electricity_status: "solaire",
      sanitation_status: "basique",
      tax_status: "a_jour",
      alert_level: "normal",
      verification_status: "verifie_terrain",
    });
    eventSection.hidden = true;
    drawer.hidden = false;
  }

  function renderCommuneMarkers() {
    communeMarkers.forEach((m) => m.remove());
    communeMarkers = [];
    if (!map) return;

    communesStatsCache.forEach((c) => {
      if (c.center_lon == null || c.center_lat == null) return;
      const el = document.createElement("button");
      el.type = "button";
      el.className = "commune-marker";
      el.textContent = c.commune + " (" + c.count.toLocaleString("fr-FR") + ")";
      el.addEventListener("click", () => {
        filterCommune.value = c.commune;
        refreshStatsForCommune(c.commune);
        map.flyTo({ center: [c.center_lon, c.center_lat], zoom: 14.5, duration: 850 });
      });
      const mk = new maplibregl.Marker({ element: el, anchor: "center" })
        .setLngLat([c.center_lon, c.center_lat])
        .addTo(map);
      communeMarkers.push(mk);
    });
    updateMarkerVisibility();
  }

  function updateMarkerVisibility() {
    if (!map) return;
    const z = map.getZoom();
    const showOverview = z < HOUSE_DETAIL_MIN_ZOOM;
    communeMarkers.forEach((m) => {
      m.getElement().style.display = showOverview ? "" : "none";
    });
  }

  async function refreshViewportHouses() {
    if (!map || !map.getSource("houses") || !currentUser) return;
    updateMarkerVisibility();

    const z = map.getZoom();
    const q = searchInput.value.trim();

    if (z < HOUSE_DETAIL_MIN_ZOOM && !q) {
      visibleHousesGeoJson = { type: "FeatureCollection", features: [] };
      map.getSource("houses").setData(visibleHousesGeoJson);
      document.getElementById("cursorCoords").textContent =
        "Zoom " + z.toFixed(1) + " — Zoomez (>= 13) ou cliquez sur une commune";
      return;
    }

    const params = new URLSearchParams();
    params.set("limit", "6000");
    if (filterCommune.value) params.set("commune", filterCommune.value);
    if (filterFokontany.value) params.set("fokontany", filterFokontany.value);
    if (filterAlert.value) params.set("alert_level", filterAlert.value);
    if (q) {
      params.set("search", q);
    } else {
      const b = map.getBounds();
      params.set(
        "bbox",
        [b.getWest().toFixed(5), b.getSouth().toFixed(5), b.getEast().toFixed(5), b.getNorth().toFixed(5)].join(",")
      );
    }

    const fc = await apiJson("/api/houses.geojson?" + params.toString());
    visibleHousesGeoJson = fc;
    map.getSource("houses").setData(visibleHousesGeoJson);
  }

  function scheduleViewportRefresh() {
    clearTimeout(viewportTimer);
    viewportTimer = setTimeout(() => {
      refreshViewportHouses().catch(() => {});
    }, 180);
  }

  async function refreshStatsForCommune(communeName) {
    const url = communeName ? "/api/stats?commune=" + encodeURIComponent(communeName) : "/api/stats";
    const st = await apiJson(url);
    updateStatsUi(st);
  }

  function upsertHouseInVisible(houseObj) {
    const geom = houseObj.geometry;
    const props = Object.assign({}, houseObj);
    delete props.geometry;
    delete props.events;
    const feat = { type: "Feature", id: houseObj.id, properties: props, geometry: geom };

    const idx = visibleHousesGeoJson.features.findIndex((f) => f.properties.id === houseObj.id);
    if (idx >= 0) {
      visibleHousesGeoJson.features[idx] = feat;
    } else if (map && map.getZoom() >= HOUSE_DETAIL_MIN_ZOOM) {
      visibleHousesGeoJson.features.push(feat);
    }
    if (map && map.getSource("houses")) {
      map.getSource("houses").setData(visibleHousesGeoJson);
    }
  }

  function setCreateMode(enabled) {
    createMode = enabled;
    addBanner.hidden = !enabled;
    if (map) {
      map.getCanvas().style.cursor = enabled ? "crosshair" : "";
    }
  }

  function connectRealtimeStream() {
    if (sseSource) sseSource.close();
    sseSource = new EventSource("/api/stream");
    sseSource.addEventListener("connected", () => {
      liveDot.classList.remove("offline");
      liveText.textContent = "En direct — PostGIS + RBAC (SSE)";
    });
    sseSource.onerror = () => {
      liveDot.classList.add("offline");
      liveText.textContent = "Reconnexion temps réel...";
    };

    const onUpdate = (ev) => {
      const payload = JSON.parse(ev.data);
      if (payload.stats && !filterCommune.value) updateStatsUi(payload.stats);
      if (payload.house) {
        upsertHouseInVisible(payload.house);
        if (selectedHouseId && payload.house.id === selectedHouseId) {
          openHouseById(selectedHouseId, false).catch(() => {});
        }
      }
      if (payload.event) {
        apiJson("/api/events?limit=35").then(renderLiveFeed).catch(() => {});
      }
    };

    sseSource.addEventListener("house_created", onUpdate);
    sseSource.addEventListener("house_updated", onUpdate);
    sseSource.addEventListener("house_event", onUpdate);
  }

  async function initMapAndData() {
    renderLegend(colorMode.value);

    const [stats, recentEvents] = await Promise.all([
      apiJson("/api/stats"),
      apiJson("/api/events?limit=35"),
    ]);

    updateStatsUi(stats);
    renderLiveFeed(recentEvents);

    if (!map) {
      const isDark =
        document.documentElement.getAttribute("data-theme") === "dark" ||
        (!document.documentElement.getAttribute("data-theme") &&
          window.matchMedia("(prefers-color-scheme: dark)").matches);

      map = new maplibregl.Map({
        container: "map",
        center: DISTRICT_CENTER,
        zoom: DISTRICT_ZOOM,
        pitch: 18,
        style: {
          version: 8,
          sources: {
            "terrain-tiles": {
              type: "raster",
              tiles: ["./data/tiles/{z}/{x}/{y}.png"],
              tileSize: 256,
              scheme: "xyz",
              minzoom: 10,
              maxzoom: 13,
            },
            communes: { type: "geojson", data: "./data/communes.geojson" },
            roads: { type: "geojson", data: "./data/roads.geojson" },
            waterways: { type: "geojson", data: "./data/waterways.geojson" },
            amenities: { type: "geojson", data: "./data/amenities.geojson" },
            houses: { type: "geojson", data: visibleHousesGeoJson },
          },
          layers: [
            {
              id: "bg",
              type: "background",
              paint: { "background-color": isDark ? "#1C1C1F" : "#EEF1EA" },
            },
            {
              id: "relief-bg",
              type: "raster",
              source: "terrain-tiles",
              paint: { "raster-opacity": isDark ? 0.45 : 0.92 },
            },
            {
              id: "communes-fill",
              type: "fill",
              source: "communes",
              paint: { "fill-color": "#3F3F46", "fill-opacity": 0.04 },
            },
            {
              id: "communes-line",
              type: "line",
              source: "communes",
              paint: {
                "line-color": isDark ? "#A1A1AA" : "#27272A",
                "line-width": 1.6,
                "line-dasharray": [4, 2],
              },
            },
            {
              id: "waterways-line",
              type: "line",
              source: "waterways",
              paint: { "line-color": "#2563EB", "line-width": 1.7, "line-opacity": 0.72 },
            },
            {
              id: "roads-casing",
              type: "line",
              source: "roads",
              paint: { "line-color": "#FFFFFF", "line-width": 3.4, "line-opacity": 0.8 },
            },
            {
              id: "roads-line",
              type: "line",
              source: "roads",
              paint: { "line-color": "#71717A", "line-width": 1.7 },
            },
            {
              id: "houses-fill",
              type: "fill",
              source: "houses",
              paint: {
                "fill-color": COLOR_SCHEMES[colorMode.value].expr,
                "fill-opacity": 0.88,
              },
            },
            {
              id: "houses-outline",
              type: "line",
              source: "houses",
              paint: { "line-color": "#18181B", "line-width": 0.65, "line-opacity": 0.6 },
            },
            {
              id: "houses-selected",
              type: "line",
              source: "houses",
              filter: ["==", ["get", "id"], ""],
              paint: { "line-color": "#6D28D9", "line-width": 3.2 },
            },
            {
              id: "amenities-pt",
              type: "circle",
              source: "amenities",
              filter: ["!=", ["get", "place"], ""],
              paint: {
                "circle-radius": 4.2,
                "circle-color": "#18181B",
                "circle-stroke-width": 1.4,
                "circle-stroke-color": "#FFFFFF",
              },
            },
          ],
        },
      });

      map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
      map.addControl(new maplibregl.ScaleControl({ maxWidth: 120, unit: "metric" }), "bottom-right");

      map.on("moveend", scheduleViewportRefresh);
      map.on("zoomend", scheduleViewportRefresh);

      map.on("mousemove", (e) => {
        if (map.getZoom() >= HOUSE_DETAIL_MIN_ZOOM) {
          document.getElementById("cursorCoords").textContent =
            "Lon: " + e.lngLat.lng.toFixed(5) + " • Lat: " + e.lngLat.lat.toFixed(5) +
            " | " + visibleHousesGeoJson.features.length + " maisons affichées";
        }
      });

      map.on("click", (e) => {
        if (createMode) {
          setCreateMode(false);
          openNewHouseDrawer(e.lngLat.lng, e.lngLat.lat);
          return;
        }
        const hits = map.queryRenderedFeatures(e.point, { layers: ["houses-fill"] });
        if (hits.length) {
          openHouseById(hits[0].properties.id, false).catch((err) => showToast(err.message));
        }
      });

      map.on("mouseenter", "houses-fill", () => {
        if (!createMode) map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "houses-fill", () => {
        if (!createMode) map.getCanvas().style.cursor = "";
      });
    }

    renderCommuneMarkers();
    if (stats.communes && stats.communes.length === 1 && map) {
      const c0 = stats.communes[0];
      map.flyTo({ center: [c0.center_lon, c0.center_lat], zoom: 14.3, duration: 800 });
    }
    refreshViewportHouses().catch(() => {});
    connectRealtimeStream();
  }

  async function boot() {
    renderLegend(colorMode.value);
    try {
      const resp = await fetch("/api/auth/me");
      if (resp.ok) {
        const data = await resp.json();
        applyUserSessionUi(data.user);
        await initMapAndData();
      } else {
        showLoginModal(null);
      }
    } catch (e) {
      showLoginModal("Impossible de contacter le serveur.");
    }
  }

  loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    loginError.hidden = true;
    const username = document.getElementById("loginUsername").value.trim();
    const password = document.getElementById("loginPassword").value;
    try {
      const data = await apiJson("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      document.getElementById("loginPassword").value = "";
      applyUserSessionUi(data.user);
      await initMapAndData();
    } catch (err) {
      loginError.textContent = err.message;
      loginError.hidden = false;
    }
  });

  logoutBtn.addEventListener("click", async () => {
    try {
      await apiJson("/api/auth/logout", { method: "POST" });
    } catch (e) {
      // ignore
    }
    currentUser = null;
    userBar.hidden = true;
    drawer.hidden = true;
    showLoginModal(null);
  });

  openAuditBtn.addEventListener("click", async () => {
    try {
      const logs = await apiJson("/api/audit-logs?limit=60");
      const nodes = logs.map((lg) => {
        const card = document.createElement("div");
        card.className = "feed-item";
        const meta = document.createElement("div");
        meta.className = "feed-meta";
        const left = document.createElement("span");
        left.textContent = lg.action + " • " + lg.entity_type + " (" + lg.entity_id + ")";
        const right = document.createElement("span");
        right.className = "badge badge-normal";
        right.textContent = lg.username + " [" + lg.user_role + "]";
        meta.appendChild(left);
        meta.appendChild(right);

        const desc = document.createElement("p");
        desc.className = "feed-desc";
        desc.textContent = (lg.created_at || "").slice(0, 19).replace("T", " ") +
          (lg.diff_after ? " — " + JSON.stringify(lg.diff_after) : "");
        card.appendChild(meta);
        card.appendChild(desc);
        return card;
      });
      auditList.replaceChildren(...nodes);
      auditOverlay.hidden = false;
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("closeAuditBtn").addEventListener("click", () => {
    auditOverlay.hidden = true;
  });

  document.getElementById("themeToggle").addEventListener("click", () => {
    const root = document.documentElement;
    const cur = root.getAttribute("data-theme");
    const sysDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const next = cur === "dark" || (!cur && sysDark) ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try {
      localStorage.setItem("fandriana_theme", next);
    } catch (e) {
      // ignore
    }
    if (map && map.getLayer("relief-bg")) {
      map.setPaintProperty("relief-bg", "raster-opacity", next === "dark" ? 0.45 : 0.92);
      map.setPaintProperty("bg", "background-color", next === "dark" ? "#1C1C1F" : "#EEF1EA");
    }
  });

  colorMode.addEventListener("change", () => {
    const key = colorMode.value;
    renderLegend(key);
    if (map && map.getLayer("houses-fill")) {
      map.setPaintProperty("houses-fill", "fill-color", COLOR_SCHEMES[key].expr);
    }
  });

  filterCommune.addEventListener("change", async () => {
    const com = filterCommune.value;
    await refreshStatsForCommune(com);
    if (com) {
      const cStat = communesStatsCache.find((c) => c.commune === com);
      if (cStat && map) {
        map.flyTo({ center: [cStat.center_lon, cStat.center_lat], zoom: 14.3, duration: 850 });
      }
    } else if (map) {
      map.flyTo({ center: DISTRICT_CENTER, zoom: DISTRICT_ZOOM, duration: 850 });
    }
    refreshViewportHouses().catch(() => {});
  });

  filterFokontany.addEventListener("change", () => refreshViewportHouses().catch(() => {}));
  filterAlert.addEventListener("change", () => refreshViewportHouses().catch(() => {}));

  searchInput.addEventListener("input", () => {
    clearTimeout(searchTimer);
    searchTimer = setTimeout(async () => {
      const val = searchInput.value.trim();
      if (/^FDR-\d{4,}$/i.test(val)) {
        openHouseById(val.toUpperCase(), true).catch(() => {});
        return;
      }
      if (val.length >= 2) {
        const matches = await apiJson("/api/houses?search=" + encodeURIComponent(val) + "&limit=5");
        if (matches.length && map) {
          map.flyTo({ center: [matches[0].lon, matches[0].lat], zoom: 15.5, duration: 750 });
        }
      }
      refreshViewportHouses().catch(() => {});
    }, 280);
  });

  addHouseModeBtn.addEventListener("click", () => setCreateMode(!createMode));
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && createMode) setCreateMode(false);
  });

  document.getElementById("closeDrawerBtn").addEventListener("click", () => {
    drawer.hidden = true;
    selectedHouseId = null;
    if (map && map.getLayer("houses-selected")) {
      map.setFilter("houses-selected", ["==", ["get", "id"], ""]);
    }
  });

  document.getElementById("houseForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    const verifyChecked = document.getElementById("fVerifyNow").checked;
    const body = {
      name: document.getElementById("fName").value,
      commune: document.getElementById("fCommune").value,
      fokontany: document.getElementById("fFokontany").value,
      address: document.getElementById("fAddress").value,
      usage_type: document.getElementById("fUsage").value,
      building_condition: document.getElementById("fCondition").value,
      occupants: parseInt(document.getElementById("fOccupants").value || "0", 10),
      levels: parseInt(document.getElementById("fLevels").value || "1", 10),
      owner_name: document.getElementById("fOwner").value,
      phone: document.getElementById("fPhone").value,
      water_status: document.getElementById("fWater").value,
      electricity_status: document.getElementById("fElec").value,
      sanitation_status: document.getElementById("fSanitation").value,
      tax_status: document.getElementById("fTax").value,
      alert_level: document.getElementById("fAlert").value,
      notes: document.getElementById("fNotes").value,
      verify_now: verifyChecked,
    };

    try {
      if (selectedHouseId) {
        await apiJson("/api/houses/" + encodeURIComponent(selectedHouseId), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        showToast("Situation de " + selectedHouseId + " enregistrée (audit tracé).");
      } else if (pendingCreateCoords) {
        body.lon = pendingCreateCoords.lon;
        body.lat = pendingCreateCoords.lat;
        const created = await apiJson("/api/houses", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        showToast("Maison " + created.id + " enregistrée.");
        await openHouseById(created.id, false);
      }
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("eventForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!selectedHouseId) return;
    const payload = {
      event_type: document.getElementById("evType").value,
      severity: document.getElementById("evSeverity").value,
      reporter: document.getElementById("evReporter").value,
      description: document.getElementById("evDesc").value,
      update_house_alert: true,
    };
    try {
      await apiJson("/api/houses/" + encodeURIComponent(selectedHouseId) + "/events", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      document.getElementById("evDesc").value = "";
      showToast("Événement diffusé en temps réel pour " + selectedHouseId);
    } catch (err) {
      showToast(err.message);
    }
  });

  boot();
})();
