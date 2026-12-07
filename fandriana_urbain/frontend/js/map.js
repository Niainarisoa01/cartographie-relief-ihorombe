(function () {
  "use strict";

  const app = window.SigApp;
  const { DISTRICT_CENTER, DISTRICT_ZOOM, HOUSE_DETAIL_MIN_ZOOM, state, dom, ui } = app;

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
    const q = state.activeHouseSearch || "";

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
    if (app.mapLabels) app.mapLabels.refreshOverlayLabels();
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

  async function initMapAndData() {
    ui.renderLegend(dom.colorMode.value);

    const [stats, recentEvents, fktGeo, fktList, infGeo, prjGeo, hzGeo, fstGeo, wbGeo] = await Promise.all([
      ui.apiJson("/api/stats"),
      ui.apiJson("/api/events?limit=35"),
      ui.apiJson("/api/fokontany.geojson"),
      ui.apiJson("/api/fokontany"),
      ui.apiJson("/api/infrastructures.geojson"),
      ui.apiJson("/api/projects.geojson"),
      ui.apiJson("/api/risks/hazards.geojson"),
      ui.apiJson("/api/forests.geojson"),
      ui.apiJson("/api/water-bodies.geojson"),
    ]);

    state.fokontanyGeoJson = fktGeo;
    state.fokontanyPtsGeoJson = app.charts ? app.charts.buildFokontanyPoints(fktGeo) : { type: "FeatureCollection", features: [] };
    state.infraGeoJson = infGeo;
    state.projectsGeoJson = prjGeo;
    state.hazardsGeoJson = hzGeo;
    state.forestsGeoJson = fstGeo;
    state.waterBodiesGeoJson = wbGeo;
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
        maxPitch: 66,
        maxBounds: [[46.92, -20.75], [47.98, -19.80]],
        style: app.mapStyle.buildMapStyle(isDark),
      });
      state.map = map;

      map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
      map.addControl(
        new maplibregl.GeolocateControl({
          positionOptions: { enableHighAccuracy: true },
          trackUserLocation: true,
        }),
        "top-right"
      );
      map.addControl(new maplibregl.ScaleControl({ maxWidth: 120, unit: "metric" }), "bottom-right");
      map.on("moveend", () => {
        scheduleViewportRefresh();
        if (app.mapLabels) app.mapLabels.refreshOverlayLabels();
      });
      map.on("zoomend", () => {
        scheduleViewportRefresh();
        if (app.mapLabels) app.mapLabels.refreshOverlayLabels();
      });
      if (app.mapLabels) app.mapLabels.bindHoverTooltip(map);

      map.on("mousemove", (e) => {
        if (map.getZoom() >= HOUSE_DETAIL_MIN_ZOOM) {
          document.getElementById("cursorCoords").textContent =
            "Lon: " + e.lngLat.lng.toFixed(5) + " • Lat: " + e.lngLat.lat.toFixed(5) +
            " | " + state.visibleHousesGeoJson.features.length + " maisons affichées";
        }
      });

      map.on("click", (e) => {
        if (app.mapTools && app.mapTools.handleMapClick(e)) {
          return;
        }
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
        const hits = map.queryRenderedFeatures(e.point, { layers: ["houses-fill", "houses-3d"] });
        if (hits.length) {
          ui.openHouseById(hits[0].properties.id, false).catch((err) => ui.showToast(err.message));
        }
      });

      ["houses-fill", "houses-3d"].forEach((lyrId) => {
        map.on("mouseenter", lyrId, () => {
          if (!state.createMode && !state.correctGeomHouseId && !(app.mapTools && app.mapTools.isMeasuring())) {
            map.getCanvas().style.cursor = "pointer";
          }
        });
        map.on("mouseleave", lyrId, () => {
          if (!state.createMode && !state.correctGeomHouseId && !(app.mapTools && app.mapTools.isMeasuring())) {
            map.getCanvas().style.cursor = "";
          }
        });
      });
    } else if (state.map.getSource("fokontany")) {
      state.map.getSource("fokontany").setData(state.fokontanyGeoJson);
      if (state.map.getSource("fokontany-pts")) state.map.getSource("fokontany-pts").setData(state.fokontanyPtsGeoJson);
      if (state.map.getSource("infrastructures")) state.map.getSource("infrastructures").setData(state.infraGeoJson);
      if (state.map.getSource("projects")) state.map.getSource("projects").setData(state.projectsGeoJson);
      if (state.map.getSource("hazards")) state.map.getSource("hazards").setData(state.hazardsGeoJson);
      if (state.map.getSource("forests")) state.map.getSource("forests").setData(state.forestsGeoJson);
      if (state.map.getSource("water-bodies")) state.map.getSource("water-bodies").setData(state.waterBodiesGeoJson);
    }

    renderCommuneMarkers();
    if (app.mapLabels) app.mapLabels.setFokontanyDirectory(fktList);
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
