(function () {
  "use strict";

  const app = window.SigApp;
  const { WRITE_ROLES, AUDIT_ROLES, COLOR_SCHEMES, state, dom } = app;

  function showToast(msg) {
    dom.toastEl.textContent = msg;
    dom.toastEl.hidden = false;
    setTimeout(() => {
      dom.toastEl.hidden = true;
    }, 3400);
  }

  function showLoginModal(errMsg) {
    if (state.sseSource) {
      state.sseSource.close();
      state.sseSource = null;
    }
    dom.loginOverlay.hidden = false;
    if (errMsg) {
      dom.loginError.textContent = errMsg;
      dom.loginError.hidden = false;
    } else {
      dom.loginError.hidden = true;
    }
  }

  async function apiJson(url, opts) {
    const reqOpts = Object.assign({}, opts || {});
    const method = (reqOpts.method || "GET").toUpperCase();
    reqOpts.headers = Object.assign({}, reqOpts.headers || {});
    if (method !== "GET" && method !== "HEAD" && state.currentUser && state.currentUser.csrf_token) {
      reqOpts.headers["X-CSRF-Token"] = state.currentUser.csrf_token;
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
        // ignore parse failure
      }
      throw new Error(detail);
    }
    return resp.json();
  }

  function applyUserSessionUi(user) {
    state.currentUser = user;
    dom.userDisplay.textContent = user.full_name + " ";
    dom.userRoleBadge.textContent = user.role;
    dom.userBar.hidden = false;
    dom.openAuditBtn.hidden = !AUDIT_ROLES.has(user.role);

    const canWrite = WRITE_ROLES.has(user.role);
    dom.addHouseModeBtn.hidden = !canWrite;
    document.getElementById("saveHouseBtn").hidden = !canWrite;
    document.getElementById("verifyRow").hidden = !canWrite;
    document.getElementById("householdForm").hidden = !canWrite;
    document.getElementById("attachmentForm").hidden = !canWrite;
    document.getElementById("wfWriteBox").hidden = !canWrite;
    dom.eventSection.hidden = !canWrite;
    dom.loginOverlay.hidden = true;
  }

  function updateStatsUi(stats) {
    document.getElementById("kpiTotal").textContent = stats.total_houses.toLocaleString("fr-FR");
    document.getElementById("kpiVerified").textContent = (stats.verified_count || 0).toLocaleString("fr-FR");
    document.getElementById("kpiUnverified").textContent = (stats.unverified_count || 0).toLocaleString("fr-FR");
    document.getElementById("kpiAlerts").textContent = stats.active_alerts.toLocaleString("fr-FR");
    document.getElementById("kpiVigilance").textContent = stats.vigilance_count.toLocaleString("fr-FR");
    document.getElementById("kpiOccupants").textContent = stats.total_occupants.toLocaleString("fr-FR");

    if (stats.communes && stats.communes.length) {
      state.communesStatsCache = stats.communes;
      const curCom = dom.filterCommune.value;
      const comOpts = [new Option("Toutes les communes accessibles", "")];
      stats.communes.forEach((c) => {
        comOpts.push(new Option(c.commune + " (" + c.count.toLocaleString("fr-FR") + ")", c.commune));
      });
      dom.filterCommune.replaceChildren(...comOpts);
      dom.filterCommune.value = curCom;
    }

    const curFkt = dom.filterFokontany.value;
    const fktOpts = [new Option("Tous", "")];
    (stats.fokontany || []).forEach((f) => {
      fktOpts.push(new Option(f.fokontany + " (" + f.count + ")", f.fokontany));
    });
    dom.filterFokontany.replaceChildren(...fktOpts);
    dom.filterFokontany.value = curFkt;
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
    dom.legendList.replaceChildren(...nodes);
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
    dom.liveFeed.replaceChildren(...events.map((ev) => buildEventNode(ev, true)));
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
    dom.houseMetaBox.replaceChildren(...nodes);
  }

  function updateQualityBanner(h) {
    if (h.verification_status === "verifie_terrain") {
      dom.houseQualityBanner.className = "quality-banner quality-verified";
      const by = h.verified_by_username ? " par " + h.verified_by_username : "";
      const dt = h.verified_at ? " le " + h.verified_at.slice(0, 10) : "";
      dom.houseQualityBanner.textContent =
        "Vérifié terrain" + by + dt + " — Source : " + (h.data_source || "terrain");
    } else {
      dom.houseQualityBanner.className = "quality-banner quality-estimated";
      dom.houseQualityBanner.textContent =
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
    const isSame = state.selectedHouseId === h.id;
    state.selectedHouseId = h.id;
    state.pendingCreateCoords = null;
    dom.drawerSubtitle.textContent = "Fiche Bâtiment — " + h.commune;
    dom.drawerTitle.textContent = h.id + (h.name ? " — " + h.name : "");
    updateQualityBanner(h);
    if (app.households) {
      app.households.renderLifecycleBanner(h);
      if (!isSame) app.households.switchTab("building");
    }
    renderHouseMeta([
      ["Commune", h.commune],
      ["Fokontany", h.fokontany],
      ["Surface", h.area_m2 + " m²"],
      ["Ménages", h.households_count ?? 0],
      ["Pente", h.slope_deg + "°"],
      ["Lon/Lat", h.lon.toFixed(5) + ", " + h.lat.toFixed(5)],
    ]);
    fillHouseForm(h);
    const canWrite = state.currentUser && WRITE_ROLES.has(state.currentUser.role);
    dom.eventSection.hidden = !canWrite;
    dom.houseHistory.replaceChildren(...(h.events || []).map((ev) => buildEventNode(ev, false)));
    dom.drawer.hidden = false;
    if (app.households) {
      app.households.loadHouseExtras(h.id).catch(() => {});
    }

    if (state.map && state.map.getLayer("houses-selected")) {
      state.map.setFilter("houses-selected", ["==", ["get", "id"], h.id]);
    }
    if (fly && state.map) {
      state.map.flyTo({ center: [h.lon, h.lat], zoom: 16.5, duration: 750 });
    }
  }

  function openNewHouseDrawer(lng, lat) {
    state.selectedHouseId = null;
    state.pendingCreateCoords = { lon: lng, lat: lat };
    dom.drawerSubtitle.textContent = "Nouvelle construction terrain";
    dom.drawerTitle.textContent = "Nouvelle maison";
    dom.houseQualityBanner.className = "quality-banner quality-verified";
    dom.houseQualityBanner.textContent = "Saisie directe terrain — Prête pour certification";
    renderHouseMeta([
      ["Lon", lng.toFixed(5)],
      ["Lat", lat.toFixed(5)],
      ["Emprise", "~81 m² (auto)"],
      ["Mode", "Création directe"],
    ]);
    fillHouseForm({
      commune: dom.filterCommune.value || "Fandriana",
      fokontany: dom.filterFokontany.value || "Centre Fandriana",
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
    dom.eventSection.hidden = true;
    dom.drawer.hidden = false;
  }

  app.ui = {
    showToast,
    showLoginModal,
    apiJson,
    applyUserSessionUi,
    updateStatsUi,
    renderLegend,
    renderLiveFeed,
    openHouseById,
    openNewHouseDrawer,
  };
})();
