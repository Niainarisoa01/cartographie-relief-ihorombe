(function () {
  "use strict";

  const app = window.SigApp;
  const { WRITE_ROLES, state, dom, ui } = app;
  const FISCAL_ROLES = new Set(["super_admin", "chef_district", "maire"]);

  async function openEconFiscalModule() {
    const helper = app.phase2Infra;
    helper.openPane("economy", "Module 2 — Économie & Fiscalité", "Activités économiques & Rôles IFPB/IFT");
    const com = dom.filterCommune.value;
    const qs = com ? "?commune=" + encodeURIComponent(com) : "";
    const acts = await ui.apiJson("/api/economy/activities" + qs);

    const actList = document.getElementById("econList");
    actList.replaceChildren(
      ...acts.slice(0, 40).map((a) => {
        const card = document.createElement("div");
        card.className = "feed-item";
        const meta = document.createElement("div");
        meta.className = "feed-meta";
        const s1 = document.createElement("span");
        s1.textContent = a.business_name + " (" + a.commune_name + ")";
        const b = document.createElement("span");
        b.className = "badge badge-normal";
        b.textContent = a.activity_type;
        meta.appendChild(s1);
        meta.appendChild(b);
        const desc = document.createElement("p");
        desc.className = "feed-desc";
        desc.textContent =
          (a.operator_name ? "Exploitant : " + a.operator_name + " • " : "") +
          a.employees_count + " emp." + (a.is_formal ? " • Formel" : " • Informel");
        card.appendChild(meta);
        card.appendChild(desc);
        return card;
      })
    );

    const canWrite = state.currentUser && WRITE_ROLES.has(state.currentUser.role);
    document.getElementById("activityForm").hidden = !canWrite;

    const fiscalSection = document.getElementById("fiscalBox");
    if (!state.currentUser || !FISCAL_ROLES.has(state.currentUser.role)) {
      fiscalSection.hidden = true;
      document.getElementById("fiscalRestrictedMsg").hidden = false;
      return;
    }
    document.getElementById("fiscalRestrictedMsg").hidden = true;
    fiscalSection.hidden = false;
    const fdata = await ui.apiJson("/api/fiscal/rolls" + qs);
    const s = fdata.summary;
    document.getElementById("fiscalSummary").textContent =
      "Rôles : " + s.roles_count + " | Émis : " + s.total_assessed_ar.toLocaleString("fr-FR") +
      " Ar | Recouvré : " + s.total_paid_ar.toLocaleString("fr-FR") + " Ar (" + s.recovery_rate_pct + "%)";

    const fTbl = document.getElementById("fiscalTable");
    const thead = document.createElement("thead");
    thead.appendChild(helper.makeHeaderRow(["Maison", "Année", "Impôt", "Émis Ar", "Payé Ar", "Statut"]));
    const tbody = document.createElement("tbody");
    fdata.items.slice(0, 30).forEach((it) => {
      const tr = document.createElement("tr");
      tr.appendChild(helper.makeCell(it.house_id));
      tr.appendChild(helper.makeCell(it.tax_year));
      tr.appendChild(helper.makeCell(it.tax_type));
      tr.appendChild(helper.makeCell(it.assessed_amount_ar.toLocaleString("fr-FR")));
      tr.appendChild(helper.makeCell(it.paid_amount_ar.toLocaleString("fr-FR")));
      tr.appendChild(helper.makeCell(it.recovery_status));
      tbody.appendChild(tr);
    });
    fTbl.replaceChildren(thead, tbody);
  }

  async function openProjectsModule() {
    const helper = app.phase2Infra;
    helper.openPane("projects", "Module 3 — Investissements PCD/PRD", "Projets & Arbitrage zones déficitaires");
    const com = dom.filterCommune.value;
    const [projects, arbitrage] = await Promise.all([
      ui.apiJson("/api/projects" + (com ? "?commune=" + encodeURIComponent(com) : "")),
      ui.apiJson("/api/projects/arbitrage?limit=20"),
    ]);

    document.getElementById("projectList").replaceChildren(
      ...projects.map((p) => {
        const card = document.createElement("div");
        card.className = "hh-card";
        const hdr = document.createElement("div");
        hdr.className = "hh-card-header";
        const t = document.createElement("strong");
        t.textContent = p.code + " — " + p.title;
        const b = document.createElement("span");
        b.className = "badge " + (p.status === "acheve" ? "badge-normal" : "badge-vigilance");
        b.textContent = p.sector + " (" + p.physical_progress_pct + "%)";
        hdr.appendChild(t);
        hdr.appendChild(b);
        const sub = document.createElement("p");
        sub.className = "hh-sub";
        sub.textContent =
          p.commune_name + " • Bailleur: " + (p.donor || "-") +
          " • Budget: " + p.budget_ar.toLocaleString("fr-FR") + " Ar";
        card.appendChild(hdr);
        card.appendChild(sub);
        return card;
      })
    );

    const aTbl = document.getElementById("arbitrageTable");
    const thead = document.createElement("thead");
    thead.appendChild(helper.makeHeaderRow(["Fokontany", "Commune", "Pente>=16°", "Alertes", "Projets", "Score"]));
    const tbody = document.createElement("tbody");
    arbitrage.forEach((r) => {
      const tr = document.createElement("tr");
      tr.appendChild(helper.makeCell(r.fokontany));
      tr.appendChild(helper.makeCell(r.commune));
      tr.appendChild(helper.makeCell(r.risk_slope_count));
      tr.appendChild(helper.makeCell(r.alerts_count));
      tr.appendChild(helper.makeCell(r.active_projects_count));
      tr.appendChild(helper.makeCell(r.priority_score));
      tbody.appendChild(tr);
    });
    aTbl.replaceChildren(thead, tbody);

    const canWrite = state.currentUser && WRITE_ROLES.has(state.currentUser.role);
    document.getElementById("projectForm").hidden = !canWrite;
  }

  async function openRisksModule() {
    const helper = app.phase2Infra;
    helper.openPane("risks", "Module 4 — Plan de contingence BNGRC", "Risques naturels & Résilience territoriale");
    const com = dom.filterCommune.value;
    const data = await ui.apiJson("/api/risks/contingency" + (com ? "?commune=" + encodeURIComponent(com) : ""));
    const t = data.totals;
    document.getElementById("riskSlope16").textContent = t.slope_16plus.toLocaleString("fr-FR");
    document.getElementById("riskSlope25").textContent = t.slope_25plus.toLocaleString("fr-FR");
    document.getElementById("riskFlood").textContent = t.flood_exposed.toLocaleString("fr-FR");
    document.getElementById("riskPop").textContent = t.exposed_population.toLocaleString("fr-FR");

    const rTbl = document.getElementById("riskTable");
    const thead = document.createElement("thead");
    thead.appendChild(helper.makeHeaderRow(["Commune", "Bâtis", "Pente >=16°", "Critique >=25°", "Bas-fond inond."]));
    const tbody = document.createElement("tbody");
    (data.by_commune || []).forEach((r) => {
      const tr = document.createElement("tr");
      tr.appendChild(helper.makeCell(r.commune));
      tr.appendChild(helper.makeCell(r.houses_count.toLocaleString("fr-FR")));
      tr.appendChild(helper.makeCell(r.slope_16plus.toLocaleString("fr-FR")));
      tr.appendChild(helper.makeCell(r.slope_25plus.toLocaleString("fr-FR")));
      tr.appendChild(helper.makeCell(r.flood_exposed.toLocaleString("fr-FR")));
      tbody.appendChild(tr);
    });
    rTbl.replaceChildren(thead, tbody);
  }

  function bindEvents() {
    document.getElementById("openEconFiscalBtn").addEventListener("click", () => {
      openEconFiscalModule().catch((err) => ui.showToast(err.message));
    });
    document.getElementById("openProjectsBtn").addEventListener("click", () => {
      openProjectsModule().catch((err) => ui.showToast(err.message));
    });
    document.getElementById("openRisksBtn").addEventListener("click", () => {
      openRisksModule().catch((err) => ui.showToast(err.message));
    });

    document.getElementById("activityForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const c = state.map ? state.map.getCenter() : { lng: 47.383, lat: -20.233 };
      const body = {
        activity_type: document.getElementById("actType").value,
        business_name: document.getElementById("actName").value,
        operator_name: document.getElementById("actOperator").value,
        employees_count: parseInt(document.getElementById("actEmp").value || "1", 10),
        is_formal: document.getElementById("actFormal").checked,
        lon: c.lng,
        lat: c.lat,
      };
      try {
        await ui.apiJson("/api/economy/activities", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        document.getElementById("activityForm").reset();
        ui.showToast("Activité économique enregistrée.");
        await openEconFiscalModule();
      } catch (err) {
        ui.showToast(err.message);
      }
    });

    document.getElementById("fiscalForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = {
        house_id: document.getElementById("fisHouseId").value.trim().toUpperCase(),
        tax_year: parseInt(document.getElementById("fisYear").value || "2026", 10),
        tax_type: document.getElementById("fisType").value,
        assessed_amount_ar: parseInt(document.getElementById("fisAssessed").value || "0", 10),
        paid_amount_ar: parseInt(document.getElementById("fisPaid").value || "0", 10),
        recovery_status: document.getElementById("fisStatus").value,
      };
      try {
        await ui.apiJson("/api/fiscal/rolls", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        document.getElementById("fiscalForm").reset();
        ui.showToast("Rôle fiscal enregistré.");
        await openEconFiscalModule();
      } catch (err) {
        ui.showToast(err.message);
      }
    });

    document.getElementById("projectForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const c = state.map ? state.map.getCenter() : { lng: 47.383, lat: -20.233 };
      const body = {
        plan_level: document.getElementById("prjPlan").value,
        sector: document.getElementById("prjSector").value,
        title: document.getElementById("prjTitle").value,
        donor: document.getElementById("prjDonor").value,
        budget_ar: parseInt(document.getElementById("prjBudget").value || "0", 10),
        physical_progress_pct: parseInt(document.getElementById("prjProgress").value || "0", 10),
        status: document.getElementById("prjStatus").value,
        lon: c.lng,
        lat: c.lat,
      };
      try {
        await ui.apiJson("/api/projects", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        document.getElementById("projectForm").reset();
        const gj = await ui.apiJson("/api/projects.geojson");
        state.projectsGeoJson = gj;
        if (state.map && state.map.getSource("projects")) state.map.getSource("projects").setData(gj);
        ui.showToast("Projet PCD/PRD enregistré.");
        await openProjectsModule();
      } catch (err) {
        ui.showToast(err.message);
      }
    });
  }

  app.phase2Gov = { bindEvents };
})();
