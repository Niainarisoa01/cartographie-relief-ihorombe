(function () {
  "use strict";

  const app = window.SigApp;
  const { COLOR_SCHEMES, state, dom } = app;

  const ROAD_SORT_KEY = [
    "match",
    ["get", "highway"],
    "primary", 5,
    "secondary", 4,
    "tertiary", 3,
    "residential", 2,
    1,
  ];

  const ROAD_CASING_WIDTH = [
    "interpolate", ["linear"], ["zoom"],
    11, ["match", ["get", "highway"], "primary", 3.8, "secondary", 2.8, "tertiary", 1.8, 0.8],
    15, ["match", ["get", "highway"], "primary", 9.6, "secondary", 7.2, "tertiary", 5.2, "residential", 3.8, 2.2],
    18, ["match", ["get", "highway"], "primary", 14.5, "secondary", 11.0, "tertiary", 8.0, "residential", 6.0, 3.4],
  ];

  const ROAD_LINE_WIDTH = [
    "interpolate", ["linear"], ["zoom"],
    11, ["match", ["get", "highway"], "primary", 2.2, "secondary", 1.5, "tertiary", 0.9, 0.4],
    15, ["match", ["get", "highway"], "primary", 6.8, "secondary", 5.0, "tertiary", 3.6, "residential", 2.4, 1.2],
    18, ["match", ["get", "highway"], "primary", 11.0, "secondary", 8.2, "tertiary", 5.8, "residential", 4.2, 2.0],
  ];

  function buildMapStyle(isDark) {
    const minorCasing = isDark ? "#27272A" : "#71717A";
    const localFill = isDark ? "#3F3F46" : "#F4F4F5";
    const trackFill = isDark ? "#52525B" : "#D4D4D8";

    return {
      version: 8,
      sources: {
        "terrain-tiles": {
          type: "raster",
          tiles: ["./data/tiles/{z}/{x}/{y}.png"],
          tileSize: 256,
          scheme: "xyz",
          bounds: [47.18, -20.52, 47.72, -20.02],
          minzoom: 10,
          maxzoom: 13,
        },
        "terrain-dem": {
          type: "raster-dem",
          tiles: ["./data/dem_tiles/{z}/{x}/{y}.png"],
          tileSize: 256,
          encoding: "terrarium",
          bounds: [47.14, -20.56, 47.76, -19.98],
          minzoom: 10,
          maxzoom: 13,
        },
        "sat-tiles": {
          type: "raster",
          tiles: ["./api/tiles/sat/{z}/{x}/{y}.jpg"],
          tileSize: 256,
          scheme: "xyz",
          bounds: [47.18, -20.52, 47.72, -20.02],
          minzoom: 10,
          maxzoom: 17,
        },
        communes: { type: "geojson", data: "./data/communes.geojson" },
        fokontany: { type: "geojson", data: state.fokontanyGeoJson },
        "fokontany-pts": { type: "geojson", data: state.fokontanyPtsGeoJson },
        "search-boundary": { type: "geojson", data: state.searchBoundaryGeoJson },
        "access-zones": { type: "geojson", data: { type: "FeatureCollection", features: [] } },
        hazards: { type: "geojson", data: state.hazardsGeoJson },
        forests: { type: "geojson", data: state.forestsGeoJson },
        "water-bodies": { type: "geojson", data: state.waterBodiesGeoJson },
        infrastructures: { type: "geojson", data: state.infraGeoJson },
        projects: { type: "geojson", data: state.projectsGeoJson },
        roads: { type: "geojson", data: "./data/roads.geojson" },
        waterways: { type: "geojson", data: "./data/waterways.geojson" },
        contours: { type: "geojson", data: "./data/contours.geojson" },
        amenities: { type: "geojson", data: "./data/amenities.geojson" },
        houses: { type: "geojson", data: state.visibleHousesGeoJson },
        measure: { type: "geojson", data: { type: "FeatureCollection", features: [] } },
      },
      layers: [
        { id: "bg", type: "background", paint: { "background-color": isDark ? "#1C1C1F" : "#EEF1EA" } },
        { id: "relief-bg", type: "raster", source: "terrain-tiles", paint: { "raster-opacity": isDark ? 0.45 : 0.92 } },
        { id: "sat-bg", type: "raster", source: "sat-tiles", layout: { visibility: "none" }, paint: { "raster-opacity": 0.96 } },
        {
          id: "fokontany-choropleth",
          type: "fill",
          source: "fokontany",
          maxzoom: 13,
          paint: {
            "fill-color": [
              "interpolate", ["linear"], ["coalesce", ["get", "houses_count"], 0],
              0, "#F4F4F5",
              100, "#DDD6FE",
              350, "#A78BFA",
              800, "#6D28D9",
              1500, "#4C1D95",
            ],
            "fill-opacity": 0.42,
          },
        },
        {
          id: "forests-fill",
          type: "fill",
          source: "forests",
          paint: {
            "fill-color": [
              "match", ["get", "forest_type"],
              "aire_protegee", "#047857",
              "foret_osm", "#16A34A",
              "boisement_osm", "#22C55E",
              "#15803D",
            ],
            "fill-opacity": 0.36,
          },
        },
        {
          id: "forests-line",
          type: "line",
          source: "forests",
          minzoom: 11,
          paint: {
            "line-color": [
              "match", ["get", "forest_type"],
              "boisement_osm", "#16A34A",
              "foret_osm", "#15803D",
              "#14532D",
            ],
            "line-width": 1.0,
            "line-opacity": 0.72,
          },
        },
        {
          id: "contours-line",
          type: "line",
          source: "contours",
          minzoom: 11.5,
          paint: {
            "line-color": isDark ? "#71717A" : "#78716C",
            "line-width": ["case", ["==", ["get", "major"], 1], 1.15, 0.55],
            "line-opacity": 0.24,
          },
        },
        { id: "communes-fill", type: "fill", source: "communes", paint: { "fill-color": "#3F3F46", "fill-opacity": 0.04 } },
        {
          id: "communes-line",
          type: "line",
          source: "communes",
          paint: { "line-color": isDark ? "#A1A1AA" : "#27272A", "line-width": 1.6, "line-dasharray": [4, 2] },
        },
        {
          id: "fokontany-line",
          type: "line",
          source: "fokontany",
          paint: { "line-color": "#6D28D9", "line-width": 1.0, "line-dasharray": [2, 2], "line-opacity": 0.55 },
        },
        {
          id: "search-boundary-fill",
          type: "fill",
          source: "search-boundary",
          paint: {
            "fill-color": ["match", ["get", "kind"], "commune", "#2563EB", "forest", "#15803D", "water", "#0284C7", "#6D28D9"],
            "fill-opacity": ["match", ["get", "kind"], "commune", 0.08, "forest", 0.22, "water", 0.35, 0.12],
          },
        },
        {
          id: "access-health-fill",
          type: "fill",
          source: "access-zones",
          filter: ["==", ["get", "zone_type"], "health_5km"],
          layout: { visibility: "none" },
          paint: { "fill-color": "#0EA5E9", "fill-opacity": 0.12, "fill-outline-color": "#0284C7" },
        },
        {
          id: "access-water-fill",
          type: "fill",
          source: "access-zones",
          filter: ["==", ["get", "zone_type"], "water_500m"],
          layout: { visibility: "none" },
          paint: { "fill-color": "#14B8A6", "fill-opacity": 0.24, "fill-outline-color": "#0D9488" },
        },
        {
          id: "fokontany-heatmap",
          type: "heatmap",
          source: "fokontany-pts",
          maxzoom: 14,
          layout: { visibility: "none" },
          paint: {
            "heatmap-weight": ["interpolate", ["linear"], ["coalesce", ["get", "high_slope_count"], 0], 0, 0.1, 80, 0.55, 300, 1.0],
            "heatmap-intensity": ["interpolate", ["linear"], ["zoom"], 10, 0.9, 13, 1.4],
            "heatmap-radius": ["interpolate", ["linear"], ["zoom"], 10, 22, 13, 42],
            "heatmap-opacity": 0.72,
          },
        },
        {
          id: "fokontany-prop",
          type: "circle",
          source: "fokontany-pts",
          maxzoom: 14,
          layout: { visibility: "none" },
          paint: {
            "circle-radius": ["interpolate", ["linear"], ["coalesce", ["get", "houses_count"], 0], 0, 4, 200, 10, 600, 17, 1500, 26],
            "circle-color": "#6D28D9",
            "circle-opacity": 0.52,
            "circle-stroke-width": 1.6,
            "circle-stroke-color": "#FFFFFF",
          },
        },
        {
          id: "hazards-fill",
          type: "fill",
          source: "hazards",
          layout: { visibility: "none" },
          paint: { "fill-color": "#B91C1C", "fill-opacity": 0.24 },
        },
        {
          id: "water-bodies-fill",
          type: "fill",
          source: "water-bodies",
          paint: {
            "fill-color": [
              "match", ["get", "water_type"],
              "lac_osm", "#0284C7",
              "retenue_eau", "#0369A1",
              "zone_humide", "#0D9488",
              "#0EA5E9",
            ],
            "fill-opacity": ["match", ["get", "water_type"], "zone_humide", 0.42, 0.72],
          },
        },
        {
          id: "water-bodies-line",
          type: "line",
          source: "water-bodies",
          paint: { "line-color": "#0369A1", "line-width": 1.1, "line-opacity": 0.85 },
        },
        {
          id: "waterways-line",
          type: "line",
          source: "waterways",
          paint: {
            "line-color": [
              "match", ["get", "waterway"],
              "river", "#1D4ED8",
              "canal", "#0891B2",
              "drain", "#0891B2",
              "ditch", "#0891B2",
              "talweg_mnt", "#38BDF8",
              "#2563EB",
            ],
            "line-width": [
              "interpolate", ["linear"], ["zoom"],
              10, ["match", ["get", "waterway"], "river", 2.1, "talweg_mnt", 0.65, 1.0],
              14, ["match", ["get", "waterway"], "river", 3.6, "talweg_mnt", 1.1, 1.8],
              17, ["match", ["get", "waterway"], "river", 5.2, "talweg_mnt", 1.5, 2.4],
            ],
            "line-opacity": ["match", ["get", "waterway"], "talweg_mnt", 0.56, 0.86],
          },
        },
        {
          id: "roads-paths",
          type: "line",
          source: "roads",
          minzoom: 13.5,
          filter: ["in", ["get", "highway"], ["literal", ["path", "footway", "steps", "pedestrian", "corridor"]]],
          layout: { "line-cap": "round", "line-join": "round" },
          paint: {
            "line-color": isDark ? "#A1A1AA" : "#78716C",
            "line-width": ["interpolate", ["linear"], ["zoom"], 13.5, 0.8, 16.5, 1.5],
            "line-dasharray": [2, 1.5],
            "line-opacity": 0.74,
          },
        },
        {
          id: "roads-casing",
          type: "line",
          source: "roads",
          filter: ["!", ["in", ["get", "highway"], ["literal", ["path", "footway", "steps", "pedestrian", "corridor"]]]],
          layout: { "line-cap": "round", "line-join": "round", "line-sort-key": ROAD_SORT_KEY },
          paint: {
            "line-color": [
              "match", ["get", "highway"],
              "primary", "#7C2D12",
              "secondary", "#92400E",
              "tertiary", "#78350F",
              minorCasing,
            ],
            "line-width": ROAD_CASING_WIDTH,
            "line-opacity": [
              "interpolate", ["linear"], ["zoom"],
              10, ["match", ["get", "highway"], "primary", 0.95, "secondary", 0.9, "tertiary", 0.85, "track", 0, 0.45],
              12.2, ["match", ["get", "highway"], "primary", 0.95, "secondary", 0.9, "tertiary", 0.85, "track", 0.45, 0.7],
            ],
          },
        },
        {
          id: "roads-line",
          type: "line",
          source: "roads",
          filter: ["!", ["in", ["get", "highway"], ["literal", ["path", "footway", "steps", "pedestrian", "corridor"]]]],
          layout: { "line-cap": "round", "line-join": "round", "line-sort-key": ROAD_SORT_KEY },
          paint: {
            "line-color": [
              "match", ["get", "highway"],
              "primary", "#EA580C",
              "secondary", "#F59E0B",
              "tertiary", "#FACC15",
              "residential", localFill,
              "service", localFill,
              "track", "#C28E5C",
              trackFill,
            ],
            "line-width": ROAD_LINE_WIDTH,
            "line-opacity": [
              "interpolate", ["linear"], ["zoom"],
              10, ["match", ["get", "highway"], "primary", 1, "secondary", 1, "tertiary", 1, "track", 0, 0.7],
              12.2, ["match", ["get", "highway"], "track", 0.86, 1],
            ],
          },
        },
        {
          id: "houses-fill",
          type: "fill",
          source: "houses",
          paint: { "fill-color": COLOR_SCHEMES[dom.colorMode.value].expr, "fill-opacity": 0.88 },
        },
        {
          id: "houses-outline",
          type: "line",
          source: "houses",
          paint: {
            "line-color": "#18181B",
            "line-width": ["interpolate", ["linear"], ["zoom"], 13, 0.35, 16.5, 0.8],
            "line-opacity": ["interpolate", ["linear"], ["zoom"], 13, 0.25, 16, 0.72],
          },
        },
        {
          id: "houses-3d",
          type: "fill-extrusion",
          source: "houses",
          minzoom: 13.5,
          layout: { visibility: "none" },
          paint: {
            "fill-extrusion-color": COLOR_SCHEMES[dom.colorMode.value].expr,
            "fill-extrusion-height": ["*", ["max", 1, ["coalesce", ["get", "levels"], 1]], 3.2],
            "fill-extrusion-base": 0,
            "fill-extrusion-vertical-gradient": true,
            "fill-extrusion-opacity": 0.9,
          },
        },
        {
          id: "houses-selected",
          type: "line",
          source: "houses",
          filter: ["==", ["get", "id"], ""],
          paint: { "line-color": "#6D28D9", "line-width": 3.2 },
        },
        {
          id: "search-boundary-halo",
          type: "line",
          source: "search-boundary",
          paint: { "line-color": "#FFFFFF", "line-width": 6.0, "line-opacity": 0.86 },
        },
        {
          id: "search-boundary-line",
          type: "line",
          source: "search-boundary",
          paint: {
            "line-color": ["match", ["get", "kind"], "commune", "#1D4ED8", "forest", "#15803D", "water", "#0284C7", "#6D28D9"],
            "line-width": 3.4,
          },
        },
        {
          id: "amenities-pt",
          type: "circle",
          source: "amenities",
          filter: ["!=", ["get", "place"], ""],
          paint: { "circle-radius": 3.2, "circle-color": "#18181B", "circle-stroke-width": 1.2, "circle-stroke-color": "#FFFFFF" },
        },
        {
          id: "infrastructures-line",
          type: "line",
          source: "infrastructures",
          filter: ["==", ["geometry-type"], "LineString"],
          paint: { "line-color": "#B45309", "line-width": 2.4, "line-dasharray": [3, 2], "line-opacity": 0.85 },
        },
        {
          id: "infrastructures-pt",
          type: "circle",
          source: "infrastructures",
          filter: ["==", ["geometry-type"], "Point"],
          paint: {
            "circle-radius": 6.2,
            "circle-color": [
              "match", ["get", "infra_type"],
              "epp", "#2563EB",
              "ceg", "#2563EB",
              "lycee", "#1D4ED8",
              "csb", "#DC2626",
              "chrd", "#B91C1C",
              "point_eau", "#0284C7",
              "marche", "#D97706",
              "batiment_public", "#6D28D9",
              "#0F766E",
            ],
            "circle-stroke-width": 1.8,
            "circle-stroke-color": "#FFFFFF",
          },
        },
        {
          id: "projects-pt",
          type: "circle",
          source: "projects",
          layout: { visibility: "none" },
          paint: { "circle-radius": 6.5, "circle-color": "#B45309", "circle-stroke-width": 1.8, "circle-stroke-color": "#FFFFFF" },
        },
        {
          id: "measure-line",
          type: "line",
          source: "measure",
          filter: ["==", ["geometry-type"], "LineString"],
          paint: { "line-color": "#6D28D9", "line-width": 2.6, "line-dasharray": [3, 2] },
        },
        {
          id: "measure-pts",
          type: "circle",
          source: "measure",
          filter: ["==", ["geometry-type"], "Point"],
          paint: { "circle-radius": 5, "circle-color": "#6D28D9", "circle-stroke-width": 1.6, "circle-stroke-color": "#FFFFFF" },
        },
      ],
    };
  }

  app.mapStyle = { buildMapStyle };
})();
