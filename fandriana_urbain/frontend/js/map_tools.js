(function () {
  "use strict";

  const app = window.SigApp;
  const { state, dom, ui } = app;

  let measureMode = false;
  let is3dMode = false;
  let measurePoints = [];

  function haversineMeters(a, b) {
    const R = 6371000.0;
    const toRad = (deg) => (deg * Math.PI) / 180.0;
    const dLat = toRad(b[1] - a[1]);
    const dLon = toRad(b[0] - a[0]);
    const s1 = Math.sin(dLat / 2);
    const s2 = Math.sin(dLon / 2);
    const q = s1 * s1 + Math.cos(toRad(a[1])) * Math.cos(toRad(b[1])) * s2 * s2;
    return 2 * R * Math.atan2(Math.sqrt(q), Math.sqrt(1 - q));
  }

  function planarAreaM2(pts) {
    if (pts.length < 3) return 0;
    const lat0 = pts.reduce((acc, p) => acc + p[1], 0) / pts.length;
    const kx = 111320.0 * Math.cos((lat0 * Math.PI) / 180.0);
    const ky = 110540.0;
    let sum = 0;
    for (let i = 0; i < pts.length; i += 1) {
      const p1 = pts[i];
      const p2 = pts[(i + 1) % pts.length];
      sum += p1[0] * kx * (p2[1] * ky) - p2[0] * kx * (p1[1] * ky);
    }
    return Math.abs(sum) / 2.0;
  }

  function renderMeasureSource() {
    const map = state.map;
    if (!map || !map.getSource("measure")) return;

    const features = measurePoints.map((pt, i) => ({
      type: "Feature",
      properties: { idx: i + 1 },
      geometry: { type: "Point", coordinates: pt },
    }));
    if (measurePoints.length >= 2) {
      features.push({
        type: "Feature",
        properties: {},
        geometry: { type: "LineString", coordinates: measurePoints },
      });
    }
    map.getSource("measure").setData({ type: "FeatureCollection", features });

    let totalDist = 0;
    for (let i = 1; i < measurePoints.length; i += 1) {
      totalDist += haversineMeters(measurePoints[i - 1], measurePoints[i]);
    }
    const distLabel = totalDist >= 1000 ? (totalDist / 1000).toFixed(2) + " km" : Math.round(totalDist) + " m";
    let msg = "Mesure (" + measurePoints.length + " pts) : " + distLabel;
    if (measurePoints.length >= 3) {
      const area = planarAreaM2(measurePoints);
      const areaLabel = area >= 10000 ? (area / 10000).toFixed(2) + " ha" : Math.round(area) + " m²";
      msg += " | Surface : " + areaLabel;
    } else {
      msg += " — Cliquez sur la carte (Échap pour quitter)";
    }
    document.getElementById("measureText").textContent = msg;
  }

  function setMeasureMode(enabled) {
    measureMode = enabled;
    if (enabled) {
      app.mapCtrl.setCreateMode(false);
      app.mapCtrl.setCorrectGeomMode(null);
    } else {
      measurePoints = [];
      renderMeasureSource();
    }
    document.getElementById("measureBanner").hidden = !enabled;
    const btn = document.getElementById("measureToolBtn");
    if (btn) btn.classList.toggle("btn-primary", enabled);
    if (state.map) state.map.getCanvas().style.cursor = enabled ? "crosshair" : "";
    if (enabled) renderMeasureSource();
  }

  function applyTerrain3d(enabled) {
    const map = state.map;
    if (!map) return;
    const exagEl = document.getElementById("exagSelect");
    const exag = exagEl ? parseFloat(exagEl.value || "1.8") : 1.8;
    const run = () => {
      try {
        map.setTerrain(enabled ? { source: "terrain-dem", exaggeration: exag } : null);
      } catch (e) {
        // ignore if WebGL terrain unavailable
      }
    };
    if (map.isStyleLoaded()) run();
    else map.once("load", run);
  }

  function toggle3dMode() {
    const map = state.map;
    if (!map) return;
    is3dMode = !is3dMode;
    const btn = document.getElementById("toggle3dBtn");
    const exagEl = document.getElementById("exagSelect");
    if (btn) {
      btn.textContent = is3dMode ? "Vue 2D" : "Vue 3D (Relief + Bâti)";
      btn.classList.toggle("btn-primary", is3dMode);
    }
    if (exagEl) exagEl.hidden = !is3dMode;
    if (map.getLayer("houses-3d")) {
      map.setLayoutProperty("houses-3d", "visibility", is3dMode ? "visible" : "none");
      map.setLayoutProperty("houses-fill", "visibility", "visible");
      map.setLayoutProperty("houses-outline", "visibility", is3dMode ? "none" : "visible");
    }
    map.stop();
    applyTerrain3d(is3dMode);
    map.easeTo({ pitch: is3dMode ? 55 : 18, duration: 550 });
  }

  function applyBasemapMode(mode) {
    const map = state.map;
    if (!map) return;
    const isDark =
      document.documentElement.getAttribute("data-theme") === "dark" ||
      (!document.documentElement.getAttribute("data-theme") &&
        window.matchMedia("(prefers-color-scheme: dark)").matches);

    const isSat = mode === "satellite";
    if (map.getLayer("sat-bg")) {
      map.setLayoutProperty("sat-bg", "visibility", isSat ? "visible" : "none");
    }

    if (isSat) {
      map.setLayoutProperty("relief-bg", "visibility", "none");
      map.setPaintProperty("bg", "background-color", "#18181B");
      map.setPaintProperty("contours-line", "line-opacity", 0.16);
      if (map.getLayer("houses-fill")) map.setPaintProperty("houses-fill", "fill-opacity", 0.34);
      if (map.getLayer("houses-outline")) map.setPaintProperty("houses-outline", "line-color", "#FACC15");
      if (map.getLayer("houses-3d")) map.setPaintProperty("houses-3d", "fill-extrusion-opacity", 0.72);
    } else if (mode === "cadastral") {
      map.setLayoutProperty("relief-bg", "visibility", "none");
      map.setPaintProperty("bg", "background-color", isDark ? "#18181B" : "#F8FAFC");
      map.setPaintProperty("contours-line", "line-opacity", 0.35);
      if (map.getLayer("houses-fill")) map.setPaintProperty("houses-fill", "fill-opacity", 0.88);
      if (map.getLayer("houses-outline")) map.setPaintProperty("houses-outline", "line-color", "#18181B");
      if (map.getLayer("houses-3d")) map.setPaintProperty("houses-3d", "fill-extrusion-opacity", 0.9);
    } else {
      map.setLayoutProperty("relief-bg", "visibility", "visible");
      map.setPaintProperty("relief-bg", "raster-opacity", isDark ? 0.45 : 0.92);
      map.setPaintProperty("bg", "background-color", isDark ? "#1C1C1F" : "#EEF1EA");
      map.setPaintProperty("contours-line", "line-opacity", mode === "resilience" ? 0.45 : 0.24);
      if (map.getLayer("houses-fill")) map.setPaintProperty("houses-fill", "fill-opacity", 0.88);
      if (map.getLayer("houses-outline")) map.setPaintProperty("houses-outline", "line-color", "#18181B");
      if (map.getLayer("houses-3d")) map.setPaintProperty("houses-3d", "fill-extrusion-opacity", 0.9);
    }

    const showHazards = mode === "resilience";
    const hzCheck = document.getElementById("toggleHazardLayer");
    if (hzCheck) hzCheck.checked = showHazards;
    if (map.getLayer("hazards-fill")) map.setLayoutProperty("hazards-fill", "visibility", showHazards ? "visible" : "none");
    if (map.getLayer("projects-pt")) map.setLayoutProperty("projects-pt", "visibility", showHazards ? "visible" : "none");
  }

  async function setAccessZonesVisible(enabled) {
    const map = state.map;
    if (!map) return;
    if (enabled && !state.accessZonesGeoJson) {
      const geo = await ui.apiJson("/api/accessibility/zones.geojson");
      state.accessZonesGeoJson = geo;
      const src = map.getSource("access-zones");
      if (src) src.setData(geo);
    }
    const vis = enabled ? "visible" : "none";
    if (map.getLayer("access-health-fill")) map.setLayoutProperty("access-health-fill", "visibility", vis);
    if (map.getLayer("access-water-fill")) map.setLayoutProperty("access-water-fill", "visibility", vis);
  }

  function setSpatialGraphicMode(mode) {
    const map = state.map;
    if (!map) return;
    const isHeat = mode === "heatmap";
    const isProp = mode === "proportional";
    if (map.getLayer("fokontany-heatmap")) map.setLayoutProperty("fokontany-heatmap", "visibility", isHeat ? "visible" : "none");
    if (map.getLayer("fokontany-prop")) map.setLayoutProperty("fokontany-prop", "visibility", isProp ? "visible" : "none");
  }

  function handleMapClick(e) {
    if (measureMode) {
      measurePoints.push([e.lngLat.lng, e.lngLat.lat]);
      renderMeasureSource();
      return true;
    }

    if (e.originalEvent && e.originalEvent.shiftKey && state.selectedHouseId && !dom.drawer.hidden) {
      const hits = state.map.queryRenderedFeatures(e.point, { layers: ["houses-fill", "houses-3d"] });
      if (hits.length) {
        const dupId = hits[0].properties.id;
        if (dupId && dupId !== state.selectedHouseId) {
          const input = document.getElementById("wfDuplicateIds");
          const existing = input.value.split(",").map((s) => s.trim()).filter(Boolean);
          if (!existing.includes(dupId)) existing.push(dupId);
          input.value = existing.join(", ");
          if (app.households) app.households.switchTab("workflow");
          ui.showToast("Doublon " + dupId + " ajouté pour fusion dans " + state.selectedHouseId);
          return true;
        }
      }
    }
    return false;
  }

  function bindEvents() {
    document.getElementById("toggle3dBtn").addEventListener("click", toggle3dMode);
    document.getElementById("exagSelect").addEventListener("change", () => {
      if (is3dMode) applyTerrain3d(true);
    });
    document.getElementById("measureToolBtn").addEventListener("click", () => setMeasureMode(!measureMode));
    document.getElementById("clearMeasureBtn").addEventListener("click", () => {
      measurePoints = [];
      renderMeasureSource();
    });
    document.getElementById("basemapSelect").addEventListener("change", (e) => applyBasemapMode(e.target.value));
    document.getElementById("toggleAccessZones").addEventListener("change", (e) => {
      setAccessZonesVisible(e.target.checked).catch((err) => ui.showToast(err.message));
    });
    document.getElementById("spatialGraphicSelect").addEventListener("change", (e) => {
      setSpatialGraphicMode(e.target.value);
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && measureMode) setMeasureMode(false);
    });
  }

  app.mapTools = {
    handleMapClick,
    bindEvents,
    isMeasuring: () => measureMode,
  };
})();
