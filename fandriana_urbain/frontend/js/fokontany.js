(function () {
  "use strict";

  const app = window.SigApp;
  const { WRITE_ROLES, state, dom, ui } = app;
  let cachedList = [];

  function renderFokontanyList(items) {
    const listEl = document.getElementById("fokontanyList");
    const canWrite = state.currentUser && WRITE_ROLES.has(state.currentUser.role);
    if (!items.length) {
      const p = document.createElement("p");
      p.className = "hh-sub";
      p.textContent = "Aucun Fokontany trouvé.";
      listEl.replaceChildren(p);
      return;
    }

    const nodes = items.slice(0, 120).map((fkt) => {
      const card = document.createElement("div");
      card.className = "feed-item";

      const meta = document.createElement("div");
      meta.className = "feed-meta";
      const left = document.createElement("span");
      left.textContent = fkt.name + " (" + fkt.commune_name + ")";
      const badge = document.createElement("span");
      badge.className = "badge " + (fkt.is_official ? "badge-normal" : "badge-vigilance");
      badge.textContent = fkt.pcode || (fkt.is_official ? "Officiel" : "Heuristique");
      meta.appendChild(left);
      meta.appendChild(badge);

      const desc = document.createElement("p");
      desc.className = "feed-desc";
      desc.textContent =
        fkt.houses_count.toLocaleString("fr-FR") + " bât. | " +
        fkt.verified_count + " vérifiés | " +
        fkt.households_count + " ménages | " +
        fkt.occupants_total + " hab. | " +
        (fkt.chef_name ? "Chef: " + fkt.chef_name : "Chef non renseigné");

      const row = document.createElement("div");
      row.className = "btn-row mt-section";

      if (fkt.center_lon != null && fkt.center_lat != null) {
        const zoomBtn = document.createElement("button");
        zoomBtn.type = "button";
        zoomBtn.className = "btn btn-sm";
        zoomBtn.textContent = "Centrer";
        zoomBtn.addEventListener("click", () => {
          document.getElementById("fokontanyOverlay").hidden = true;
          dom.filterCommune.value = fkt.commune_name;
          if (app.search) {
            app.search.highlightAdminBoundary("fokontany", fkt.id).catch(() => {});
          }
          if (state.map) {
            state.map.flyTo({ center: [fkt.center_lon, fkt.center_lat], zoom: 14.5, duration: 800 });
          }
        });
        row.appendChild(zoomBtn);
      }

      if (canWrite) {
        const editBtn = document.createElement("button");
        editBtn.type = "button";
        editBtn.className = "btn btn-sm";
        editBtn.textContent = "Éditer fiche";
        editBtn.addEventListener("click", () => openEditForm(fkt));
        row.appendChild(editBtn);
      }

      card.appendChild(meta);
      card.appendChild(desc);
      card.appendChild(row);
      return card;
    });
    listEl.replaceChildren(...nodes);
  }

  function openEditForm(fkt) {
    document.getElementById("fktEditBox").hidden = false;
    document.getElementById("fktEditId").value = String(fkt.id);
    document.getElementById("fktEditLabel").textContent = fkt.name + " (" + (fkt.pcode || "-") + ")";
    document.getElementById("fktChefName").value = fkt.chef_name || "";
    document.getElementById("fktPhone").value = fkt.phone || "";
    document.getElementById("fktAddress").value = fkt.office_address || "";
    document.getElementById("fktPopOfficielle").value = fkt.population_officielle || 0;
  }

  async function openModal() {
    const com = dom.filterCommune.value;
    const url = "/api/fokontany" + (com ? "?commune=" + encodeURIComponent(com) : "");
    cachedList = await ui.apiJson(url);
    document.getElementById("fktEditBox").hidden = true;
    document.getElementById("fktSearchInput").value = "";
    renderFokontanyList(cachedList);
    document.getElementById("fokontanyOverlay").hidden = false;
  }

  function bindEvents() {
    document.getElementById("openFokontanyBtn").addEventListener("click", () => {
      openModal().catch((err) => ui.showToast(err.message));
    });
    document.getElementById("closeFokontanyBtn").addEventListener("click", () => {
      document.getElementById("fokontanyOverlay").hidden = true;
    });
    document.getElementById("fktSearchInput").addEventListener("input", (e) => {
      const q = e.target.value.trim().toLowerCase();
      const filtered = q
        ? cachedList.filter(
            (f) =>
              f.name.toLowerCase().includes(q) ||
              (f.pcode || "").toLowerCase().includes(q) ||
              f.commune_name.toLowerCase().includes(q)
          )
        : cachedList;
      renderFokontanyList(filtered);
    });
    document.getElementById("fktEditForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const fktId = document.getElementById("fktEditId").value;
      const body = {
        chef_name: document.getElementById("fktChefName").value,
        phone: document.getElementById("fktPhone").value,
        office_address: document.getElementById("fktAddress").value,
        population_officielle: parseInt(document.getElementById("fktPopOfficielle").value || "0", 10),
      };
      try {
        await ui.apiJson("/api/fokontany/" + encodeURIComponent(fktId), {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(body),
        });
        ui.showToast("Fiche Fokontany mise à jour.");
        await openModal();
      } catch (err) {
        ui.showToast(err.message);
      }
    });
  }

  app.fokontany = {
    openModal,
    bindEvents,
  };
})();
