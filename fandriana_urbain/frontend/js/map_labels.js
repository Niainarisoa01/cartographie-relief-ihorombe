(function () {
  "use strict";

  const app = window.SigApp;
  const { state } = app;

  const ROAD_LABELS = {
    primary: "RN / Route principale (goudron)",
    secondary: "Route secondaire (RIP)",
    tertiary: "Route communale / tertiaire",
    residential: "Rue urbaine / résidentielle",
    service: "Voie d'accès / desserte",
    unclassified: "Voie rurale de liaison",
    track: "Piste rurale / charretière",
    path: "Sentier villageois (à pied / moto)",
    footway: "Cheminement piéton",
    steps: "Escaliers / passage rural",
    pedestrian: "Voie piétonne",
  };

  const INFRA_SHORT = {
    epp: "EPP",
    ceg: "CEG",
    lycee: "Lycée",
    csb: "CSB",
    chrd: "CHRD",
    point_eau: "Eau",
    marche: "Marché",
    batiment_public: "Public",
    piste_rurale: "Piste",
    ouvrage_hydroagricole: "Hydro",
  };

  let fktLabelsList = [];
  let fktMarkers = [];
  let infraMarkers = [];
  let hydroLabels = [];
  let hydroMarkers = [];
  let houseMarkers = [];

  function loadHydroRoadLabels() {
    if (hydroLabels.length) return;
    Promise.all([
      fetch("./data/waterways.geojson").then((r) => (r.ok ? r.json() : { features: [] })),
      fetch("./data/roads.geojson").then((r) => (r.ok ? r.json() : { features: [] })),
    ])
      .then(([wat, rds]) => {
        const seen = new Set();
        for (const f of wat.features || []) {
          const name = (f.properties?.name || "").trim();
          const coords = f.geometry?.coordinates || [];
          if (!name || seen.has("w:" + name) || !coords.length) continue;
          seen.add("w:" + name);
          const mid = coords[Math.floor(coords.length / 2)];
          if (Array.isArray(mid) && typeof mid[0] === "number") {
            hydroLabels.push({ kind: "water", name, lon: mid[0], lat: mid[1] });
          }
        }
        for (const f of rds.features || []) {
          const name = (f.properties?.name || "").trim();
          const hw = f.properties?.highway;
          const coords = f.geometry?.coordinates || [];
          if (!name || (hw !== "primary" && hw !== "secondary") || seen.has("r:" + name) || !coords.length) continue;
          seen.add("r:" + name);
          const mid = coords[Math.floor(coords.length / 2)];
          if (Array.isArray(mid) && typeof mid[0] === "number") {
            hydroLabels.push({ kind: "road", name, lon: mid[0], lat: mid[1] });
          }
        }
        refreshOverlayLabels();
      })
      .catch(() => {});
  }

  function clearMarkers(arr) {
    arr.forEach((m) => m.remove());
    arr.length = 0;
  }

  function setFokontanyDirectory(items) {
    fktLabelsList = items || [];
    loadHydroRoadLabels();
    refreshOverlayLabels();
  }

  function refreshOverlayLabels() {
    const map = state.map;
    if (!map) return;

    const bounds = map.getBounds();
    const center = map.getCenter();
    const z = map.getZoom();
    const tilted = map.getPitch() > 30;
    const inNearView = (lon, lat) => {
      if (!bounds.contains([lon, lat])) return false;
      if (!tilted) return true;
      return Math.hypot(lon - center.lng, lat - center.lat) <= 0.14;
    };

    clearMarkers(fktMarkers);
    const showFkt = document.getElementById("toggleFktLayer")?.checked && z >= 12.2;
    if (showFkt) {
      let count = 0;
      for (const fkt of fktLabelsList) {
        if (fkt.center_lon == null || fkt.center_lat == null) continue;
        if (!inNearView(fkt.center_lon, fkt.center_lat)) continue;
        const el = document.createElement("div");
        el.className = "fkt-map-label";
        el.textContent = fkt.name;
        const mk = new maplibregl.Marker({ element: el, anchor: "center" })
          .setLngLat([fkt.center_lon, fkt.center_lat])
          .addTo(map);
        fktMarkers.push(mk);
        count += 1;
        if (count >= 28) break;
      }
    }

    clearMarkers(infraMarkers);
    const showInfra = document.getElementById("toggleInfraLayer")?.checked && z >= 13.5;
    if (showInfra && state.infraGeoJson && Array.isArray(state.infraGeoJson.features)) {
      let count = 0;
      for (const feat of state.infraGeoJson.features) {
        if (!feat.geometry || feat.geometry.type !== "Point") continue;
        const [lon, lat] = feat.geometry.coordinates;
        if (!inNearView(lon, lat)) continue;
        const p = feat.properties || {};
        const el = document.createElement("div");
        el.className = "infra-map-label";
        el.textContent = (INFRA_SHORT[p.infra_type] || p.infra_type) + " · " + (p.name || "");
        const mk = new maplibregl.Marker({ element: el, anchor: "bottom", offset: [0, -10] })
          .setLngLat([lon, lat])
          .addTo(map);
        infraMarkers.push(mk);
        count += 1;
        if (count >= 25) break;
      }
    }

    clearMarkers(hydroMarkers);
    if (z >= 12.2 && hydroLabels.length) {
      let count = 0;
      for (const lbl of hydroLabels) {
        if (!inNearView(lbl.lon, lbl.lat)) continue;
        const el = document.createElement("div");
        el.className = lbl.kind === "water" ? "water-map-label" : "road-map-label";
        el.textContent = lbl.name;
        const mk = new maplibregl.Marker({ element: el, anchor: "center" })
          .setLngLat([lbl.lon, lbl.lat])
          .addTo(map);
        hydroMarkers.push(mk);
        count += 1;
        if (count >= 12) break;
      }
    }

    clearMarkers(houseMarkers);
    const showHouseNames = document.getElementById("toggleHouseLabels")?.checked && z >= 14.5;
    if (showHouseNames && state.visibleHousesGeoJson && Array.isArray(state.visibleHousesGeoJson.features)) {
      const named = [];
      const unnamed = [];
      for (const feat of state.visibleHousesGeoJson.features) {
        const p = feat.properties || {};
        if (p.lon == null || p.lat == null) continue;
        if (!inNearView(p.lon, p.lat)) continue;
        if (p.name && String(p.name).trim()) named.push(p);
        else unnamed.push(p);
      }
      const list = named.concat(unnamed).slice(0, 45);
      for (const p of list) {
        const el = document.createElement("div");
        const hasName = Boolean(p.name && String(p.name).trim());
        el.className = hasName ? "house-map-label named" : "house-map-label";
        el.textContent = hasName ? String(p.name).trim() : p.id;
        const mk = new maplibregl.Marker({ element: el, anchor: "center" })
          .setLngLat([p.lon, p.lat])
          .addTo(map);
        houseMarkers.push(mk);
      }
    }
  }

  function buildTooltipLines(lines) {
    const tip = document.getElementById("mapTooltip");
    const nodes = lines.map((txt, idx) => {
      const div = document.createElement("div");
      div.className = idx === 0 ? "tip-title" : "tip-line";
      div.textContent = txt;
      return div;
    });
    tip.replaceChildren(...nodes);
  }

  function showTooltipAt(x, y, lines) {
    const tip = document.getElementById("mapTooltip");
    if (!tip) return;
    buildTooltipLines(lines);
    tip.hidden = false;
    tip.style.transform = "translate3d(" + Math.round(x + 14) + "px, " + Math.round(y + 14) + "px, 0)";
  }

  function hideTooltip() {
    const tip = document.getElementById("mapTooltip");
    if (tip) tip.hidden = true;
  }

  function bindHoverTooltip(map) {
    map.on("mousemove", (e) => {
      if (state.createMode || state.correctGeomHouseId || (app.mapTools && app.mapTools.isMeasuring())) {
        hideTooltip();
        return;
      }
      const infraHits = map.queryRenderedFeatures(e.point, { layers: ["infrastructures-pt"] });
      if (infraHits.length) {
        const p = infraHits[0].properties || {};
        showTooltipAt(e.point.x, e.point.y, [
          (INFRA_SHORT[p.infra_type] || p.infra_type) + " — " + (p.name || p.code),
          (p.commune_name || "") + (p.fokontany_name ? " / " + p.fokontany_name : ""),
          "État : " + (p.status || "-") + " • " + (p.seasonal_access || ""),
        ]);
        return;
      }

      const houseHits = map.queryRenderedFeatures(e.point, { layers: ["houses-fill", "houses-3d"] });
      if (houseHits.length) {
        const p = houseHits[0].properties || {};
        const statusTxt =
          p.verification_status === "verifie_terrain" ? "Vérifié terrain" : "Estimé — À vérifier";
        const hhCount = p.households_count != null ? "Ménages : " + p.households_count : "Occ. : " + (p.occupants || 0);
        showTooltipAt(e.point.x, e.point.y, [
          p.id + " · " + (p.fokontany || ""),
          statusTxt + " • " + hhCount,
          "Pente : " + (p.slope_deg ?? "-") + "° • Alerte : " + (p.alert_level || "normal"),
        ]);
        return;
      }

      if (map.getZoom() < 13 && map.getLayer("fokontany-choropleth")) {
        const fktHits = map.queryRenderedFeatures(e.point, { layers: ["fokontany-choropleth"] });
        if (fktHits.length) {
          const fp = fktHits[0].properties || {};
          showTooltipAt(e.point.x, e.point.y, [
            (fp.name || "") + " (" + (fp.commune || "") + ")",
            (fp.houses_count || 0) + " bâtis • " + (fp.verified_pct || 0) + "% vérifiés",
            "Alertes : " + (fp.alerts_count || 0) + " • Pente >= 16° : " + (fp.high_slope_count || 0),
          ]);
          return;
        }
      }

      const roadHits = map.queryRenderedFeatures(e.point, { layers: ["roads-line", "roads-paths"] });
      if (roadHits.length) {
        const p = roadHits[0].properties || {};
        const cat = ROAD_LABELS[p.highway] || p.highway || "Voirie";
        const extra = p.surface ? "Surface : " + p.surface : p.tracktype ? "Classe : " + p.tracktype : "";
        showTooltipAt(e.point.x, e.point.y, [
          cat,
          (p.name ? "Nom : " + p.name : "Réseau OSM (" + (p.highway || "-") + ")") + (extra ? " • " + extra : ""),
        ]);
        return;
      }

      if (map.getLayer("water-bodies-fill")) {
        const wbHits = map.queryRenderedFeatures(e.point, { layers: ["water-bodies-fill"] });
        if (wbHits.length) {
          const p = wbHits[0].properties || {};
          const loc = [p.commune, p.fokontany].filter(Boolean).join(" / ");
          showTooltipAt(e.point.x, e.point.y, [
            "Eau / Lac : " + (p.name || p.code),
            (p.area_ha != null ? p.area_ha + " ha" : "") + (loc ? " • " + loc : ""),
            "Type : " + (p.water_type || "-") + " • " + (p.source || ""),
          ]);
          return;
        }
      }

      const wwHits = map.queryRenderedFeatures(e.point, { layers: ["waterways-line"] });
      if (wwHits.length) {
        const p = wwHits[0].properties || {};
        showTooltipAt(e.point.x, e.point.y, [
          "Cours d'eau (" + (p.waterway || "hydraulique") + ")",
          p.name ? "Nom : " + p.name : "Source : " + (p.source || "OpenStreetMap / MNT"),
        ]);
        return;
      }

      if (map.getLayer("forests-fill")) {
        const fstHits = map.queryRenderedFeatures(e.point, { layers: ["forests-fill"] });
        if (fstHits.length) {
          const p = fstHits[0].properties || {};
          const loc = [p.commune, p.fokontany].filter(Boolean).join(" / ");
          showTooltipAt(e.point.x, e.point.y, [
            "Forêt / Boisement : " + (p.name || p.code),
            (p.area_ha != null ? p.area_ha + " ha" : "") + (loc ? " • " + loc : ""),
            "Source : " + (p.source || "-"),
          ]);
          return;
        }
      }
      hideTooltip();
    });

    map.on("mouseleave", () => hideTooltip());
  }

  app.mapLabels = {
    setFokontanyDirectory,
    refreshOverlayLabels,
    bindHoverTooltip,
  };
})();
