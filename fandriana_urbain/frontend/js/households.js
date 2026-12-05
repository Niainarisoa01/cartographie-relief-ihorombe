(function () {
  "use strict";

  const app = window.SigApp;
  const { WRITE_ROLES, state, ui } = app;

  const VULN_LABELS = {
    aucune: "Aucune",
    moderee: "Modérée",
    elevee: "Élevée",
    critique: "Critique",
  };

  function switchTab(tabKey) {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.tab === tabKey);
    });
    document.querySelectorAll(".tab-panel").forEach((panel) => {
      panel.hidden = panel.dataset.tabPanel !== tabKey;
    });
  }

  function renderLifecycleBanner(h) {
    const banner = document.getElementById("lifecycleBanner");
    const txt = document.getElementById("lifecycleText");
    const linkBtn = document.getElementById("goReplacedBtn");
    if (h.lifecycle_status && h.lifecycle_status !== "actif") {
      banner.hidden = false;
      txt.textContent =
        "Statut : " + h.lifecycle_status + (h.archived_reason ? " (" + h.archived_reason + ")" : "");
      if (h.replaced_by_id) {
        linkBtn.hidden = false;
        linkBtn.textContent = "Voir " + h.replaced_by_id;
        linkBtn.onclick = () => ui.openHouseById(h.replaced_by_id, true).catch(() => {});
      } else {
        linkBtn.hidden = true;
      }
    } else if (h.archived_from) {
      banner.hidden = false;
      txt.textContent = "Historique préservé (archived_from : " + h.archived_from + ")";
      linkBtn.hidden = true;
    } else {
      banner.hidden = true;
    }

    const wfSummary = document.getElementById("wfSummary");
    if (wfSummary) {
      wfSummary.textContent =
        "Statut cycle : " +
        (h.lifecycle_status || "actif") +
        " | archived_from : " +
        (h.archived_from || "aucun") +
        (h.replaced_by_id ? " | remplacé par : " + h.replaced_by_id : "");
    }
  }

  function renderHouseholds(households) {
    const listEl = document.getElementById("householdList");
    const canWrite = state.currentUser && WRITE_ROLES.has(state.currentUser.role);
    if (!households.length) {
      const empty = document.createElement("p");
      empty.className = "hh-sub";
      empty.textContent = "Aucun ménage enregistré sur ce bâtiment.";
      listEl.replaceChildren(empty);
      return;
    }
    const nodes = households.map((hh) => {
      const card = document.createElement("div");
      card.className = "hh-card";
      const hdr = document.createElement("div");
      hdr.className = "hh-card-header";
      const title = document.createElement("strong");
      title.textContent = hh.household_code + " — " + hh.head_name;
      const badge = document.createElement("span");
      const sevClass =
        hh.vulnerability_level === "critique" || hh.vulnerability_level === "elevee"
          ? "alerte"
          : hh.vulnerability_level === "moderee"
            ? "vigilance"
            : "normal";
      badge.className = "badge badge-" + sevClass;
      badge.textContent = "Vuln. " + (VULN_LABELS[hh.vulnerability_level] || hh.vulnerability_level);
      hdr.appendChild(title);
      hdr.appendChild(badge);

      const line1 = document.createElement("p");
      line1.className = "hh-sub";
      line1.textContent =
        hh.occupants_count +
        " occ. (<5 ans: " + hh.children_under5 + ", >=65 ans: " + hh.elderly_65plus + ") • " +
        hh.occupancy_status + (hh.phone ? " • Tél: " + hh.phone : "");

      const line2 = document.createElement("p");
      line2.className = "hh-sub";
      line2.textContent =
        "Eau: " + hh.water_access + " | Élec: " + hh.electricity_access + " | Assain.: " + hh.sanitation_access;

      card.appendChild(hdr);
      card.appendChild(line1);
      card.appendChild(line2);

      if (canWrite) {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-danger btn-sm";
        delBtn.textContent = "Archiver ce ménage";
        delBtn.addEventListener("click", async () => {
          try {
            await ui.apiJson("/api/households/" + hh.id, { method: "DELETE" });
            ui.showToast("Ménage " + hh.household_code + " archivé.");
            await ui.openHouseById(state.selectedHouseId, false);
          } catch (err) {
            ui.showToast(err.message);
          }
        });
        card.appendChild(delBtn);
      }
      return card;
    });
    listEl.replaceChildren(...nodes);
  }

  function renderAttachments(attachments) {
    const listEl = document.getElementById("attachmentList");
    const canWrite = state.currentUser && WRITE_ROLES.has(state.currentUser.role);
    if (!attachments.length) {
      const empty = document.createElement("p");
      empty.className = "hh-sub";
      empty.textContent = "Aucune pièce jointe enregistrée.";
      listEl.replaceChildren(empty);
      return;
    }
    const nodes = attachments.map((att) => {
      const card = document.createElement("div");
      card.className = "hh-card";
      const hdr = document.createElement("div");
      hdr.className = "hh-card-header";
      const title = document.createElement("strong");
      title.textContent = att.original_filename;
      const cat = document.createElement("span");
      cat.className = "badge badge-normal";
      cat.textContent = att.category;
      hdr.appendChild(title);
      hdr.appendChild(cat);

      const meta = document.createElement("p");
      meta.className = "hh-sub";
      meta.textContent =
        Math.max(1, Math.round(att.size_bytes / 1024)) + " Kio • " + att.mime_type +
        (att.caption ? " — " + att.caption : "");

      const actions = document.createElement("div");
      actions.className = "btn-row";
      const link = document.createElement("a");
      link.className = "btn btn-sm";
      link.href = "/api/attachments/" + att.id + "/file";
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "Ouvrir";
      actions.appendChild(link);

      if (canWrite) {
        const delBtn = document.createElement("button");
        delBtn.type = "button";
        delBtn.className = "btn btn-danger btn-sm";
        delBtn.textContent = "Supprimer";
        delBtn.addEventListener("click", async () => {
          try {
            await ui.apiJson("/api/attachments/" + att.id, { method: "DELETE" });
            ui.showToast("Pièce jointe supprimée.");
            await loadHouseExtras(state.selectedHouseId);
          } catch (err) {
            ui.showToast(err.message);
          }
        });
        actions.appendChild(delBtn);
      }
      card.appendChild(hdr);
      card.appendChild(meta);
      card.appendChild(actions);
      return card;
    });
    listEl.replaceChildren(...nodes);
  }

  async function loadHouseExtras(houseId) {
    if (!houseId) return;
    const [households, attachments] = await Promise.all([
      ui.apiJson("/api/houses/" + encodeURIComponent(houseId) + "/households"),
      ui.apiJson("/api/houses/" + encodeURIComponent(houseId) + "/attachments"),
    ]);
    renderHouseholds(households);
    renderAttachments(attachments);
  }

  function bindEvents() {
    document.querySelectorAll(".tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => switchTab(btn.dataset.tab));
    });

    document.getElementById("householdForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.selectedHouseId) return;
      const body = {
        head_name: document.getElementById("hhHeadName").value,
        phone: document.getElementById("hhPhone").value,
        occupants_count: parseInt(document.getElementById("hhOccupants").value || "1", 10),
        children_under5: parseInt(document.getElementById("hhChildren").value || "0", 10),
        elderly_65plus: parseInt(document.getElementById("hhElderly").value || "0", 10),
        vulnerability_level: document.getElementById("hhVuln").value,
        occupancy_status: document.getElementById("hhOccupancy").value,
        water_access: document.getElementById("hhWater").value,
        electricity_access: document.getElementById("hhElec").value,
        sanitation_access: document.getElementById("hhSanitation").value,
        vulnerability_notes: document.getElementById("hhNotes").value,
      };
      try {
        await ui.apiJson("/api/houses/" + encodeURIComponent(state.selectedHouseId) + "/households", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        document.getElementById("householdForm").reset();
        ui.showToast("Ménage rattaché au bâtiment " + state.selectedHouseId);
        await ui.openHouseById(state.selectedHouseId, false);
      } catch (err) {
        ui.showToast(err.message);
      }
    });

    document.getElementById("attachmentForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.selectedHouseId) return;
      const fileInput = document.getElementById("attFile");
      if (!fileInput.files || !fileInput.files.length) return;
      const fd = new FormData();
      fd.append("file", fileInput.files[0]);
      fd.append("category", document.getElementById("attCategory").value);
      fd.append("caption", document.getElementById("attCaption").value);
      try {
        await ui.apiJson("/api/houses/" + encodeURIComponent(state.selectedHouseId) + "/attachments", {
          method: "POST",
          body: fd,
        });
        document.getElementById("attachmentForm").reset();
        ui.showToast("Pièce jointe enregistrée hors racine web.");
        await loadHouseExtras(state.selectedHouseId);
      } catch (err) {
        ui.showToast(err.message);
      }
    });

    document.getElementById("startCorrectGeomBtn").addEventListener("click", () => {
      if (!state.selectedHouseId) return;
      const reason = document.getElementById("wfGeomReason").value.trim();
      if (reason.length < 3) {
        ui.showToast("Indiquez d'abord un motif de correction (>= 3 caractères).");
        return;
      }
      app.mapCtrl.setCorrectGeomMode(state.selectedHouseId);
    });

    document.getElementById("mergeForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      if (!state.selectedHouseId) return;
      const rawIds = document.getElementById("wfDuplicateIds").value.split(",");
      const duplicate_ids = rawIds.map((x) => x.trim()).filter(Boolean);
      const reason = document.getElementById("wfMergeReason").value.trim();
      try {
        const res = await ui.apiJson("/api/houses/" + encodeURIComponent(state.selectedHouseId) + "/merge", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ duplicate_ids, reason }),
        });
        document.getElementById("mergeForm").reset();
        ui.showToast("Doublons fusionnés : " + res.merged_ids.join(", "));
        await ui.openHouseById(state.selectedHouseId, false);
        app.mapCtrl.refreshViewportHouses().catch(() => {});
      } catch (err) {
        ui.showToast(err.message);
      }
    });
  }

  app.households = {
    switchTab,
    renderLifecycleBanner,
    loadHouseExtras,
    bindEvents,
  };
})();
