(function () {
  "use strict";

  const app = window.SigApp;
  const { state, dom, ui, mapCtrl } = app;

  let lastResults = [];
  let activeIndex = -1;

  const BADGE_CLASS = {
    fokontany: "search-badge-fkt",
    commune: "search-badge-com",
    infrastructure: "search-badge-inf",
    project: "search-badge-prj",
    forest: "search-badge-fst",
    water: "search-badge-wat",
    house: "search-badge-house",
  };

  function getEls() {
    return {
      resultsBox: document.getElementById("searchResults"),
      kindSelect: document.getElementById("searchKindSelect"),
      clearBtn: document.getElementById("searchClearBtn"),
    };
  }

  function hideResults() {
    const { resultsBox } = getEls();
    if (resultsBox) resultsBox.hidden = true;
    activeIndex = -1;
  }

  function highlightActiveRow() {
    const { resultsBox } = getEls();
    if (!resultsBox) return;
    const rows = resultsBox.querySelectorAll(".search-result-item");
    rows.forEach((btn, idx) => {
      if (idx === activeIndex) {
        btn.classList.add("is-active");
        btn.setAttribute("aria-selected", "true");
        btn.scrollIntoView({ block: "nearest" });
      } else {
        btn.classList.remove("is-active");
        btn.setAttribute("aria-selected", "false");
      }
    });
  }

  function clearAdminBoundary() {
    const empty = { type: "FeatureCollection", features: [] };
    state.searchBoundaryGeoJson = empty;
    if (state.map && state.map.getSource("search-boundary")) {
      state.map.getSource("search-boundary").setData(empty);
    }
  }

  async function highlightAdminBoundary(kind, entityId) {
    if (!kind || !entityId) {
      clearAdminBoundary();
      return;
    }
    const params = new URLSearchParams({ kind, id: String(entityId) });
    const fc = await ui.apiJson("/api/search/boundary.geojson?" + params.toString());
    state.searchBoundaryGeoJson = fc;
    if (state.map && state.map.getSource("search-boundary")) {
      state.map.getSource("search-boundary").setData(fc);
    }
  }

  async function selectResult(item) {
    hideResults();
    if (!item) return;

    const map = state.map;
    if (item.kind === "fokontany") {
      state.activeHouseSearch = "";
      dom.searchInput.value = item.label;
      const fktCheck = document.getElementById("toggleFktLayer");
      if (fktCheck) {
        fktCheck.checked = true;
        if (map && map.getLayer("fokontany-line")) {
          map.setLayoutProperty("fokontany-line", "visibility", "visible");
        }
      }
      dom.filterCommune.value = item.commune || "";
      await Promise.all([
        mapCtrl.refreshStatsForCommune(item.commune || ""),
        highlightAdminBoundary("fokontany", item.id).catch(() => {}),
      ]);
      dom.filterFokontany.value = item.fokontany || item.label;
      if (map) {
        if (Array.isArray(item.bbox) && item.bbox.length === 4) {
          map.fitBounds(
            [[item.bbox[0], item.bbox[1]], [item.bbox[2], item.bbox[3]]],
            { padding: 48, maxZoom: 15.2, duration: 850 }
          );
        } else if (item.lon != null && item.lat != null) {
          map.flyTo({ center: [item.lon, item.lat], zoom: 14.5, duration: 850 });
        }
      }
      mapCtrl.refreshViewportHouses().catch(() => {});
      if (app.mapLabels) app.mapLabels.refreshOverlayLabels();
      ui.showToast("Fokontany : " + item.label + " (" + item.commune + ")");
      return;
    }

    if (item.kind === "commune") {
      state.activeHouseSearch = "";
      dom.searchInput.value = item.label;
      dom.filterCommune.value = item.label;
      await Promise.all([
        mapCtrl.refreshStatsForCommune(item.label),
        highlightAdminBoundary("commune", item.id).catch(() => {}),
      ]);
      dom.filterFokontany.value = "";
      if (map) {
        if (Array.isArray(item.bbox) && item.bbox.length === 4) {
          map.fitBounds(
            [[item.bbox[0], item.bbox[1]], [item.bbox[2], item.bbox[3]]],
            { padding: 40, maxZoom: 14.3, duration: 850 }
          );
        } else if (item.lon != null && item.lat != null) {
          map.flyTo({ center: [item.lon, item.lat], zoom: 14.0, duration: 850 });
        }
      }
      mapCtrl.refreshViewportHouses().catch(() => {});
      ui.showToast("Commune : " + item.label);
      return;
    }

    if (item.kind === "infrastructure") {
      state.activeHouseSearch = "";
      dom.searchInput.value = item.label;
      const infCheck = document.getElementById("toggleInfraLayer");
      if (infCheck) {
        infCheck.checked = true;
        if (map && map.getLayer("infrastructures-pt")) map.setLayoutProperty("infrastructures-pt", "visibility", "visible");
        if (map && map.getLayer("infrastructures-line")) map.setLayoutProperty("infrastructures-line", "visibility", "visible");
      }
      if (map && item.lon != null && item.lat != null) {
        map.flyTo({ center: [item.lon, item.lat], zoom: 16.5, duration: 850 });
      }
      if (app.mapLabels) app.mapLabels.refreshOverlayLabels();
      ui.showToast(item.badge + " : " + item.label + " (" + item.commune + ")");
      return;
    }

    if (item.kind === "project") {
      state.activeHouseSearch = "";
      dom.searchInput.value = item.label;
      if (map && map.getLayer("projects-pt")) map.setLayoutProperty("projects-pt", "visibility", "visible");
      if (map && item.lon != null && item.lat != null) {
        map.flyTo({ center: [item.lon, item.lat], zoom: 15.5, duration: 850 });
      }
      ui.showToast("Projet " + item.badge + " : " + item.label);
      return;
    }

    if (item.kind === "forest") {
      state.activeHouseSearch = "";
      dom.searchInput.value = item.label;
      const fstCheck = document.getElementById("toggleForestLayer");
      if (fstCheck) {
        fstCheck.checked = true;
        if (map && map.getLayer("forests-fill")) map.setLayoutProperty("forests-fill", "visibility", "visible");
        if (map && map.getLayer("forests-line")) map.setLayoutProperty("forests-line", "visibility", "visible");
      }
      await highlightAdminBoundary("forest", item.id).catch(() => {});
      if (map) {
        if (Array.isArray(item.bbox) && item.bbox.length === 4) {
          map.fitBounds(
            [[item.bbox[0], item.bbox[1]], [item.bbox[2], item.bbox[3]]],
            { padding: 56, maxZoom: 15.5, duration: 850 }
          );
        } else if (item.lon != null && item.lat != null) {
          map.flyTo({ center: [item.lon, item.lat], zoom: 14.8, duration: 850 });
        }
      }
      ui.showToast("Forêt : " + item.label + " (" + item.commune + ")");
      return;
    }

    if (item.kind === "water") {
      state.activeHouseSearch = "";
      dom.searchInput.value = item.label;
      const hyCheck = document.getElementById("toggleHydroLayer");
      if (hyCheck) {
        hyCheck.checked = true;
        if (map && map.getLayer("water-bodies-fill")) map.setLayoutProperty("water-bodies-fill", "visibility", "visible");
        if (map && map.getLayer("water-bodies-line")) map.setLayoutProperty("water-bodies-line", "visibility", "visible");
        if (map && map.getLayer("waterways-line")) map.setLayoutProperty("waterways-line", "visibility", "visible");
      }
      await highlightAdminBoundary("water", item.id).catch(() => {});
      if (map) {
        if (Array.isArray(item.bbox) && item.bbox.length === 4) {
          map.fitBounds(
            [[item.bbox[0], item.bbox[1]], [item.bbox[2], item.bbox[3]]],
            { padding: 56, maxZoom: 16.0, duration: 850 }
          );
        } else if (item.lon != null && item.lat != null) {
          map.flyTo({ center: [item.lon, item.lat], zoom: 15.2, duration: 850 });
        }
      }
      ui.showToast("Hydrographie : " + item.label + " (" + item.commune + ")");
      return;
    }

    if (item.kind === "house") {
      state.activeHouseSearch = "";
      dom.searchInput.value = item.id;
      await ui.openHouseById(item.id, true);
    }
  }

  function renderResults(items, query) {
    const { resultsBox } = getEls();
    if (!resultsBox) return;
    lastResults = items || [];
    activeIndex = -1;

    if (!query) {
      resultsBox.hidden = true;
      resultsBox.replaceChildren();
      return;
    }

    if (!lastResults.length) {
      const empty = document.createElement("div");
      empty.className = "search-empty";
      empty.textContent = "Aucun résultat pour « " + query + " ».";
      resultsBox.replaceChildren(empty);
      resultsBox.hidden = false;
      return;
    }

    const nodes = lastResults.map((item) => {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "search-result-item";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", "false");

      const top = document.createElement("div");
      top.className = "search-result-top";

      const title = document.createElement("span");
      title.className = "search-result-title";
      title.textContent = item.label;

      const badge = document.createElement("span");
      badge.className = "search-badge " + (BADGE_CLASS[item.kind] || "");
      badge.textContent = item.badge || item.kind;

      top.appendChild(title);
      top.appendChild(badge);

      const sub = document.createElement("div");
      sub.className = "search-result-sub";
      sub.textContent = item.subtitle || "";

      btn.appendChild(top);
      btn.appendChild(sub);
      btn.addEventListener("click", () => {
        selectResult(item).catch((err) => ui.showToast(err.message));
      });
      return btn;
    });

    resultsBox.replaceChildren(...nodes);
    resultsBox.hidden = false;
  }

  async function runSearch() {
    const val = dom.searchInput.value.trim();
    const { kindSelect, clearBtn } = getEls();
    if (clearBtn) clearBtn.hidden = !val;

    if (!val) {
      state.activeHouseSearch = "";
      renderResults([], "");
      mapCtrl.refreshViewportHouses().catch(() => {});
      return;
    }

    const kind = kindSelect ? kindSelect.value : "";
    if (kind === "house") {
      state.activeHouseSearch = val;
      mapCtrl.refreshViewportHouses().catch(() => {});
    } else {
      state.activeHouseSearch = "";
    }

    if (val.length < 2) {
      renderResults([], "");
      return;
    }

    const params = new URLSearchParams({ q: val, limit: "18" });
    if (kind) params.set("kind", kind);
    const data = await ui.apiJson("/api/search?" + params.toString());
    renderResults(data.results || [], val);
  }

  function bindEvents() {
    const { kindSelect, clearBtn, resultsBox } = getEls();

    dom.searchInput.addEventListener("input", () => {
      clearTimeout(state.searchTimer);
      state.searchTimer = setTimeout(() => {
        runSearch().catch((err) => ui.showToast(err.message));
      }, 220);
    });

    dom.searchInput.addEventListener("focus", () => {
      if (dom.searchInput.value.trim().length >= 2 && lastResults.length && resultsBox) {
        resultsBox.hidden = false;
      }
    });

    dom.searchInput.addEventListener("keydown", (e) => {
      if (e.key === "ArrowDown" && lastResults.length) {
        e.preventDefault();
        activeIndex = (activeIndex + 1) % lastResults.length;
        highlightActiveRow();
      } else if (e.key === "ArrowUp" && lastResults.length) {
        e.preventDefault();
        activeIndex = activeIndex <= 0 ? lastResults.length - 1 : activeIndex - 1;
        highlightActiveRow();
      } else if (e.key === "Enter") {
        const val = dom.searchInput.value.trim();
        if (/^FDR-\d{4,}$/i.test(val)) {
          e.preventDefault();
          hideResults();
          ui.openHouseById(val.toUpperCase(), true).catch((err) => ui.showToast(err.message));
          return;
        }
        if (lastResults.length) {
          e.preventDefault();
          const chosen = lastResults[activeIndex >= 0 ? activeIndex : 0];
          selectResult(chosen).catch((err) => ui.showToast(err.message));
        }
      } else if (e.key === "Escape") {
        hideResults();
      }
    });

    if (kindSelect) {
      kindSelect.addEventListener("change", () => {
        if (dom.searchInput.value.trim().length >= 2) {
          runSearch().catch((err) => ui.showToast(err.message));
        }
      });
    }

    if (clearBtn) {
      clearBtn.addEventListener("click", () => {
        dom.searchInput.value = "";
        state.activeHouseSearch = "";
        clearAdminBoundary();
        clearBtn.hidden = true;
        renderResults([], "");
        dom.searchInput.focus();
        mapCtrl.refreshViewportHouses().catch(() => {});
      });
    }

    document.addEventListener("click", (e) => {
      const wrap = document.getElementById("searchBoxWrap");
      if (wrap && !wrap.contains(e.target)) {
        hideResults();
      }
    });
  }

  app.search = {
    bindEvents,
    runSearch,
    selectResult,
    highlightAdminBoundary,
    clearAdminBoundary,
  };
})();
