(function () {
  "use strict";

  const INITIAL_CENTER = [46.12, -22.58];
  const INITIAL_ZOOM = 7.6;

  let statsData = null;
  let map = null;
  let terrainEnabled = false;
  const labelMarkers = [];

  const sidebar = document.getElementById("sidebar");
  const mobileMenuBtn = document.getElementById("mobileMenuBtn");
  const themeToggle = document.getElementById("themeToggle");
  const exagSlider = document.getElementById("exagSlider");
  const exagValue = document.getElementById("exagValue");
  const cursorCoords = document.getElementById("cursorCoords");
  const terrainStatus = document.getElementById("terrainStatus");
  const inspectorCard = document.getElementById("inspectorCard");
  const inspectorTitle = document.getElementById("inspectorTitle");
  const inspectorBody = document.getElementById("inspectorBody");
  const inspectorClose = document.getElementById("inspectorClose");

  function setInspector(title, rows) {
    inspectorTitle.textContent = title;
    const nodes = rows.map(([label, val]) => {
      const p = document.createElement("p");
      const strong = document.createElement("strong");
      strong.textContent = label + " : ";
      p.appendChild(strong);
      p.appendChild(document.createTextNode(String(val)));
      return p;
    });
    inspectorBody.replaceChildren(...nodes);
    inspectorCard.hidden = false;
  }

  inspectorClose.addEventListener("click", () => {
    inspectorCard.hidden = true;
  });

  mobileMenuBtn.addEventListener("click", () => {
    sidebar.classList.toggle("open");
  });

  function applyMapTheme(dark) {
    if (!map) return;
    if (map.getLayer("background-layer")) {
      map.setPaintProperty("background-layer", "background-color", dark ? "#1C1C1F" : "#F7F7F8");
    }
  }

  themeToggle.addEventListener("click", () => {
    const root = document.documentElement;
    const current = root.getAttribute("data-theme");
    const prefersDark = window.matchMedia("(prefers-color-scheme: dark)").matches;
    const next = current === "dark" || (!current && prefersDark) ? "light" : "dark";
    root.setAttribute("data-theme", next);
    try {
      localStorage.setItem("ihorombe_theme", next);
    } catch (e) {
      // Ignorer si stockage bloqué
    }
    applyMapTheme(next === "dark");
  });

  async function fetchJson(url) {
    const resp = await fetch(url);
    if (!resp.ok) {
      throw new Error("Erreur HTTP " + resp.status + " sur " + url);
    }
    return resp.json();
  }

  function populateKpis(stats) {
    document.getElementById("kpiArea").textContent =
      stats.area_km2.toLocaleString("fr-FR") + " km²";
    document.getElementById("kpiMean").textContent = stats.mean_elev_m + " m";
    document.getElementById("kpiMin").textContent = stats.min_elev_m + " m";
    document.getElementById("kpiMax").textContent = stats.max_elev_m + " m";
  }

  function setLayerVisibility(layerIds, visible) {
    const vis = visible ? "visible" : "none";
    layerIds.forEach((id) => {
      if (map.getLayer(id)) {
        map.setLayoutProperty(id, "visibility", vis);
      }
    });
  }

  function addTextMarker(lng, lat, text, className, anchor) {
    const el = document.createElement("div");
    el.className = "map-label " + className;
    el.textContent = text;
    const marker = new maplibregl.Marker({ element: el, anchor: anchor || "center" })
      .setLngLat([lng, lat])
      .addTo(map);
    labelMarkers.push(marker);
  }

  function populateLabels(labelsData) {
    (labelsData.districts || []).forEach((d) => {
      addTextMarker(d.lon, d.lat, d.name, "map-label-district", "center");
    });
    (labelsData.places || []).forEach((p) => {
      const cls = p.is_chef_lieu
        ? "map-label-place map-label-chef-lieu"
        : "map-label-place";
      addTextMarker(p.lon, p.lat, p.name, cls, "left");
    });
    (labelsData.landmarks || []).forEach((lm) => {
      addTextMarker(lm.lon, lm.lat, lm.name, "map-label-relief", "center");
    });
  }

  async function init() {
    const [stats, labelsData] = await Promise.all([
      fetchJson("./data/stats.json"),
      fetchJson("./data/labels.json"),
    ]);
    statsData = stats;
    populateKpis(stats);

    const isDark =
      document.documentElement.getAttribute("data-theme") === "dark" ||
      (!document.documentElement.getAttribute("data-theme") &&
        window.matchMedia("(prefers-color-scheme: dark)").matches);

    map = new maplibregl.Map({
      container: "map",
      bounds: [
        [44.92, -23.70],
        [47.28, -21.56],
      ],
      fitBoundsOptions: { padding: 48 },
      pitch: 0,
      bearing: 0,
      maxPitch: 75,
      style: {
        version: 8,
        sources: {
          "relief-tiles": {
            type: "raster",
            tiles: ["./data/tiles/{z}/{x}/{y}.png"],
            tileSize: 256,
            scheme: "xyz",
            minzoom: 6,
            maxzoom: 10,
          },
          "terrain-dem": {
            type: "raster-dem",
            tiles: ["./data/dem_tiles/{z}/{x}/{y}.png"],
            tileSize: 256,
            encoding: "terrarium",
            minzoom: 6,
            maxzoom: 10,
          },
          "ihorombe-region": { type: "geojson", data: "./data/ihorombe_region.geojson" },
          "ihorombe-districts": { type: "geojson", data: "./data/ihorombe_districts.geojson" },
          contours: { type: "geojson", data: "./data/contours.geojson" },
          waterways: { type: "geojson", data: "./data/waterways.geojson" },
          roads: { type: "geojson", data: "./data/roads.geojson" },
          places: { type: "geojson", data: "./data/places.geojson" },
          peaks: { type: "geojson", data: "./data/peaks.geojson" },
        },
        layers: [
          {
            id: "background-layer",
            type: "background",
            paint: { "background-color": isDark ? "#1C1C1F" : "#F7F7F8" },
          },
          {
            id: "hypso-layer",
            type: "raster",
            source: "relief-tiles",
            paint: { "raster-opacity": 1.0 },
          },
          {
            id: "contours-layer",
            type: "line",
            source: "contours",
            paint: {
              "line-color": "#6B4F35",
              "line-opacity": ["case", ["==", ["get", "is_major"], 1], 0.52, 0.22],
              "line-width": ["case", ["==", ["get", "is_major"], 1], 1.2, 0.55],
            },
          },
          {
            id: "waterways-layer",
            type: "line",
            source: "waterways",
            paint: {
              "line-color": "#1B6CA8",
              "line-width": 1.5,
              "line-opacity": 0.88,
            },
          },
          {
            id: "roads-casing",
            type: "line",
            source: "roads",
            paint: {
              "line-color": "#FFFFFF",
              "line-width": ["match", ["get", "fclass"], ["trunk", "primary"], 3.6, 2.2],
              "line-opacity": 0.85,
            },
          },
          {
            id: "roads-layer",
            type: "line",
            source: "roads",
            paint: {
              "line-color": ["match", ["get", "fclass"], ["trunk", "primary"], "#B91C1C", "#D97706"],
              "line-width": ["match", ["get", "fclass"], ["trunk", "primary"], 2.1, 1.2],
            },
          },
          {
            id: "districts-fill",
            type: "fill",
            source: "ihorombe-districts",
            paint: { "fill-color": "#000000", "fill-opacity": 0.01 },
          },
          {
            id: "districts-line",
            type: "line",
            source: "ihorombe-districts",
            paint: {
              "line-color": "#27272A",
              "line-width": 1.3,
              "line-dasharray": [4, 2.5],
            },
          },
          {
            id: "region-line",
            type: "line",
            source: "ihorombe-region",
            paint: {
              "line-color": "#18181B",
              "line-width": 2.8,
            },
          },
          {
            id: "places-major",
            type: "circle",
            source: "places",
            filter: ["in", ["get", "fclass"], ["literal", ["city", "town"]]],
            paint: {
              "circle-radius": 5.5,
              "circle-color": "#18181B",
              "circle-stroke-width": 1.8,
              "circle-stroke-color": "#FFFFFF",
            },
          },
          {
            id: "places-minor",
            type: "circle",
            source: "places",
            minzoom: 9.2,
            filter: ["!", ["in", ["get", "fclass"], ["literal", ["city", "town"]]]],
            paint: {
              "circle-radius": 3.0,
              "circle-color": "#3F3F46",
              "circle-stroke-width": 1.2,
              "circle-stroke-color": "#FFFFFF",
            },
          },
          {
            id: "peaks-circle",
            type: "circle",
            source: "peaks",
            minzoom: 9.0,
            filter: ["!=", ["get", "name"], ""],
            paint: {
              "circle-radius": 3.5,
              "circle-color": "#7C2D12",
              "circle-stroke-width": 1.2,
              "circle-stroke-color": "#FFFFFF",
            },
          },
        ],
      },
    });

    map.addControl(new maplibregl.NavigationControl({ visualizePitch: true }), "top-right");
    map.addControl(new maplibregl.ScaleControl({ maxWidth: 120, unit: "metric" }), "bottom-right");

    populateLabels(labelsData);

    map.on("load", () => {
      try {
        map.setTerrain({ source: "terrain-dem", exaggeration: parseFloat(exagSlider.value) });
        terrainEnabled = true;
        terrainStatus.textContent = "Terrain 3D 100 % local";
      } catch (e) {
        terrainStatus.textContent = "Mode 2D local";
      }
    });

    map.on("error", (ev) => {
      if (ev && ev.sourceId === "terrain-dem") {
        terrainStatus.textContent = "Mode 2D local (DEM hors ligne)";
      }
    });

    map.on("mousemove", (e) => {
      cursorCoords.textContent =
        "Lon: " + e.lngLat.lng.toFixed(4) + " • Lat: " + e.lngLat.lat.toFixed(4);
    });

    function handlePlaceClick(e) {
      const f = e.features[0];
      const p = f.properties;
      setInspector(p.name || "Localité", [
        ["Catégorie", p.fclass || "village"],
        ["Coordonnées", e.lngLat.lat.toFixed(4) + ", " + e.lngLat.lng.toFixed(4)],
      ]);
    }

    map.on("click", "places-major", handlePlaceClick);
    map.on("click", "places-minor", handlePlaceClick);

    map.on("click", "peaks-circle", (e) => {
      const f = e.features[0];
      const p = f.properties;
      setInspector(p.name || "Sommet", [
        ["Type", "Sommet naturel"],
        ["Altitude OSM", p.ele ? p.ele + " m" : "Voir hypsométrie"],
      ]);
    });

    map.on("click", "districts-fill", (e) => {
      const hits = map.queryRenderedFeatures(e.point, {
        layers: ["places-major", "places-minor", "peaks-circle"],
      });
      if (hits.length) return;
      const p = e.features[0].properties;
      const dName = p.NAME_3 || "District";
      const dStat = (statsData.districts || []).find(
        (d) => d.name.toLowerCase() === String(dName).toLowerCase()
      );
      if (dStat) {
        setInspector("District : " + dStat.name, [
          ["Superficie", dStat.area_km2.toLocaleString("fr-FR") + " km²"],
          ["Altitude min.", dStat.min_elev_m + " m"],
          ["Altitude max.", dStat.max_elev_m + " m"],
          ["Altitude moy.", dStat.mean_elev_m + " m"],
        ]);
      }
    });

    ["places-major", "places-minor", "peaks-circle"].forEach((layerId) => {
      map.on("mouseenter", layerId, () => {
        map.getCanvas().style.cursor = "pointer";
      });
      map.on("mouseleave", layerId, () => {
        map.getCanvas().style.cursor = "";
      });
    });

    document.getElementById("presetOverview").addEventListener("click", () => {
      map.flyTo({ center: INITIAL_CENTER, zoom: INITIAL_ZOOM, pitch: 0, bearing: 0, duration: 900 });
    });
    document.getElementById("presetIsalo3D").addEventListener("click", () => {
      map.flyTo({ center: [45.32, -22.48], zoom: 9.8, pitch: 58, bearing: 32, duration: 1200 });
    });
    document.getElementById("presetIvohibe3D").addEventListener("click", () => {
      map.flyTo({ center: [46.92, -22.48], zoom: 9.8, pitch: 62, bearing: -48, duration: 1200 });
    });

    exagSlider.addEventListener("input", () => {
      const val = parseFloat(exagSlider.value);
      exagValue.textContent = val.toFixed(1) + "x";
      if (terrainEnabled) {
        map.setTerrain({ source: "terrain-dem", exaggeration: val });
      }
    });

    document.getElementById("toggleHypso").addEventListener("change", (ev) => {
      setLayerVisibility(["hypso-layer"], ev.target.checked);
    });
    document.getElementById("toggleDistricts").addEventListener("change", (ev) => {
      setLayerVisibility(["districts-line", "region-line", "districts-fill"], ev.target.checked);
    });
    document.getElementById("toggleContours").addEventListener("change", (ev) => {
      setLayerVisibility(["contours-layer"], ev.target.checked);
    });
    document.getElementById("toggleRoads").addEventListener("change", (ev) => {
      setLayerVisibility(["roads-layer", "roads-casing"], ev.target.checked);
    });
    document.getElementById("toggleRivers").addEventListener("change", (ev) => {
      setLayerVisibility(["waterways-layer"], ev.target.checked);
    });
    document.getElementById("togglePlaces").addEventListener("change", (ev) => {
      setLayerVisibility(["places-major", "places-minor", "peaks-circle"], ev.target.checked);
    });
    document.getElementById("toggleLabels").addEventListener("change", (ev) => {
      const display = ev.target.checked ? "" : "none";
      labelMarkers.forEach((m) => {
        m.getElement().style.display = display;
      });
    });
  }

  init().catch((err) => {
    terrainStatus.textContent = "Erreur chargement : " + err.message;
  });
})();
