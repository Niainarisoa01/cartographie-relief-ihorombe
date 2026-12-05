(function () {
  "use strict";

  const app = window.SigApp;
  const { DISTRICT_CENTER, DISTRICT_ZOOM, HOUSE_DETAIL_MIN_ZOOM, COLOR_SCHEMES, state, dom, ui } = app;

  function updateMarkerVisibility() {
    if (!state.map) return;
    const z = state.map.getZoom();
    const showOverview = z < HOUSE_DETAIL_MIN_ZOOM;
    state.communeMarkers.forEach((m) => {
      m.getElement().style.display = showOverview ? "" : "none";
    });
  }

  async function refreshStatsForCommune(communeName) {
    const url = communeName ? "/api/stats?commune=" + encodeURIComponent(communeName) : "/api/stats";
    const st = await ui.apiJson(url);
    ui.updateStatsUi(st);
  }

  function renderCommuneMarkers() {
    state.communeMarkers.forEach((m) => m.remove());
    state.communeMarkers = [];
    if (!state.map) return;

    state.communesStatsCache.forEach((c) => {
      if (c.center_lon == null || c.center_lat == null) return;
      const el = document.createElement("button");
      el.type = "button";
      el.className = "commune-marker";
      el.textContent = c.commune + " (" + c.count.toLocaleString("fr-FR") + ")";
      el.addEventListener("click", () => {
        dom.filterCommune.value = c.commune;
        refreshStatsForCommune(c.commune);
        state.map.flyTo({ center: [c.center_lon, c.center_lat], zoom: 14.5, duration: 850 });
      });
      const mk = new maplibregl.Marker({ element: el, anchor: "center" })
        .setLngLat([c.center_lon, c.center_lat])
        .addTo(state.map);
      state.communeMarkers.push(mk);
    });
    updateMarkerVisibility();
  }

  async function refreshViewportHouses() {
    if (!state.map || !state.map.getSource("houses") || !state.currentUser) return;
    updateMarkerVisibility();

    const z = state.map.getZoom();
    const q = dom.searchInput.value.trim();

    if (z < HOUSE_DETAIL_MIN_ZOOM && !q) {
      state.visibleHousesGeoJson = { type: "FeatureCollection", features: [] };
      state.map.getSource("houses").setData(state.visibleHousesGeoJson);
      document.getElementById("cursorCoords").textContent =
        "Zoom " + z.toFixed(1) + " — Zoomez (>= 13) ou cliquez sur une commune";
      return;
    }

    const params = new URLSearchParams();
    params.set("limit", "6000");
    if (dom.filterCommune.value) params.set("commune", dom.filterCommune.value);
    if (dom.filterFokontany.value) params.set("fokontany", dom.filterFokontany.value);
    if (dom.filterAlert.value) params.set("alert_level", dom.filterAlert.value);
    if (q) {
      params.set("search", q);
    } else {
      const b = state.map.getBounds();
      params.set(
        "bbox",
        [b.getWest().toFixed(5), b.getSouth().toFixed(5), b.getEast().toFixed(5), b.getNorth().toFixed(5)].join(",")
      );
    }

    const fc = await ui.apiJson("/api/houses.geojson?" + params.toString());
    state.visibleHousesGeoJson = fc;
    state.map.getSource("houses").setData(state.visibleHousesGeoJson);
  }

  function scheduleViewportRefresh() {
    clearTimeout(state.viewportTimer);
    state.viewportTimer = setTimeout(() => {
      refreshViewportHouses().catch(() => {});
    }, 180);
  }

  function upsertHouseInVisible(houseObj) {
    const geom = houseObj.geometry;
    const props = Object.assign({}, houseObj);
    delete props.geometry;
    delete props.events;
    const feat = { type: "Feature", id: houseObj.id, properties: props, geometry: geom };

    const idx = state.visibleHousesGeoJson.features.findIndex((f) => f.properties.id === houseObj.id);
    if (idx >= 0) {
      state.visibleHousesGeoJson.features[idx] = feat;
    } else if (state.map && state.map.getZoom() >= HOUSE_DETAIL_MIN_ZOOM) {
      state.visibleHousesGeoJson.features.push(feat);
    }
    if (state.map && state.map.getSource("houses")) {
      state.map.getSource("houses").setData(state.visibleHousesGeoJson);
    }
  }

  function setCreateMode(enabled) {
    state.createMode = enabled;
    state.correctGeomHouseId = null;
    dom.addBanner.textContent =
      "Cliquez sur la carte à l'emplacement exact de la nouvelle maison (Échap pour annuler)";
    dom.addBanner.hidden = !enabled;
    if (state.map) {
      state.map.getCanvas().style.cursor = enabled ? "crosshair" : "";
    }
  }

  function setCorrectGeomMode(houseId) {
    state.createMode = false;
    state.correctGeomHouseId = houseId || null;
    dom.addBanner.textContent =
      "Cliquez sur la carte pour positionner la géométrie corrigée de " + houseId + " (Échap pour annuler)";
    dom.addBanner.hidden = !houseId;
    if (state.map) {
      state.map.getCanvas().style.cursor = houseId ? "crosshair" : "";
    }
  }

  function connectRealtimeStream() {
    if (state.sseSource) state.sseSource.close();
    state.sseSource = new EventSource("/api/stream");
    state.sseSource.addEventListener("connected", () => {
      dom.liveDot.classList.remove("offline");
      dom.liveText.textContent = "En direct — PostGIS + RBAC (SSE)";
    });
    state.sseSource.onerror = () => {
      dom.liveDot.classList.add("offline");
      dom.liveText.textContent = "Reconnexion temps réel...";
    };

    const onUpdate = (ev) => {
      const payload = JSON.parse(ev.data);
      if (payload.stats && !dom.filterCommune.value) ui.updateStatsUi(payload.stats);
      if (payload.house) {
        upsertHouseInVisible(payload.house);
        if (state.selectedHouseId && payload.house.id === state.selectedHouseId) {
          ui.openHouseById(state.selectedHouseId, false).catch(() => {});
        }
      }
      if (payload.event) {
        ui.apiJson("/api/events?limit=35").then(ui.renderLiveFeed).catch(() => {});
      }
    };

    state.sseSource.addEventListener("house_created", onUpdate);
    state.sseSource.addEventListener("house_updated", onUpdate);
    state.sseSource.addEventListener("house_event", onUpdate);
  }

  function buildMapStyle(isDark) {
    return {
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
        fokontany: { type: "geojson", data: state.fokontanyGeoJson },
        hazards: { type: "geojson", data: state.hazardsGeoJson },
        infrastructures: { type: "geojson", data: state.infraGeoJson },
        projects: { type: "geojson", data: state.projectsGeoJson },
        roads: { type: "geojson", data: "./data/roads.geojson" },
        waterways: { type: "geojson", data: "./data/waterways.geojson" },
        amenities: { type: "geojson", data: "./data/amenities.geojson" },
        houses: { type: "geojson", data: state.visibleHousesGeoJson },
      },
      layers: [
        { id: "bg", type: "background", paint: { "background-color": isDark ? "#1C1C1F" : "#EEF1EA" } },
        { id: "relief-bg", type: "raster", source: "terrain-tiles", paint: { "raster-opacity": isDark ? 0.45 : 0.92 } },
        { id: "communes-fill", type: "fill", source: "communes", paint: { "fill-color": "#3F3F46", "fill-opacity": 0.04 } },
        {
          id: "communes-line",
          type: "line",
          source: "communes",
          paint: { "line-color": isDark ? "#A1A1AA" : "#27272A", "line-width": 1.6, "line-dasharray": [4, 2] },
        },
        {
          id: "fokontany-line",
          type: "line",
          source: "fokontany",
          paint: { "line-color": "#6D28D9", "line-width": 1.0, "line-dasharray": [2, 2], "line-opacity": 0.55 },
        },
        {
          id: "hazards-fill",
          type: "fill",
          source: "hazards",
          layout: { visibility: "none" },
          paint: { "fill-color": "#B91C1C", "fill-opacity": 0.24 },
        },
        { id: "waterways-line", type: "line", source: "waterways", paint: { "line-color": "#2563EB", "line-width": 1.7, "line-opacity": 0.72 } },
        { id: "roads-casing", type: "line", source: "roads", paint: { "line-color": "#FFFFFF", "line-width": 3.4, "line-opacity": 0.8 } },
        { id: "roads-line", type: "line", source: "roads", paint: { "line-color": "#71717A", "line-width": 1.7 } },
        {
          id: "houses-fill",
          type: "fill",
          source: "houses",
          paint: { "fill-color": COLOR_SCHEMES[dom.colorMode.value].expr, "fill-opacity": 0.88 },
        },
        { id: "houses-outline", type: "line", source: "houses", paint: { "line-color": "#18181B", "line-width": 0.65, "line-opacity": 0.6 } },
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
          paint: { "circle-radius": 4.2, "circle-color": "#18181B", "circle-stroke-width": 1.4, "circle-stroke-color": "#FFFFFF" },
        },
        {
          id: "infrastructures-pt",
          type: "circle",
          source: "infrastructures",
          filter: ["==", ["geometry-type"], "Point"],
          paint: { "circle-radius": 5.5, "circle-color": "#1D4ED8", "circle-stroke-width": 1.6, "circle-stroke-color": "#FFFFFF" },
        },
        {
          id: "projects-pt",
          type: "circle",
          source: "projects",
          layout: { visibility: "none" },
          paint: { "circle-radius": 6.5, "circle-color": "#B45309", "circle-stroke-width": 1.8, "circle-stroke-color": "#FFFFFF" },
        },
      ],
    };
  }

  async function initMapAndData() {
    ui.renderLegend(dom.colorMode.value);

    const [stats, recentEvents, fktGeo, infGeo, prjGeo, hzGeo] = await Promise.all([
      ui.apiJson("/api/stats"),
      ui.apiJson("/api/events?limit=35"),
      ui.apiJson("/api/fokontany.geojson"),
      ui.apiJson("/api/infrastructures.geojson"),
      ui.apiJson("/api/projects.geojson"),
      ui.apiJson("/api/risks/hazards.geojson"),
    ]);

    state.fokontanyGeoJson = fktGeo;
    state.infraGeoJson = infGeo;
    state.projectsGeoJson = prjGeo;
    state.hazardsGeoJson = hzGeo;
    ui.updateStatsUi(stats);
    ui.renderLiveFeed(recentEvents);

    if (!state.map) {
      const isDark =
        document.documentElement.getAttribute("data-theme") === "dark" ||
        (!document.documentElement.getAttribute("data-theme") &&
          window.matchMedia("(prefers-color-scheme: dark)").matches);

      const map = new maplibregl.Map({
        container: "map",
        center: DISTRICT_CENTER,
        zoom: DISTRICT_ZOOM,
        pitch: 18,
        style: buildMapStyle(isDark),
      });
      state.map = map;

      map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
      map.addControl(new maplibregl.ScaleControl({ maxWidth: 120, unit: "metric" }), "bottom-right");
      map.on("moveend", scheduleViewportRefresh);
      map.on("zoomend", scheduleViewportRefresh);

      map.on("mousemove", (e) => {
        if (map.getZoom() >= HOUSE_DETAIL_MIN_ZOOM) {
          document.getElementById("cursorCoords").textContent =
            "Lon: " + e.lngLat.lng.toFixed(5) + " • Lat: " + e.lngLat.lat.toFixed(5) +
            " | " + state.visibleHousesGeoJson.features.length + " maisons affichées";
        }
      });

      map.on("click", (e) => {
        if (state.correctGeomHouseId) {
          const targetId = state.correctGeomHouseId;
          const reason = document.getElementById("wfGeomReason").value.trim() || "Recalage GPS terrain";
          setCorrectGeomMode(null);
          ui.apiJson("/api/houses/" + encodeURIComponent(targetId) + "/correct-geometry", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ lon: e.lngLat.lng, lat: e.lngLat.lat, reason }),
          })
            .then((res) => {
              ui.showToast("Nouveau bâtiment " + res.new_house.id + " créé (archived_from: " + targetId + ").");
              refreshViewportHouses().catch(() => {});
              return ui.openHouseById(res.new_house.id, false);
            })
            .catch((err) => ui.showToast(err.message));
          return;
        }
        if (state.createMode) {
          setCreateMode(false);
          ui.openNewHouseDrawer(e.lngLat.lng, e.lngLat.lat);
          return;
        }
        const hits = map.queryRenderedFeatures(e.point, { layers: ["houses-fill"] });
        if (hits.length) {
          ui.openHouseById(hits[0].properties.id, false).catch((err) => ui.showToast(err.message));
        }
      });

      map.on("mouseenter", "houses-fill", () => {
        if (!state.createMode && !state.correctGeomHouseId) map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", "houses-fill", () => {
        if (!state.createMode && !state.correctGeomHouseId) map.getCanvas().style.cursor = "";
      });
    } else if (state.map.getSource("fokontany")) {
      state.map.getSource("fokontany").setData(state.fokontanyGeoJson);
      if (state.map.getSource("infrastructures")) state.map.getSource("infrastructures").setData(state.infraGeoJson);
      if (state.map.getSource("projects")) state.map.getSource("projects").setData(state.projectsGeoJson);
      if (state.map.getSource("hazards")) state.map.getSource("hazards").setData(state.hazardsGeoJson);
    }

    renderCommuneMarkers();
    if (stats.communes && stats.communes.length === 1 && state.map) {
      const c0 = stats.communes[0];
      state.map.flyTo({ center: [c0.center_lon, c0.center_lat], zoom: 14.3, duration: 800 });
    }
    refreshViewportHouses().catch(() => {});
    connectRealtimeStream();
  }

  app.mapCtrl = {
    refreshViewportHouses,
    refreshStatsForCommune,
    setCreateMode,
    setCorrectGeomMode,
    initMapAndData,
  };
})();
