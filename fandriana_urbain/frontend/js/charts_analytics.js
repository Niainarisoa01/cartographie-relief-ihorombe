(function () {
  "use strict";

  const app = window.SigApp;
  const { dom, ui } = app;
  const SVG_NS = "http://www.w3.org/2000/svg";

  const USAGE_COLORS = {
    habitation: "#3F3F46",
    commerce: "#6D28D9",
    equipement_public: "#2563EB",
    mixte: "#0F766E",
    en_construction: "#B45309",
    vacant: "#A1A1AA",
  };

  function svgEl(tag, attrs) {
    const el = document.createElementNS(SVG_NS, tag);
    Object.entries(attrs || {}).forEach(([k, v]) => el.setAttribute(k, String(v)));
    return el;
  }

  function buildFokontanyPoints(fktGeo) {
    const features = [];
    for (const f of fktGeo?.features || []) {
      const p = f.properties || {};
      if (p.center_lon == null || p.center_lat == null) continue;
      features.push({
        type: "Feature",
        id: f.id,
        properties: p,
        geometry: { type: "Point", coordinates: [p.center_lon, p.center_lat] },
      });
    }
    return { type: "FeatureCollection", features };
  }

  function renderRadarSvg(scores) {
    const host = document.getElementById("radarSvgHost");
    const svg = svgEl("svg", { viewBox: "0 0 280 240", class: "chart-svg", role: "img" });
    const cx = 140;
    const cy = 120;
    const maxR = 76;
    const n = scores.length || 6;

    [0.25, 0.5, 0.75, 1.0].forEach((frac) => {
      const pts = [];
      for (let i = 0; i < n; i += 1) {
        const ang = (Math.PI * 2 * i) / n - Math.PI / 2;
        pts.push((cx + maxR * frac * Math.cos(ang)).toFixed(1) + "," + (cy + maxR * frac * Math.sin(ang)).toFixed(1));
      }
      svg.appendChild(svgEl("polygon", { points: pts.join(" "), class: "radar-grid" }));
    });

    const dataPts = [];
    scores.forEach((s, i) => {
      const ang = (Math.PI * 2 * i) / n - Math.PI / 2;
      const xEnd = cx + maxR * Math.cos(ang);
      const yEnd = cy + maxR * Math.sin(ang);
      svg.appendChild(svgEl("line", { x1: cx, y1: cy, x2: xEnd.toFixed(1), y2: yEnd.toFixed(1), class: "radar-axis" }));

      const r = maxR * Math.max(0.05, Math.min(1, (s.pct || 0) / 100));
      const px = cx + r * Math.cos(ang);
      const py = cy + r * Math.sin(ang);
      dataPts.push(px.toFixed(1) + "," + py.toFixed(1));

      const lx = cx + (maxR + 22) * Math.cos(ang);
      const ly = cy + (maxR + 18) * Math.sin(ang) + 4;
      const txt = svgEl("text", { x: lx.toFixed(1), y: ly.toFixed(1), "text-anchor": "middle", class: "radar-label" });
      txt.textContent = s.axis + " (" + s.pct + "%)";
      svg.appendChild(txt);
    });

    svg.appendChild(svgEl("polygon", { points: dataPts.join(" "), class: "radar-area" }));
    scores.forEach((s, i) => {
      const ang = (Math.PI * 2 * i) / n - Math.PI / 2;
      const r = maxR * Math.max(0.05, Math.min(1, (s.pct || 0) / 100));
      svg.appendChild(
        svgEl("circle", {
          cx: (cx + r * Math.cos(ang)).toFixed(1),
          cy: (cy + r * Math.sin(ang)).toFixed(1),
          r: 3.5,
          class: "radar-dot",
        })
      );
    });
    host.replaceChildren(svg);
  }

  function renderDonutSvg(usageRows, total) {
    const host = document.getElementById("donutHost");
    const leg = document.getElementById("donutLegend");
    const svg = svgEl("svg", { viewBox: "0 0 180 180", class: "donut-svg", role: "img" });
    const cx = 90;
    const cy = 90;
    const radius = 62;
    const circ = 2 * Math.PI * radius;
    let offset = 0;

    usageRows.forEach((u) => {
      const frac = total > 0 ? u.count / total : 0;
      if (frac <= 0) return;
      const dash = frac * circ;
      const seg = svgEl("circle", {
        cx,
        cy,
        r: radius,
        fill: "none",
        stroke: USAGE_COLORS[u.usage_type] || "#71717A",
        "stroke-width": 24,
        "stroke-dasharray": dash.toFixed(2) + " " + circ.toFixed(2),
        "stroke-dashoffset": (-offset).toFixed(2),
        transform: "rotate(-90 90 90)",
      });
      svg.appendChild(seg);
      offset += dash;
    });

    const centerTxt = svgEl("text", { x: cx, y: cy + 4, "text-anchor": "middle", class: "donut-center" });
    centerTxt.textContent = total.toLocaleString("fr-FR");
    svg.appendChild(centerTxt);
    host.replaceChildren(svg);

    leg.replaceChildren(
      ...usageRows.map((u) => {
        const row = document.createElement("div");
        row.className = "legend-item";
        const dot = document.createElement("span");
        dot.className = "legend-dot";
        dot.style.backgroundColor = USAGE_COLORS[u.usage_type] || "#71717A";
        const lbl = document.createElement("span");
        const pct = total > 0 ? ((100 * u.count) / total).toFixed(1) : "0.0";
        lbl.textContent = u.usage_type + " : " + u.count.toLocaleString("fr-FR") + " (" + pct + "%)";
        row.appendChild(dot);
        row.appendChild(lbl);
        return row;
      })
    );
  }

  function renderBars(containerId, items, totalRef) {
    const box = document.getElementById(containerId);
    const maxVal = Math.max(1, totalRef || Math.max(...items.map((x) => x.value)));
    const nodes = items.map((it) => {
      const wrap = document.createElement("div");
      wrap.className = "bar-row";
      const head = document.createElement("div");
      head.className = "bar-head";
      const s1 = document.createElement("span");
      s1.textContent = it.label;
      const s2 = document.createElement("span");
      s2.textContent = it.rightText;
      head.appendChild(s1);
      head.appendChild(s2);

      const track = document.createElement("div");
      track.className = "bar-track";
      const fill = document.createElement("div");
      fill.className = "bar-fill bar-" + (it.tone || "primary");
      fill.style.width = Math.max(2, Math.round((100 * it.value) / maxVal)) + "%";
      track.appendChild(fill);

      wrap.appendChild(head);
      wrap.appendChild(track);
      return wrap;
    });
    box.replaceChildren(...nodes);
  }

  async function openChartsModal() {
    const com = dom.filterCommune.value;
    const url = "/api/analytics/charts" + (com ? "?commune=" + encodeURIComponent(com) : "");
    const data = await ui.apiJson(url);

    document.getElementById("chartsScopeLabel").textContent =
      "Périmètre : " + data.scope + " (" + data.total_houses.toLocaleString("fr-FR") + " bâtis)";
    renderRadarSvg(data.radar_scores || []);
    renderDonutSvg(data.usage_breakdown || [], data.total_houses);
    renderBars(
      "slopeHistBox",
      (data.slope_histogram || []).map((b) => ({
        label: b.label,
        value: b.count,
        tone: b.tone,
        rightText:
          b.count.toLocaleString("fr-FR") +
          " (" +
          (data.total_houses ? ((100 * b.count) / data.total_houses).toFixed(1) : "0") +
          "%)",
      })),
      data.total_houses
    );
    const maxTerr = Math.max(1, ...(data.territorial_bars || []).map((r) => r.total));
    renderBars(
      "territorialBarsBox",
      (data.territorial_bars || []).map((r) => ({
        label: r.label,
        value: r.total,
        tone: r.alerts > 0 ? "danger" : "primary",
        rightText:
          r.total.toLocaleString("fr-FR") + " bâtis • " + r.high_slope + " pente>=16° • " + r.verified + " vérif.",
      })),
      maxTerr
    );
    document.getElementById("chartsOverlay").hidden = false;
  }

  function bindEvents() {
    document.getElementById("openChartsBtn").addEventListener("click", () => {
      openChartsModal().catch((err) => ui.showToast(err.message));
    });
    document.getElementById("closeChartsBtn").addEventListener("click", () => {
      document.getElementById("chartsOverlay").hidden = true;
    });
  }

  app.charts = {
    buildFokontanyPoints,
    openChartsModal,
    bindEvents,
  };
})();
