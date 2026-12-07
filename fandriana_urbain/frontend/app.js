(function () {
  "use strict";

  const app = window.SigApp;
  const { DISTRICT_CENTER, DISTRICT_ZOOM, COLOR_SCHEMES, state, dom, ui, mapCtrl } = app;

  async function boot() {
    ui.renderLegend(dom.colorMode.value);
    try {
      const resp = await fetch("/api/auth/me");
      if (resp.ok) {
        const data = await resp.json();
        ui.applyUserSessionUi(data.user);
        await mapCtrl.initMapAndData();
      } else {
        ui.showLoginModal(null);
      }
    } catch (e) {
      ui.showLoginModal("Impossible de contacter le serveur.");
    }
  }

  dom.loginForm.addEventListener("submit", async (e) => {
    e.preventDefault();
    dom.loginError.hidden = true;
    const username = document.getElementById("loginUsername").value.trim();
    const password = document.getElementById("loginPassword").value;
    try {
      const data = await ui.apiJson("/api/auth/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ username, password }),
      });
      document.getElementById("loginPassword").value = "";
      ui.applyUserSessionUi(data.user);
      await mapCtrl.initMapAndData();
    } catch (err) {
      dom.loginError.textContent = err.message;
      dom.loginError.hidden = false;
    }
  });

  dom.logoutBtn.addEventListener("click", async () => {
    try {
      await ui.apiJson("/api/auth/logout", { method: "POST" });
    } catch (e) {
      // ignore network error on logout
    }
    state.currentUser = null;
    dom.userBar.hidden = true;
    dom.drawer.hidden = true;
    ui.showLoginModal(null);
  });

  dom.openAuditBtn.addEventListener("click", async () => {
    try {
      const logs = await ui.apiJson("/api/audit-logs?limit=60");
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
        desc.textContent =
          (lg.created_at || "").slice(0, 19).replace("T", " ") +
          (lg.diff_after ? " — " + JSON.stringify(lg.diff_after) : "");
        card.appendChild(meta);
        card.appendChild(desc);
        return card;
      });
      dom.auditList.replaceChildren(...nodes);
      dom.auditOverlay.hidden = false;
    } catch (err) {
      ui.showToast(err.message);
    }
  });

  document.getElementById("closeAuditBtn").addEventListener("click", () => {
    dom.auditOverlay.hidden = true;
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
      // ignore storage failure
    }
    if (state.map && state.map.getLayer("relief-bg")) {
      state.map.setPaintProperty("relief-bg", "raster-opacity", next === "dark" ? 0.45 : 0.92);
      state.map.setPaintProperty("bg", "background-color", next === "dark" ? "#1C1C1F" : "#EEF1EA");
    }
  });

  dom.colorMode.addEventListener("change", () => {
    const key = dom.colorMode.value;
    ui.renderLegend(key);
    if (state.map && state.map.getLayer("houses-fill")) {
      state.map.setPaintProperty("houses-fill", "fill-color", COLOR_SCHEMES[key].expr);
    }
    if (state.map && state.map.getLayer("houses-3d")) {
      state.map.setPaintProperty("houses-3d", "fill-extrusion-color", COLOR_SCHEMES[key].expr);
    }
    if (state.map && state.map.getLayer("fokontany-choropleth")) {
      const chExpr =
        key === "alert_level"
          ? ["interpolate", ["linear"], ["coalesce", ["get", "alerts_count"], 0], 0, "#F0FDF4", 1, "#FEF3C7", 5, "#FCA5A5", 15, "#DC2626"]
          : key === "verification_status"
            ? ["interpolate", ["linear"], ["coalesce", ["get", "verified_pct"], 0], 0, "#E4E4E7", 20, "#BBF7D0", 60, "#22C55E", 100, "#15803D"]
            : ["interpolate", ["linear"], ["coalesce", ["get", "houses_count"], 0], 0, "#F4F4F5", 100, "#DDD6FE", 350, "#A78BFA", 800, "#6D28D9", 1500, "#4C1D95"];
      state.map.setPaintProperty("fokontany-choropleth", "fill-color", chExpr);
    }
  });

  dom.filterCommune.addEventListener("change", async () => {
    const com = dom.filterCommune.value;
    await mapCtrl.refreshStatsForCommune(com);
    if (com) {
      const cStat = state.communesStatsCache.find((c) => c.commune === com);
      if (cStat && state.map) {
        state.map.flyTo({ center: [cStat.center_lon, cStat.center_lat], zoom: 14.3, duration: 850 });
      }
    } else if (state.map) {
      if (app.search) app.search.clearAdminBoundary();
      state.map.flyTo({ center: DISTRICT_CENTER, zoom: DISTRICT_ZOOM, duration: 850 });
    }
    mapCtrl.refreshViewportHouses().catch(() => {});
  });

  dom.filterFokontany.addEventListener("change", () => mapCtrl.refreshViewportHouses().catch(() => {}));
  dom.filterAlert.addEventListener("change", () => mapCtrl.refreshViewportHouses().catch(() => {}));

  dom.addHouseModeBtn.addEventListener("click", () => mapCtrl.setCreateMode(!state.createMode));
  document.getElementById("toggleSidebarBtn").addEventListener("click", (e) => {
    const sb = document.querySelector(".sidebar");
    if (!sb) return;
    const collapsed = sb.classList.toggle("collapsed");
    e.currentTarget.setAttribute("aria-expanded", collapsed ? "false" : "true");
    if (state.map) state.map.resize();
  });
  document.getElementById("toggleFktLayer").addEventListener("change", (e) => {
    if (state.map && state.map.getLayer("fokontany-line")) {
      state.map.setLayoutProperty("fokontany-line", "visibility", e.target.checked ? "visible" : "none");
    }
    if (app.mapLabels) app.mapLabels.refreshOverlayLabels();
  });
  document.getElementById("toggleInfraLayer").addEventListener("change", (e) => {
    const vis = e.target.checked ? "visible" : "none";
    if (state.map && state.map.getLayer("infrastructures-pt")) {
      state.map.setLayoutProperty("infrastructures-pt", "visibility", vis);
    }
    if (state.map && state.map.getLayer("infrastructures-line")) {
      state.map.setLayoutProperty("infrastructures-line", "visibility", vis);
    }
    if (app.mapLabels) app.mapLabels.refreshOverlayLabels();
  });
  document.getElementById("toggleHazardLayer").addEventListener("change", (e) => {
    const vis = e.target.checked ? "visible" : "none";
    if (state.map && state.map.getLayer("hazards-fill")) {
      state.map.setLayoutProperty("hazards-fill", "visibility", vis);
    }
    if (state.map && state.map.getLayer("projects-pt")) {
      state.map.setLayoutProperty("projects-pt", "visibility", vis);
    }
  });
  document.getElementById("toggleForestLayer").addEventListener("change", (e) => {
    const vis = e.target.checked ? "visible" : "none";
    if (state.map && state.map.getLayer("forests-fill")) {
      state.map.setLayoutProperty("forests-fill", "visibility", vis);
    }
    if (state.map && state.map.getLayer("forests-line")) {
      state.map.setLayoutProperty("forests-line", "visibility", vis);
    }
  });
  document.getElementById("toggleHydroLayer").addEventListener("change", (e) => {
    const vis = e.target.checked ? "visible" : "none";
    if (state.map && state.map.getLayer("water-bodies-fill")) {
      state.map.setLayoutProperty("water-bodies-fill", "visibility", vis);
    }
    if (state.map && state.map.getLayer("water-bodies-line")) {
      state.map.setLayoutProperty("water-bodies-line", "visibility", vis);
    }
    if (state.map && state.map.getLayer("waterways-line")) {
      state.map.setLayoutProperty("waterways-line", "visibility", vis);
    }
  });
  document.getElementById("toggleRoadsLayer").addEventListener("change", (e) => {
    const vis = e.target.checked ? "visible" : "none";
    if (state.map && state.map.getLayer("roads-casing")) state.map.setLayoutProperty("roads-casing", "visibility", vis);
    if (state.map && state.map.getLayer("roads-line")) state.map.setLayoutProperty("roads-line", "visibility", vis);
    if (state.map && state.map.getLayer("roads-paths")) state.map.setLayoutProperty("roads-paths", "visibility", vis);
  });
  document.getElementById("toggleHouseLabels").addEventListener("change", (e) => {
    if (e.target.checked && state.map && state.map.getZoom() < 14.5) {
      ui.showToast("Zoomez davantage (>= 14.5) pour afficher les noms des bâtiments.");
    }
    if (app.mapLabels) app.mapLabels.refreshOverlayLabels();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      if (state.createMode) mapCtrl.setCreateMode(false);
      if (state.correctGeomHouseId) mapCtrl.setCorrectGeomMode(null);
    }
  });

  document.getElementById("closeDrawerBtn").addEventListener("click", () => {
    dom.drawer.hidden = true;
    state.selectedHouseId = null;
    if (state.map && state.map.getLayer("houses-selected")) {
      state.map.setFilter("houses-selected", ["==", ["get", "id"], ""]);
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
      if (state.selectedHouseId) {
        await ui.apiJson("/api/houses/" + encodeURIComponent(state.selectedHouseId), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        ui.showToast("Situation de " + state.selectedHouseId + " enregistrée (audit tracé).");
      } else if (state.pendingCreateCoords) {
        body.lon = state.pendingCreateCoords.lon;
        body.lat = state.pendingCreateCoords.lat;
        const created = await ui.apiJson("/api/houses", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        ui.showToast("Maison " + created.id + " enregistrée.");
        await ui.openHouseById(created.id, false);
      }
    } catch (err) {
      ui.showToast(err.message);
    }
  });

  document.getElementById("eventForm").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!state.selectedHouseId) return;
    const payload = {
      event_type: document.getElementById("evType").value,
      severity: document.getElementById("evSeverity").value,
      reporter: document.getElementById("evReporter").value,
      description: document.getElementById("evDesc").value,
      update_house_alert: true,
    };
    try {
      await ui.apiJson("/api/houses/" + encodeURIComponent(state.selectedHouseId) + "/events", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      document.getElementById("evDesc").value = "";
      ui.showToast("Événement diffusé en temps réel pour " + state.selectedHouseId);
    } catch (err) {
      ui.showToast(err.message);
    }
  });

  if (app.households) app.households.bindEvents();
  if (app.fokontany) app.fokontany.bindEvents();
  if (app.phase2Infra) app.phase2Infra.bindEvents();
  if (app.phase2Gov) app.phase2Gov.bindEvents();
  if (app.mapTools) app.mapTools.bindEvents();
  if (app.charts) app.charts.bindEvents();
  if (app.search) app.search.bindEvents();
  boot();
})();
