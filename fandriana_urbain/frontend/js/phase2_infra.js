(function () {
  "use strict";

  const app = window.SigApp;
  const { WRITE_ROLES, state, dom, ui } = app;

  function makeCell(text) {
    const td = document.createElement("td");
    td.textContent = String(text);
    return td;
  }

  function makeHeaderRow(cols) {
    const tr = document.createElement("tr");
    cols.forEach((c) => {
      const th = document.createElement("th");
      th.textContent = c;
      tr.appendChild(th);
    });
    return tr;
  }

  function openPane(paneKey, eyebrow, title) {
    document.getElementById("moduleEyebrow").textContent = eyebrow;
    document.getElementById("moduleTitle").textContent = title;
    document.querySelectorAll(".module-pane").forEach((p) => {
      p.hidden = p.dataset.module !== paneKey;
    });
    document.getElementById("moduleOverlay").hidden = false;
  }

  async function openInfraModule() {
    openPane("infra", "Module 1 — Services Publics", "Infrastructures & Accessibilité spatiale");
    const com = dom.filterCommune.value;
    const accUrl = "/api/accessibility?limit=40" + (com ? "&commune=" + encodeURIComponent(com) : "");
    const acc = await ui.apiJson(accUrl);

    const kpiBox = document.getElementById("infraTypeKpis");
    const entries = Object.entries(acc.by_type || {});
    kpiBox.replaceChildren(
      ...entries.map(([k, v]) => {
        const card = document.createElement("div");
        card.className = "kpi-card";
        const lb = document.createElement("span");
        lb.className = "kpi-label";
        lb.textContent = k;
        const val = document.createElement("span");
        val.className = "kpi-value";
        val.textContent = String(v);
        card.appendChild(lb);
        card.appendChild(val);
        return card;
      })
    );

    const tbl = document.getElementById("accTable");
    const thead = document.createElement("thead");
    thead.appendChild(makeHeaderRow(["Fokontany", "Commune", "Bât.", "Eau <500m", "CSB <5km", "EPP <2km"]));
    const tbody = document.createElement("tbody");
    (acc.fokontany_accessibility || []).forEach((r) => {
      const tr = document.createElement("tr");
      tr.appendChild(makeCell(r.fokontany));
      tr.appendChild(makeCell(r.commune));
      tr.appendChild(makeCell(r.houses_count));
      tr.appendChild(makeCell(r.pct_water_500m + " %"));
      tr.appendChild(makeCell(r.pct_health_5km + " %"));
      tr.appendChild(makeCell(r.pct_school_2km + " %"));
      tbody.appendChild(tr);
    });
    tbl.replaceChildren(thead, tbody);

    const canWrite = state.currentUser && WRITE_ROLES.has(state.currentUser.role);
    document.getElementById("infraForm").hidden = !canWrite;
  }

  function bindEvents() {
    document.getElementById("openInfraBtn").addEventListener("click", () => {
      openInfraModule().catch((err) => ui.showToast(err.message));
    });
    document.getElementById("closeModuleBtn").addEventListener("click", () => {
      document.getElementById("moduleOverlay").hidden = true;
    });

    document.getElementById("infraForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const c = state.map ? state.map.getCenter() : { lng: 47.383, lat: -20.233 };
      const body = {
        infra_type: document.getElementById("infType").value,
        name: document.getElementById("infName").value,
        status: document.getElementById("infStatus").value,
        seasonal_access: document.getElementById("infSeason").value,
        lon: parseFloat(document.getElementById("infLon").value || c.lng.toFixed(5)),
        lat: parseFloat(document.getElementById("infLat").value || c.lat.toFixed(5)),
      };
      try {
        await ui.apiJson("/api/infrastructures", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        document.getElementById("infraForm").reset();
        const gj = await ui.apiJson("/api/infrastructures.geojson");
        state.infraGeoJson = gj;
        if (state.map && state.map.getSource("infrastructures")) {
          state.map.getSource("infrastructures").setData(gj);
        }
        ui.showToast("Infrastructure enregistrée et recalcul d'accessibilité prêt.");
        await openInfraModule();
      } catch (err) {
        ui.showToast(err.message);
      }
    });
  }

  app.phase2Infra = { openPane, openInfraModule, makeCell, makeHeaderRow, bindEvents };
})();
